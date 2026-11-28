"""2026-11-28 cutover of the MIS Workbook Builder to medreich-workbook-builder:mis-v18 (client feedback: PL INR row 15
"Other Operational Income" gets its own section-E input, V0038, on top of its existing EPCG / asset-sale reclasses).

Same controlled swap as v17, nothing deleted:
  1. the previous image is tagged medreich-workbook-builder:mis-v17-rollback-pre-pl-inr-ooi-20261128 (done BEFORE this runs);
  2. build from services/mis_workbook_builder/Dockerfile.mis in the authoritative working tree;
  3. the running container is stopped, renamed to the v17 rollback name (kept, not deleted), and the new image is started
     under the ORIGINAL name on the same network (n8n resolves the builder by Docker DNS name on mis-net).
"""
import json
import subprocess
import sys
import time

REPO = r'C:\Medreich-Replica\Medreich-MIS-Dev\repo\services\mis_workbook_builder'
NAME, TAG = 'medreich-mis-workbook-builder', 'medreich-workbook-builder:mis-v18'
ROLLBACK = 'medreich-mis-workbook-builder-v17-rollback'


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
# stop the running mis-v16 container (kept, not deleted) and rename it aside
sh('docker', 'stop', NAME)
sh('docker', 'rename', NAME, ROLLBACK)
print('previous container kept as', ROLLBACK, '(stopped, exited)')
sh(*args)
time.sleep(8)
print(sh('docker', 'ps', '--filter', f'name=^{NAME}$', '--format', '{{.Names}} {{.Image}} {{.Status}}').stdout.strip())
