'use strict';

/*
 * medreich-file-service
 *
 * Restricted, authenticated HTTPS file-access service standing in for the
 * customer's on-premises file server (docs/local-replica-architecture.md
 * §12.7/§13.4). Scope, deliberately narrow:
 *   - list Input files
 *   - retrieve a specific Input file
 *   - write an Output file (staged, then atomically published)
 *   - retrieve a specific, already-published Output file
 *   - read metadata (size/mtime/sha256) for Input or Output, without
 *     transferring the body
 *
 * No shell execution, no arbitrary URL fetching, no filesystem access
 * outside FILES_ROOT. Every non-/healthz route requires the API key.
 *
 * Zero npm dependencies on purpose: Node core (`https`, `fs`, `path`,
 * `crypto`) only — smaller image, nothing to audit upstream.
 *
 * NOTE (2026-10-29, On-Prem MIS CLAUDE.md §5.5): prior to this revision the
 * Output zone was publish-only — there was no GET route to read a published
 * file's content back, only its /metadata. WF-5 worked around this with a
 * disclosed filesystem-level copy into Input. This revision adds the missing
 * GET /files/output/:name content route (mirroring the existing Input
 * route), scoped to OUTPUT_DIR exactly as Input's is scoped to INPUT_DIR, so
 * WF-6 (and any future phase) can read a published artifact back through the
 * File Service itself instead of that workaround.
 *
 * NOTE (2026-11-04, Workbook Service Consolidation task): WF-4 and WF-5 each
 * publish their own diagnostic workbook (MIS_WF4_REPORT_*.xlsx and
 * MIS_WF5_REPORT_*.xlsx), but nothing downstream ever reads either back — WF-5's own upstream read
 * uses a separate filesystem hand-off, and WF-6 Finalize rebuilds the real
 * customer deliverable from SQL alone. Writing them into OUTPUT_DIR put them
 * in the same customer-visible folder as the one authoritative final
 * workbook WF-6 publishes, where a customer could mistake either for it.
 * This revision adds a third zone, INTERMEDIATE_DIR, with the exact same
 * PUT/GET/metadata routes OUTPUT_DIR already has (mirroring, not
 * duplicating, that logic via the already-generic handlePutFile/
 * handleGetFile/handleMetadata), so WF-4/WF-5 publish there instead —
 * preserving the publish-verify-hash flow and every diagnostic/Excel-COM
 * audit capability, while keeping Output reserved for WF-0's RAW TB release
 * and WF-6's final workbook only.
 */

const https = require('node:https');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const path = require('node:path');
const crypto = require('node:crypto');

// --------------------------------------------------------------- config

const FILES_ROOT = process.env.FILES_ROOT || '/data';
const INPUT_DIR = path.join(FILES_ROOT, 'Input');
const OUTPUT_DIR = path.join(FILES_ROOT, 'Output');
const INTERMEDIATE_DIR = path.join(FILES_ROOT, 'Intermediate');

const TLS_CERT_PATH = requireEnv('TLS_CERT');
const TLS_KEY_PATH = requireEnv('TLS_KEY');
const API_KEY_FILE = requireEnv('API_KEY_FILE');

const PORT = Number(process.env.PORT || 8443);
const MAX_UPLOAD_BYTES = Number(process.env.MAX_UPLOAD_BYTES || 200 * 1024 * 1024); // 200 MB default
const ALLOWED_EXTENSIONS = (process.env.ALLOWED_EXTENSIONS || 'xlsx,xls,csv')
  .split(',').map((e) => e.trim().toLowerCase()).filter(Boolean);

// Conservative filename allow-list: starts alnum, then alnum/dot/dash/underscore,
// max 120 chars before the extension, exactly one recognized extension at the
// end. No slashes, no backslashes, no "..", no leading dot, no spaces.
const FILENAME_RE = new RegExp(
  `^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\\.(${ALLOWED_EXTENSIONS.map(escapeRe).join('|')})$`
);

const REQUEST_TIMEOUT_MS = 15_000;
const HEADERS_TIMEOUT_MS = 10_000;

