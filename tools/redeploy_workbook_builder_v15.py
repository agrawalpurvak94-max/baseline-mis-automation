"""(tools/redeploy_workbook_builder_v14.py) 2026-11-24 cutover of the MIS Workbook Builder to medreich-workbook-builder:mis-v14 (a second
round of client feedback on the April MIS, 27 items across PL USD/PL INR/BS PL Format/Plant wise/Plant wise P&L/Plant wise Exp, plus a
regression fix for PL INR D8/D9/AC9/AC10 not carrying past April, plus a new Manual Entries section for qty:*/plant_exp:* keys).

Same controlled swap the earlier cycles used, nothing deleted:
  1. the previous image is already tagged medreich-workbook-builder:mis-v14-rollback-pre-20261124-client-feedback (done BEFORE this script runs);
  2. build the new image from services/mis_workbook_builder/Dockerfile.mis;
  3. stop/remove the (already-exited) container and recreate it under the ORIGINAL name on the same network (n8n resolves the builder by that
     Docker DNS name on mis-net -- a container under any other name or network proves nothing about the real orchestration path);
  4. the mis-v13 container itself is left in place, stopped, renamed as the rollback (not deleted).
"""
import json
import subprocess
import sys
import time

REPO = r'C:\Users\suruc\AppData\Local\Temp\claude\9f07eadd36fcbdeb\ac7c92c3-117c-486c-84d8-f599c456c94f\scratchpad\ctx'  # clean copy: HEAD versions of the unrelated perf files, no mis_sap_stream.py
NAME, TAG = 'medreich-mis-workbook-builder', 'medreich-workbook-builder:mis-v15'
ROLLBACK = 'medreich-mis-workbook-builder-v14-rollback'


def sh(*a, check=True):
    r = subprocess.run(a, capture_output=True, text=True)
    if check and r.returncode:
        print(r.stdout[-1500:], r.stderr[-1500:])
        sys.exit(f'FAILED: {" ".join(a[:3])}')
    return r


r = subprocess.run(['docker', 'build', '-q', '-f', 'Dockerfile.mis', '-t', TAG, '.'], cwd=REPO, capture_output=True, text=True)
if r.returncode:
    print(r.stdout[-2000:], r.stderr[-2000:])
    sys.exit('build failed')
print('built', TAG, r.stdout.strip()[:19])

cur = json.loads(sh('docker', 'inspect', NAME).stdout)[0]
env = [e for e in cur['Config']['Env'] if e.split('=')[0] in ('PORT', 'API_KEY_FILE', 'TLS_CERT', 'TLS_KEY', 'IH_CONFIG_DIR', 'MALLOC_ARENA_MAX')]
hc = cur['HostConfig']
args = ['docker', 'run', '-d', '--name', NAME, '--network', hc['NetworkMode'], '-p', '127.0.0.1:18444:8443',
        '--user', cur['Config'].get('User') or 'wbbuilder']
if hc.get('Memory'):
    args += ['--memory', str(hc['Memory'])]
for b in hc['Binds']:
    args += ['-v', b]
for e in env:
    args += ['-e', e]
args.append(TAG)

names = sh('docker', 'ps', '-a', '--format', '{{.Names}}').stdout.split()
assert ROLLBACK not in names, 'rollback name already exists - stop and inspect manually'
# stop the running mis-v14 container (kept, not deleted) and rename it aside
sh('docker', 'stop', NAME)
sh('docker', 'rename', NAME, ROLLBACK)
print('previous container kept as', ROLLBACK, '(stopped, exited)')
sh(*args)
time.sleep(8)
print(sh('docker', 'ps', '--filter', f'name=^{NAME}$', '--format', '{{.Names}} {{.Image}} {{.Status}}').stdout.strip())
