"""(tools/redeploy_workbook_builder.py) Rebuild medreich-workbook-builder:mis-v9 from the repo and (re)create the MIS builder container with the
identical run configuration. First time only: the previous container is stopped and kept as
medreich-mis-workbook-builder-v8-rollback (nothing is deleted). Subsequent runs replace the v9 container
(forward-fix inside the same tag, as every earlier cycle). Secrets are read from the old container's config and
never printed."""
import json, subprocess, sys, time
REPO = r'C:\Medreich-Replica\Medreich-MIS-Dev\repo\services\mis_workbook_builder'
NAME, TAG = 'medreich-mis-workbook-builder', 'medreich-workbook-builder:mis-v9'
ROLLBACK = 'medreich-mis-workbook-builder-v8-rollback'


def sh(*a, check=True):
    r = subprocess.run(a, capture_output=True, text=True)
    if check and r.returncode:
        print(r.stdout[-1500:], r.stderr[-1500:]); sys.exit(f'FAILED: {" ".join(a[:3])}')
    return r


# 1. build
r = sh('docker', 'build', '-q', '-f', 'Dockerfile.mis', '-t', TAG, '.', check=False) if False else subprocess.run(
    ['docker', 'build', '-q', '-f', 'Dockerfile.mis', '-t', TAG, '.'], cwd=REPO, capture_output=True, text=True)
if r.returncode:
    print(r.stdout[-2000:], r.stderr[-2000:]); sys.exit('build failed')
print('built', TAG, r.stdout.strip()[:19])

# 2. read the current container's config
cur = json.loads(sh('docker', 'inspect', NAME).stdout)[0]
img = cur['Config']['Image']
env = [e for e in cur['Config']['Env'] if e.split('=')[0] in ('PORT', 'API_KEY_FILE', 'TLS_CERT', 'TLS_KEY', 'IH_CONFIG_DIR', 'MALLOC_ARENA_MAX')]
hc = cur['HostConfig']
args = ['docker', 'run', '-d', '--name', NAME, '--network', hc['NetworkMode'], '-p', '127.0.0.1:18444:8443',
        '--memory', str(hc['Memory']), '--user', cur['Config'].get('User') or 'wbbuilder']
for b in hc['Binds']:
    args += ['-v', b]
for e in env:
    args += ['-e', e]
args.append(TAG)

# 3. keep rollback once, then replace
if img != TAG:
    names = sh('docker', 'ps', '-a', '--format', '{{.Names}}').stdout.split()
    assert ROLLBACK not in names, 'rollback name already exists - stop and inspect manually'
    sh('docker', 'stop', NAME)
    sh('docker', 'rename', NAME, ROLLBACK)
    print('previous container kept as', ROLLBACK, '(stopped, image', img + ')')
else:
    sh('docker', 'rm', '-f', NAME)
    print('replaced existing v9 container')
sh(*args)
time.sleep(8)
print(sh('docker', 'ps', '--filter', f'name=^{NAME}$', '--format', '{{.Names}} {{.Image}} {{.Status}}').stdout.strip())