function requireEnv(name) {
  const v = process.env[name];
  if (!v) {
    // Fail fast and loud at startup — never silently run without TLS material
    // or an API key, and never fall back to a default secret.
    // eslint-disable-next-line no-console
    console.error(JSON.stringify({ level: 'FATAL', msg: `missing required env var ${name}` }));
    process.exit(1);
  }
  return v;
}

function escapeRe(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// ------------------------------------------------------------- log/util

function log(level, msg, extra) {
  // Structured, single-line JSON to stdout — captured by `docker logs`.
  // Never logs the API key or file contents.
  // eslint-disable-next-line no-console
  console.log(JSON.stringify({ ts: new Date().toISOString(), level, msg, ...extra }));
}

function requestId() {
  return crypto.randomUUID();
}

function sendJson(res, statusCode, body) {
  const payload = Buffer.from(JSON.stringify(body));
  res.writeHead(statusCode, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': payload.length,
  });
  res.end(payload);
}

function sendError(res, statusCode, code, message, rid) {
  // Deliberately minimal error bodies — no stack traces, no internal paths.
  sendJson(res, statusCode, { error: code, message, request_id: rid });
}

// --------------------------------------------------------- path safety

/**
 * Resolves `rawName` against `rootDir`, rejecting anything that is not a
 * single, safely-named file directly inside that root.
 *
 * Defends against: path traversal ("..", absolute paths, backslashes,
 * null bytes), and symlink escapes (by resolving the REAL path post-
 * symlink-resolution for anything that already exists, and re-checking
 * it is still inside the resolved root).
 *
 * Returns { ok: true, targetPath } or { ok: false, reason }.
 */
async function resolveSafeTarget(rootDir, rawName) {
  if (typeof rawName !== 'string' || rawName.length === 0) {
    return { ok: false, reason: 'EMPTY_NAME' };
  }
  if (rawName.includes('\0')) {
    return { ok: false, reason: 'NULL_BYTE' };
  }
  if (rawName.includes('/') || rawName.includes('\\')) {
    return { ok: false, reason: 'PATH_SEPARATOR_NOT_ALLOWED' };
  }
  if (!FILENAME_RE.test(rawName)) {
    return { ok: false, reason: 'FILENAME_NOT_ALLOWED' };
  }

  const resolvedRoot = await fsp.realpath(rootDir); // root itself must exist
  const candidate = path.resolve(resolvedRoot, rawName);

  // Belt-and-suspenders: resolve() + join() above already can't escape
  // given there's no separator in rawName, but re-verify explicitly so
  // this invariant doesn't silently rot if the construction above ever
  // changes.
  if (path.dirname(candidate) !== resolvedRoot) {
    return { ok: false, reason: 'ESCAPES_ROOT' };
  }

  // If the target already exists, resolve it through any symlink and
  // confirm the REAL path is still inside the root (rejects a pre-planted
  // symlink pointing outside FILES_ROOT).
  let lst;
  try {
    lst = await fsp.lstat(candidate);
  } catch (e) {
    if (e.code === 'ENOENT') {
      return { ok: true, targetPath: candidate, exists: false };
    }
    return { ok: false, reason: 'STAT_FAILED' };
  }

  if (lst.isSymbolicLink()) {
    return { ok: false, reason: 'SYMLINK_NOT_ALLOWED' };
  }
  if (!lst.isFile()) {
    return { ok: false, reason: 'NOT_A_REGULAR_FILE' };
  }

  const real = await fsp.realpath(candidate);
  if (path.dirname(real) !== resolvedRoot) {
    return { ok: false, reason: 'ESCAPES_ROOT' };
  }

  return { ok: true, targetPath: candidate, exists: true };
}

// ------------------------------------------------------------------ auth

let expectedApiKey; // loaded once at startup — see loadApiKey()/main()

async function loadApiKey() {
  const raw = (await fsp.readFile(API_KEY_FILE, 'utf8')).trim();
  if (!raw) {
    log('FATAL', 'API key file is empty');
    process.exit(1);
  }
  expectedApiKey = raw;
}

function isAuthorized(req) {
  const provided = req.headers['x-api-key'];
  if (typeof provided !== 'string' || provided.length === 0) return false;

  const a = Buffer.from(provided);
  const b = Buffer.from(expectedApiKey);
  if (a.length !== b.length) return false; // length itself is not secret
  return crypto.timingSafeEqual(a, b);
}

