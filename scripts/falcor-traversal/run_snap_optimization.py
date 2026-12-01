"""Serial isolated QA then three independent GPU timing processes. Fail closed."""
import os,json,time,subprocess,argparse,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];base=ROOT/'build/traversal-investigation-1201/02-snap-optimization'
p=argparse.ArgumentParser();p.add_argument('--phase',choices=['qa','timing'],required=True);p.add_argument('--tag',default='r2');a=p.parse_args()
# Check existing GPU app before starting; never run benchmark processes concurrently.
check=subprocess.run(['tasklist','/FI','IMAGENAME eq Mogwai.exe','/FO','CSV','/NH'],capture_output=True,text=True,check=True)
assert 'mogwai.exe' not in check.stdout.lower(),check.stdout
if a.phase=='timing':
    qa=json.loads((base/f'qa-1201-{a.tag}/results.json').read_text())
    assert qa['complete'] and len(qa['qa'])==12, 'Exact QA must finish before timing'
runs=[('qa',1201)] if a.phase=='qa' else [('timing',1201),('timing',2201),('timing',3201)]
for phase,seed in runs:
    tag=f'{phase}-{seed}-{a.tag}';out=base/tag;assert not out.exists(),out
    cwd=base/(tag+'-cwd');cwd.mkdir(exist_ok=False)
    log=base/(tag+'.log');assert not log.exists(),log
    cmd=[str(base/'runtime/Mogwai.exe'),'--headless','--script',str(ROOT/'scripts/falcor-traversal/snap_optimization.py')]
    env=dict(os.environ,SNAP_OPT_OUTPUT=str(out),SNAP_OPT_PHASE=phase,SNAP_OPT_SEED=str(seed))
    start=time.time()
    with log.open('w',encoding='utf-8') as f:
        r=subprocess.run(cmd,cwd=cwd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=900)
    text=log.read_text(encoding='utf-8',errors='replace')
    (base/(tag+'-process.json')).write_text(json.dumps({'command':cmd,'cwd':str(cwd),'environment':{k:env[k] for k in ('SNAP_OPT_OUTPUT','SNAP_OPT_PHASE','SNAP_OPT_SEED')},'elapsedSeconds':time.time()-start,'exitCode':r.returncode},indent=2))
    print(tag,r.returncode,flush=True)
    if r.returncode or 'SNAP_OPT_COMPLETE' not in text or 'device removed' in text.lower() or 'device hung' in text.lower():raise SystemExit('Stopped: failed/incomplete/device removal. No retry.')
