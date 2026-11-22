"""Headless Direct-mode run through the Finance UI's own pipeline (validated job -> _run), bypassing only the
'same submission already completed' guard so iterations can be re-run. It does NOT bypass the one-run-per-period rule:
pipeline._run checks mis.fn_period_run_block first, so a period that already has a current report must be superseded first.
usage: set MIS_TRIAL_INPUT_DIR to the folder holding the month's RAW TB and 'Budget 26 -27.xlsx', then
       python -I tools/run_ui_job_headless.py YYYY-MM [fx]"""
import sys, json, os, time
UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 'mis_tester_ui')
sys.path.insert(0, UI); sys.path.insert(0, os.path.dirname(UI))
os.chdir(UI)
import pipeline as P

period = sys.argv[1]; y, m = int(period[:4]), int(period[5:7])
fx = sys.argv[2] if len(sys.argv) > 2 else ''
TM = os.environ.get('MIS_TRIAL_INPUT_DIR', '')
if not TM or not os.path.isdir(TM):
    sys.exit('Set MIS_TRIAL_INPUT_DIR to the folder that holds the month RAW TB and the Budget workbook.')
names = {4: 'April RAW TB.xlsx', 5: 'May Raw TB.xlsx', 6: 'June Raw TB.xlsx', 7: 'July Raw TB.xlsx', 8: 'August RAW TB.xlsx'}
rawn = names[m]
raw = (rawn, open(os.path.join(TM, rawn), 'rb').read())
bud = ('Budget 26 -27.xlsx', open(os.path.join(TM, 'Budget 26 -27.xlsx'), 'rb').read())
job = P.new_job('direct', y, m, fx)
P.validate_direct(job, raw, bud)
job = P.load_job(job['job_id'])
print('job', job['job_id'][:8], 'state', job['state'])
if job['state'] != 'ready':
    print(json.dumps(job['validation'], indent=1)[:2500]); sys.exit(2)
print('warnings:', [str(w)[:160] for w in job['validation'].get('warnings', [])][:5])
P._ACTIVE['job_id'] = job['job_id']
t = time.time()
P._run(job['job_id'])
job = P.load_job(job['job_id'])
r = job.get('result') or {}
# the JOB state is the truth: the WF-6 status below can say REVIEW while publication failed (found live 2026-11-20)
print(('OK  ' if job['state'] in ('completed', 'review') else 'FAILED  ') + f"job state={job['state']} ({time.time()-t:.0f}s)")
print('status', r.get('status'), '| chain_completed', r.get('chain_completed'), '| failure_count', r.get('failure_count'), '| run_id', r.get('master_run_id') or r.get('run_id'))
print('final_path', r.get('final_path'))
print('stages', {k: v.get('state') if isinstance(v, dict) else v for k, v in (job.get('stages') or {}).items()})
if job['state'] == 'failed':
    print('error', str(job.get('error'))[:1500])