// ------------------------------------------------------------- handlers

async function handleHealthz(req, res) {
  let inputOk = false;
  let outputOk = false;
  let intermediateOk = false;
  try {
    await fsp.access(INPUT_DIR, fs.constants.R_OK);
    inputOk = true;
  } catch { /* leave false */ }
  try {
    await fsp.access(OUTPUT_DIR, fs.constants.W_OK);
    outputOk = true;
  } catch { /* leave false */ }
  try {
    await fsp.access(INTERMEDIATE_DIR, fs.constants.W_OK);
    intermediateOk = true;
  } catch { /* leave false */ }

  const ok = inputOk && outputOk && intermediateOk;
  sendJson(res, ok ? 200 : 503, {
    status: ok ? 'ok' : 'degraded',
    input_dir_ok: inputOk,
    output_dir_ok: outputOk,
    intermediate_dir_ok: intermediateOk,
  });
}

async function sha256File(filePath) {
  const hash = crypto.createHash('sha256');
  await new Promise((resolve, reject) => {
    const stream = fs.createReadStream(filePath);
    stream.on('data', (chunk) => hash.update(chunk));
    stream.on('end', resolve);
    stream.on('error', reject);
  });
  return hash.digest('hex');
}

async function handleListInput(req, res, rid) {
  let entries;
  try {
    entries = await fsp.readdir(INPUT_DIR, { withFileTypes: true });
  } catch (e) {
    log('ERROR', 'list input failed', { rid, error: String(e) });
    return sendError(res, 500, 'LIST_FAILED', 'could not list Input directory', rid);
  }

  const files = [];
  for (const ent of entries) {
    if (!ent.isFile()) continue; // skip directories/symlinks/etc. silently
    if (!FILENAME_RE.test(ent.name)) continue; // not an eligible workbook name
    try {
      const st = await fsp.stat(path.join(INPUT_DIR, ent.name));
      files.push({ name: ent.name, size: st.size, mtime: st.mtime.toISOString() });
    } catch {
      // Raced with a concurrent delete/move — skip rather than fail the whole listing.
    }
  }
  sendJson(res, 200, { files });
}

/**
 * Streams an already-resolved, existing file back as the response body.
 * Shared by the Input and Output content-read routes — the only
 * difference between the two is which root directory `name` was resolved
 * against, so the streaming/response-shaping logic lives here once.
 */
async function streamFile(res, targetPath, name, rid) {
  let st;
  try {
    st = await fsp.stat(targetPath);
  } catch {
    return sendError(res, 404, 'NOT_FOUND', 'no such file', rid);
  }

  res.writeHead(200, {
    'Content-Type': 'application/octet-stream',
    'Content-Length': st.size,
    'Content-Disposition': `attachment; filename="${name}"`,
  });
  const stream = fs.createReadStream(targetPath);
  stream.on('error', (e) => {
    log('ERROR', 'stream read failed', { rid, error: String(e) });
    res.destroy();
  });
  stream.pipe(res);
}

/**
 * Generic "read a file's content back" handler for a given zone root
 * (INPUT_DIR or OUTPUT_DIR). Resolution is scoped to `rootDir` via
 * resolveSafeTarget exactly as every other route is — the Output route
 * can never resolve to a file under INPUT_DIR (or vice versa, or Reference,
 * or anywhere else), because `rootDir` is a fixed constant, never derived
 * from request input.
 */
async function handleGetFile(req, res, rootDir, name, rid) {
  const resolved = await resolveSafeTarget(rootDir, name);
  if (!resolved.ok) return sendError(res, 400, 'INVALID_PATH', resolved.reason, rid);
  if (!resolved.exists) return sendError(res, 404, 'NOT_FOUND', 'no such file', rid);
  return streamFile(res, resolved.targetPath, name, rid);
}

