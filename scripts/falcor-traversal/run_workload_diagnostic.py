"""Serial isolated GPU workload capture; fails closed, no retries or overwritten captures."""
import argparse,os,subprocess,json,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--scene',choices=['sponza','emerald-square'],default='sponza');p.add_argument('--mode',choices=['amd-brixelizer-native','aabb-roma-brick-snap16'],default='amd-brixelizer-native');p.add_argument('--resolution',default='160,90');p.add_argument('--both',action='store_true');p.add_argument('--diffuse',action='store_true');p.add_argument('--tag',required=True);a=p.parse_args()
base=ROOT/'build/traversal-investigation-1201/01-workload';out=base/a.tag
assert not out.exists(),out
log=base/(a.tag+'.log');assert not log.exists(),log
env=dict(os.environ,WORKLOAD_SCENE=a.scene,WORKLOAD_MODE=a.mode,WORKLOAD_RESOLUTION=a.resolution,WORKLOAD_OUTPUT=str(out),WORKLOAD_DIFFUSE='1' if a.diffuse else '0',WORKLOAD_BOTH='1' if a.both else '0')
start=time.time()
with log.open('w',encoding='utf-8') as f:
    r=subprocess.run([str(base/'runtime/Mogwai.exe'),'--headless','--script',str(ROOT/'scripts/falcor-traversal/workload_diagnostic.py')],cwd=base,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=420)
(base/(a.tag+'-process.json')).write_text(json.dumps({'args':vars(a),'elapsed':time.time()-start,'exitCode':r.returncode,'log':str(log)},indent=2))
print('exit',r.returncode,'log',log);raise SystemExit(r.returncode)
