'use strict';

/*
 * Offline, no-Docker regression + new-feature test suite for
 * medreich-file-service's server.js. Spins up a REAL HTTPS instance of the
 * actual module (not a mock) on an ephemeral port, against a throwaway
 * FILES_ROOT and a throwaway self-signed cert/key/API-key — the same code
 * path main() uses, minus the fixed PORT and the /data default.
 *
 * Run: node --test test/
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const https = require('node:https');
const { execFileSync } = require('node:child_process');

let tmpRoot, inputDir, outputDir, intermediateDir, certPath, keyFile, apiKey, server, port;

const FIXTURE_NAME = 'MIS_FBL3N_2026-08.xlsx';
const FIXTURE_BYTES = Buffer.from('fixture input content for the file-service offline suite\n');

test.before(async () => {
  tmpRoot = await fsp.mkdtemp(path.join(os.tmpdir(), 'mis-fs-test-'));
  inputDir = path.join(tmpRoot, 'Input');
  outputDir = path.join(tmpRoot, 'Output');
  intermediateDir = path.join(tmpRoot, 'Intermediate');
  await fsp.mkdir(inputDir, { recursive: true });
  await fsp.mkdir(outputDir, { recursive: true });
  await fsp.mkdir(intermediateDir, { recursive: true });
  await fsp.writeFile(path.join(inputDir, FIXTURE_NAME), FIXTURE_BYTES);

  certPath = path.join(tmpRoot, 'test.crt');
  const keyPath = path.join(tmpRoot, 'test.key');
  execFileSync('openssl', [
    'req', '-x509', '-newkey', 'rsa:2048', '-keyout', keyPath, '-out', certPath,
    '-days', '1', '-nodes', '-subj', '/CN=localhost',
    '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1',
  ], { stdio: 'pipe' });

  apiKey = crypto.randomBytes(16).toString('hex');
  keyFile = path.join(tmpRoot, 'key.txt');
  await fsp.writeFile(keyFile, apiKey + '\n');

  // Module-level consts in server.js read these env vars at require() time,
  // so they must be set before the first require.
  process.env.FILES_ROOT = tmpRoot;
  process.env.TLS_CERT = certPath;
  process.env.TLS_KEY = keyPath;
  process.env.API_KEY_FILE = keyFile;

  // eslint-disable-next-line global-require
  const mod = require('../server.js');
  await mod.loadApiKey();
  server = mod.createServer();
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  port = server.address().port;
});

test.after(async () => {
  await new Promise((resolve) => server.close(resolve));
  await fsp.rm(tmpRoot, { recursive: true, force: true });
});

function call(method, urlPath, { auth = true, apiKeyOverride, body } = {}) {
  return new Promise((resolve, reject) => {
    const headers = {};
    if (auth) headers['x-api-key'] = apiKeyOverride ?? apiKey;
    if (body !== undefined) headers['content-length'] = Buffer.byteLength(body);
    const req = https.request(
      { host: 'localhost', port, path: urlPath, method, headers, ca: fs.readFileSync(certPath) },
      (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
      }
    );
    req.on('error', reject);
    if (body !== undefined) req.write(body);
    req.end();
  });
}

function json(buf) {
  try { return JSON.parse(buf.toString('utf8')); } catch { return null; }
}

// --------------------------------------------------------- pure-function tests

test('resolveSafeTarget: rejects path separators, traversal, and null bytes', async () => {
  const { resolveSafeTarget } = require('../server.js');
  for (const bad of ['../secret.xlsx', 'a/b.xlsx', 'a\\b.xlsx', 'x\0y.xlsx', '', '.hidden.xlsx', 'file.exe']) {
    const r = await resolveSafeTarget(outputDir, bad);
    assert.equal(r.ok, false, `expected rejection for ${JSON.stringify(bad)}, got ${JSON.stringify(r)}`);
  }
});

test('resolveSafeTarget: accepts a valid name that does not yet exist', async () => {
  const { resolveSafeTarget } = require('../server.js');
  const r = await resolveSafeTarget(outputDir, 'MIS_NEWFILE_2026-10.xlsx');
  assert.equal(r.ok, true);
  assert.equal(r.exists, false);
});

test('resolveSafeTarget: accepts and finds an existing file', async () => {
  const { resolveSafeTarget } = require('../server.js');
  const r = await resolveSafeTarget(inputDir, FIXTURE_NAME);
  assert.equal(r.ok, true);
  assert.equal(r.exists, true);
});

if (process.platform !== 'win32') {
  test('resolveSafeTarget: rejects a symlink even when the link name itself is valid', async () => {
    const { resolveSafeTarget } = require('../server.js');
    const outsideTarget = path.join(tmpRoot, 'outside.xlsx');
    await fsp.writeFile(outsideTarget, 'should never be reachable');
    const linkPath = path.join(outputDir, 'MIS_LINK_2026-10.xlsx');
    await fsp.symlink(outsideTarget, linkPath);
    const r = await resolveSafeTarget(outputDir, 'MIS_LINK_2026-10.xlsx');
    assert.equal(r.ok, false);
    assert.equal(r.reason, 'SYMLINK_NOT_ALLOWED');
    await fsp.unlink(linkPath);
  });
}

// --------------------------------------------------------------- auth tests

test('healthz needs no auth and reports all three zones ok', async () => {
  const r = await call('GET', '/healthz', { auth: false });
  assert.equal(r.status, 200);
  assert.deepEqual(json(r.body), {
    status: 'ok', input_dir_ok: true, output_dir_ok: true, intermediate_dir_ok: true,
  });
});

test('every non-healthz route 401s with no X-API-Key', async () => {
  const r = await call('GET', '/files/input', { auth: false });
  assert.equal(r.status, 401);
  assert.equal(json(r.body).error, 'UNAUTHORIZED');
});

test('every non-healthz route 401s with a wrong X-API-Key of the same length', async () => {
  const r = await call('GET', '/files/input', { apiKeyOverride: 'x'.repeat(apiKey.length) });
  assert.equal(r.status, 401);
});

// ------------------------------------------------------------- Input (regression)

test('list Input returns exactly the fixture file', async () => {
  const r = await call('GET', '/files/input');
  assert.equal(r.status, 200);
  const names = json(r.body).files.map((f) => f.name);
  assert.deepEqual(names, [FIXTURE_NAME]);
});

test('download Input file returns byte-identical content', async () => {
  const r = await call('GET', `/files/input/${FIXTURE_NAME}`);
  assert.equal(r.status, 200);
  assert.ok(r.body.equals(FIXTURE_BYTES));
});

test('Input metadata sha256 matches the real file', async () => {
  const r = await call('GET', `/files/input/${FIXTURE_NAME}/metadata`);
  assert.equal(r.status, 200);
  const expected = crypto.createHash('sha256').update(FIXTURE_BYTES).digest('hex');
  assert.equal(json(r.body).sha256, expected);
});

test('missing Input file -> 404', async () => {
  const r = await call('GET', '/files/input/MIS_MISSING_1999-01.xlsx');
  assert.equal(r.status, 404);
  assert.equal(json(r.body).error, 'NOT_FOUND');
});

test('PUT into Input is not routed -> 404', async () => {
  const r = await call('PUT', `/files/input/${FIXTURE_NAME}`, { body: Buffer.from('x') });
  assert.equal(r.status, 404);
});

// ----------------------------------------------------- Output: the actual fix

const OUT_NAME = 'MIS_WF4OUTPUT_2026-07.xlsx';
const OUT_BYTES = Buffer.from('published WF-4 output workbook bytes, for round-trip verification\n');

test('PUT a new Output file publishes it (201 + sha256)', async () => {
  const r = await call('PUT', `/files/output/${OUT_NAME}`, { body: OUT_BYTES });
  assert.equal(r.status, 201);
  const expected = crypto.createHash('sha256').update(OUT_BYTES).digest('hex');
  assert.equal(json(r.body).sha256, expected);
});

test('GET /files/output/:name (the new route) returns byte-identical content', async () => {
  const r = await call('GET', `/files/output/${OUT_NAME}`);
  assert.equal(r.status, 200);
  assert.equal(r.headers['content-type'], 'application/octet-stream');
  assert.ok(r.body.equals(OUT_BYTES), 'downloaded bytes must equal uploaded bytes exactly');
});

test('downloaded Output file sha256 matches the metadata route and the upload sha256', async () => {
  const dl = await call('GET', `/files/output/${OUT_NAME}`);
  const md = await call('GET', `/files/output/${OUT_NAME}/metadata`);
  const expected = crypto.createHash('sha256').update(OUT_BYTES).digest('hex');
  assert.equal(crypto.createHash('sha256').update(dl.body).digest('hex'), expected);
  assert.equal(json(md.body).sha256, expected);
});

test('GET Output file content without an API key -> 401 (never served unauthenticated)', async () => {
  const r = await call('GET', `/files/output/${OUT_NAME}`, { auth: false });
  assert.equal(r.status, 401);
});

test('GET Output file content with a wrong API key -> 401', async () => {
  const r = await call('GET', `/files/output/${OUT_NAME}`, { apiKeyOverride: 'x'.repeat(apiKey.length) });
  assert.equal(r.status, 401);
});

test('GET a non-existent Output file -> 404, never 200', async () => {
  const r = await call('GET', '/files/output/MIS_NEVER_PUBLISHED_2026-07.xlsx');
  assert.equal(r.status, 404);
  assert.equal(json(r.body).error, 'NOT_FOUND');
});

test('GET Output content rejects an invalid filename -> 400, never 200', async () => {
  const r = await call('GET', '/files/output/not-a-valid-name.exe');
  assert.equal(r.status, 400);
  assert.equal(json(r.body).error, 'INVALID_PATH');
});

for (const [encoded, why] of [
  ['..%2F..%2Fsecrets%2Ffas_api_key.txt', 'encoded traversal'],
  ['..%5CInput%5Cx.xlsx', 'encoded backslash'],
  ['%2E%2E%2Fsecret.xlsx', 'encoded dot-dot-slash'],
]) {
  test(`GET /files/output/${why} -> 400/404, never 200 and never escapes OUTPUT_DIR`, async () => {
    const r = await call('GET', `/files/output/${encoded}`);
    assert.ok([400, 404].includes(r.status), `status was ${r.status}`);
  });
}

test('the new Output content route is scoped to OUTPUT_DIR: cannot read an Input-only file by name', async () => {
  // FIXTURE_NAME exists in Input but was never published to Output.
  const r = await call('GET', `/files/output/${FIXTURE_NAME}`);
  assert.equal(r.status, 404);
});

test('the Input content route is still scoped to INPUT_DIR: cannot read an Output-only file by name', async () => {
  // OUT_NAME exists in Output but was never placed in Input.
  const r = await call('GET', `/files/input/${OUT_NAME}`);
  assert.equal(r.status, 404);
});

test('re-PUTting the same Output name still refuses to overwrite -> 409 (unaffected by the new GET route)', async () => {
  const r = await call('PUT', `/files/output/${OUT_NAME}`, { body: Buffer.from('attempted overwrite') });
  assert.equal(r.status, 409);
  // and the content already published is still exactly what was first uploaded
  const dl = await call('GET', `/files/output/${OUT_NAME}`);
  assert.ok(dl.body.equals(OUT_BYTES));
});

test('DELETE on the Output content route is not routed -> 404', async () => {
  const r = await call('DELETE', `/files/output/${OUT_NAME}`);
  assert.equal(r.status, 404);
  assert.equal(json(r.body).error, 'NO_SUCH_ROUTE');
});

test('an unrelated path never matches any route -> 404 NO_SUCH_ROUTE', async () => {
  const r = await call('GET', '/files/reference/anything.xlsx');
  assert.equal(r.status, 404);
  assert.equal(json(r.body).error, 'NO_SUCH_ROUTE');
});

// ------------------------- Intermediate zone (2026-11-04 Workbook Consolidation task) -------------------------
// Mirrors every Output-zone test above exactly: same handlers, different root (INTERMEDIATE_DIR), so
// WF-4/WF-5 diagnostic workbooks get the identical publish-verify-hash guarantees without landing in
// the customer-visible Output folder.

const MID_NAME = 'MIS_WF4_REPORT_aaaaaaaaaaaa.xlsx';
const MID_BYTES = Buffer.from('published WF-4 diagnostic workbook bytes, for round-trip verification\n');

test('PUT a new Intermediate file publishes it (201 + sha256)', async () => {
  const r = await call('PUT', `/files/intermediate/${MID_NAME}`, { body: MID_BYTES });
  assert.equal(r.status, 201);
  const expected = crypto.createHash('sha256').update(MID_BYTES).digest('hex');
  assert.equal(json(r.body).sha256, expected);
});

test('GET /files/intermediate/:name returns byte-identical content', async () => {
  const r = await call('GET', `/files/intermediate/${MID_NAME}`);
  assert.equal(r.status, 200);
  assert.equal(r.headers['content-type'], 'application/octet-stream');
  assert.ok(r.body.equals(MID_BYTES), 'downloaded bytes must equal uploaded bytes exactly');
});

test('downloaded Intermediate file sha256 matches the metadata route and the upload sha256', async () => {
  const dl = await call('GET', `/files/intermediate/${MID_NAME}`);
  const md = await call('GET', `/files/intermediate/${MID_NAME}/metadata`);
  const expected = crypto.createHash('sha256').update(MID_BYTES).digest('hex');
  assert.equal(crypto.createHash('sha256').update(dl.body).digest('hex'), expected);
  assert.equal(json(md.body).sha256, expected);
});

test('GET Intermediate file content without an API key -> 401 (never served unauthenticated)', async () => {
  const r = await call('GET', `/files/intermediate/${MID_NAME}`, { auth: false });
  assert.equal(r.status, 401);
});

test('GET a non-existent Intermediate file -> 404, never 200', async () => {
  const r = await call('GET', '/files/intermediate/MIS_NEVER_PUBLISHED_2026-07.xlsx');
  assert.equal(r.status, 404);
  assert.equal(json(r.body).error, 'NOT_FOUND');
});

test('GET Intermediate content rejects an invalid filename -> 400, never 200', async () => {
  const r = await call('GET', '/files/intermediate/not-a-valid-name.exe');
  assert.equal(r.status, 400);
  assert.equal(json(r.body).error, 'INVALID_PATH');
});

test('the Intermediate content route is scoped to INTERMEDIATE_DIR: cannot read an Output-only file by name', async () => {
  // OUT_NAME exists in Output but was never published to Intermediate.
  const r = await call('GET', `/files/intermediate/${OUT_NAME}`);
  assert.equal(r.status, 404);
});

test('the Output content route is still scoped to OUTPUT_DIR: cannot read an Intermediate-only file by name', async () => {
  // MID_NAME exists in Intermediate but was never published to Output.
  const r = await call('GET', `/files/output/${MID_NAME}`);
  assert.equal(r.status, 404);
});

test('re-PUTting the same Intermediate name still refuses to overwrite -> 409', async () => {
  const r = await call('PUT', `/files/intermediate/${MID_NAME}`, { body: Buffer.from('attempted overwrite') });
  assert.equal(r.status, 409);
  const dl = await call('GET', `/files/intermediate/${MID_NAME}`);
  assert.ok(dl.body.equals(MID_BYTES));
});

test('DELETE on the Intermediate content route is not routed -> 404', async () => {
  const r = await call('DELETE', `/files/intermediate/${MID_NAME}`);
  assert.equal(r.status, 404);
  assert.equal(json(r.body).error, 'NO_SUCH_ROUTE');
});