async function handleMetadata(req, res, rootDir, name, rid) {
  const resolved = await resolveSafeTarget(rootDir, name);
  if (!resolved.ok) return sendError(res, 400, 'INVALID_PATH', resolved.reason, rid);
  if (!resolved.exists) return sendError(res, 404, 'NOT_FOUND', 'no such file', rid);

  const st = await fsp.stat(resolved.targetPath);
  const sha256 = await sha256File(resolved.targetPath);
  sendJson(res, 200, { name, size: st.size, mtime: st.mtime.toISOString(), sha256 });
}

/**
 * Publishes `name` into `rootDir` (OUTPUT_DIR or INTERMEDIATE_DIR — the only
 * two zones with a PUT route). Identical stage-then-atomic-rename logic for
 * both; `rootDir` is a fixed constant at each call site, never derived from
 * request input, so a caller can never redirect a write across zones.
 */
async function handlePutFile(req, res, rootDir, name, rid) {
  const resolved = await resolveSafeTarget(rootDir, name);
  if (!resolved.ok) return sendError(res, 400, 'INVALID_PATH', resolved.reason, rid);
  if (resolved.exists) {
    // Deliberate safety-first default: never silently overwrite a
    // published file. Callers needing a fresh write use a new
    // (e.g. run-id-stamped) name.
    return sendError(res, 409, 'ALREADY_EXISTS', 'file already exists; will not overwrite', rid);
  }

  const contentLengthHeader = req.headers['content-length'];
  if (contentLengthHeader && Number(contentLengthHeader) > MAX_UPLOAD_BYTES) {
    req.resume(); // drain so the client isn't left hanging
    return sendError(res, 413, 'TOO_LARGE', `exceeds MAX_UPLOAD_BYTES=${MAX_UPLOAD_BYTES}`, rid);
  }

  const resolvedRoot = await fsp.realpath(rootDir);
  const tmpName = `.upload-${crypto.randomUUID()}.tmp`;
  const tmpPath = path.join(resolvedRoot, tmpName);

  let bytesWritten = 0;
  let aborted = false;
  const fh = await fsp.open(tmpPath, 'wx'); // exclusive create — fails if it already exists
  const writeStream = fh.createWriteStream();

  await new Promise((resolve, reject) => {
    req.on('data', (chunk) => {
      bytesWritten += chunk.length;
      if (bytesWritten > MAX_UPLOAD_BYTES) {
        aborted = true;
        writeStream.destroy();
        req.destroy();
        reject(new Error('TOO_LARGE'));
        return;
      }
      if (!writeStream.write(chunk)) {
        req.pause();
        writeStream.once('drain', () => req.resume());
      }
    });
    req.on('end', () => writeStream.end());
    req.on('error', reject);
    writeStream.on('error', reject);
    writeStream.on('finish', resolve);
  }).catch(async (e) => {
    aborted = true;
    try { await fsp.unlink(tmpPath); } catch { /* best effort cleanup */ }
    if (e.message !== 'TOO_LARGE') throw e;
  });

  if (aborted) {
    return sendError(res, 413, 'TOO_LARGE', `exceeds MAX_UPLOAD_BYTES=${MAX_UPLOAD_BYTES}`, rid);
  }

  // Final destination check right before publish, closing the narrow race
  // where something was created at this name between our earlier check
  // and now.
  let lst;
  try {
    lst = await fsp.lstat(resolved.targetPath);
  } catch { /* ENOENT expected — good */ }
  if (lst) {
    try { await fsp.unlink(tmpPath); } catch { /* best effort */ }
    return sendError(res, 409, 'ALREADY_EXISTS', 'file already exists; will not overwrite', rid);
  }

  await fsp.rename(tmpPath, resolved.targetPath); // atomic on the same volume
  const st = await fsp.stat(resolved.targetPath);
  const sha256 = await sha256File(resolved.targetPath);
  log('INFO', 'file published', { rid, name, zone: path.basename(rootDir), size: st.size });
  sendJson(res, 201, { name, size: st.size, sha256 });
}

// ------------------------------------------------------------- routing

