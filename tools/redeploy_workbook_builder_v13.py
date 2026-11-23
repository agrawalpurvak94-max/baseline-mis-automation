"""(tools/redeploy_workbook_builder_v13.py) 2026-11-23 cutover of the MIS Workbook Builder to medreich-workbook-builder:mis-v13 (client feedback on
the April MIS: PL INR checkpoint AT101, C12 Budget link, Budget tab follows the upload's formatting, BS PL Format visible months, dormant units in
Manufacturing, Sales Promotion all-SGNA).

Same controlled swap the earlier cycles used, nothing deleted:
  1. the previous image is already tagged medreich-workbook-builder:mis-v12-rollback-pre-client-feedback-20261123 (done BEFORE this script runs);
  2. build the new image from services/mis_workbook_builder/Dockerfile.mis;
  3. stop the running container and RENAME it medreich-mis-workbook-builder-v12-rollback (kept, stopped);
  4. start the new image under the ORIGINAL name on the same network (n8n resolves the builder by that Docker DNS name on mis-net -- a container
     under any other name or network proves nothing about the real orchestration path).
Run configuration (network, port, memory, user, binds, env) is copied from the old container; secrets are never printed."""
import json
import subprocess
import sys
import time

REPO = r'C:\Medreich-Replica\Medreich-MIS-Dev\repo\services\mis_workbook_builder'
NAME, TAG = 'medreich-mis-workbook-builder', 'medreich-workbook-builder:mis-v13'
ROLLBACK = 'medreich-mis-workbook-builder-v12-rollback'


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

if cur['Config']['Image'] == TAG:      # a forward-fix inside the same tag: the v12 rollback container already exists, replace only the v13 one
    sh('docker', 'rm', '-f', NAME)
    print('replaced the existing mis-v13 container (the v12 rollback is untouched)')
else:
    names = sh('docker', 'ps', '-a', '--format', '{{.Names}}').stdout.split()
    assert ROLLBACK not in names, 'rollback name already exists - stop and inspect manually'
    sh('docker', 'stop', NAME)
    sh('docker', 'rename', NAME, ROLLBACK)
    print('previous container kept as', ROLLBACK, '(stopped)')
sh(*args)
time.sleep(8)
print(sh('docker', 'ps', '--filter', f'name=^{NAME}$', '--format', '{{.Names}} {{.Image}} {{.Status}}').stdout.strip())