async function router(req, res) {
  const rid = requestId();
  const url = new URL(req.url, 'https://internal.invalid');
  const parts = url.pathname.split('/').filter(Boolean); // e.g. ['files','input','x.xlsx']

  log('INFO', 'request', { rid, method: req.method, path: url.pathname });

  try {
    if (req.method === 'GET' && parts.length === 1 && parts[0] === 'healthz') {
      return await handleHealthz(req, res);
    }

    // Everything below requires auth.
    if (!isAuthorized(req)) {
      return sendError(res, 401, 'UNAUTHORIZED', 'missing or invalid X-API-Key', rid);
    }

    if (req.method === 'GET' && parts.length === 2 && parts[0] === 'files' && parts[1] === 'input') {
      return await handleListInput(req, res, rid);
    }
    if (req.method === 'GET' && parts.length === 3 && parts[0] === 'files' && parts[1] === 'input') {
      return await handleGetFile(req, res, INPUT_DIR, parts[2], rid);
    }
    if (req.method === 'GET' && parts.length === 4 && parts[0] === 'files' && parts[1] === 'input' && parts[3] === 'metadata') {
      return await handleMetadata(req, res, INPUT_DIR, parts[2], rid);
    }
    if (req.method === 'PUT' && parts.length === 3 && parts[0] === 'files' && parts[1] === 'output') {
      return await handlePutFile(req, res, OUTPUT_DIR, parts[2], rid);
    }
    if (req.method === 'GET' && parts.length === 3 && parts[0] === 'files' && parts[1] === 'output') {
      return await handleGetFile(req, res, OUTPUT_DIR, parts[2], rid);
    }
    if (req.method === 'GET' && parts.length === 4 && parts[0] === 'files' && parts[1] === 'output' && parts[3] === 'metadata') {
      return await handleMetadata(req, res, OUTPUT_DIR, parts[2], rid);
    }

    // Intermediate zone (added 2026-11-04): non-customer-visible publish
    // target for WF-4/WF-5's diagnostic workbooks. Same three routes as
    // Output, same handlers, different root — see the header comment.
    if (req.method === 'PUT' && parts.length === 3 && parts[0] === 'files' && parts[1] === 'intermediate') {
      return await handlePutFile(req, res, INTERMEDIATE_DIR, parts[2], rid);
    }
    if (req.method === 'GET' && parts.length === 3 && parts[0] === 'files' && parts[1] === 'intermediate') {
      return await handleGetFile(req, res, INTERMEDIATE_DIR, parts[2], rid);
    }
    if (req.method === 'GET' && parts.length === 4 && parts[0] === 'files' && parts[1] === 'intermediate' && parts[3] === 'metadata') {
      return await handleMetadata(req, res, INTERMEDIATE_DIR, parts[2], rid);
    }

    return sendError(res, 404, 'NO_SUCH_ROUTE', 'no matching route', rid);
  } catch (e) {
    log('ERROR', 'unhandled handler error', { rid, error: String(e) });
    if (!res.headersSent) sendError(res, 500, 'INTERNAL_ERROR', 'unexpected error', rid);
  }
}

// --------------------------------------------------------------- main

function createServer() {
  const options = {
    cert: fs.readFileSync(TLS_CERT_PATH),
    key: fs.readFileSync(TLS_KEY_PATH),
  };
  const server = https.createServer(options, (req, res) => {
    router(req, res).catch((e) => {
      log('ERROR', 'router crashed', { error: String(e) });
      if (!res.headersSent) sendError(res, 500, 'INTERNAL_ERROR', 'unexpected error', 'n/a');
    });
  });
  server.requestTimeout = REQUEST_TIMEOUT_MS;
  server.headersTimeout = HEADERS_TIMEOUT_MS;
  return server;
}

async function main() {
  await loadApiKey();

  for (const dir of [INPUT_DIR, OUTPUT_DIR, INTERMEDIATE_DIR]) {
    await fsp.mkdir(dir, { recursive: true });
  }

  const server = createServer();
  server.listen(PORT, () => {
    log('INFO', 'listening', { port: PORT, inputDir: INPUT_DIR, outputDir: OUTPUT_DIR, intermediateDir: INTERMEDIATE_DIR });
  });
}

if (require.main === module) {
  main().catch((e) => {
    log('FATAL', 'startup failed', { error: String(e) });
    process.exit(1);
  });
}

module.exports = { createServer, resolveSafeTarget, FILENAME_RE, loadApiKey, INPUT_DIR, OUTPUT_DIR, INTERMEDIATE_DIR };
