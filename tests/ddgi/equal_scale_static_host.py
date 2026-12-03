"""Serial equal-scale static quality/timing runs after response calibration."""
from pathlib import Path
import argparse,os,json,subprocess
R=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('config',type=Path);a=p.parse_args();c=json.loads(a.config.read_text(encoding='utf-8'))
root=Path(c['output']);root.mkdir(parents=True,exist_ok=True)
for s in c['scenes']:
 env=dict(os.environ);env.update(GI_BENCH_OUTPUT=str(root/s['id']),GI_BENCH_SCENE=s['path'],GI_BENCH_SUN=s['sun'],GI_BENCH_WARMUP=str(c.get('warmup',8192)),GI_BENCH_ACCUM=str(c.get('accumulation',16384)),EQ_STATIC_PROPERTIES=json.dumps(c['properties'][s['id']]))
 if c.get('methods'):env['GI_BENCH_METHODS']=','.join(c['methods'])
 cmd=[str(R/'build/windows-vs2022/bin/Release/Mogwai.exe'),'--headless','--width=1920','--height=1080','--script='+str(R/'tests/ddgi/equal_scale_static.py'),'--logfile='+str(root/(s['id']+'.log'))]
 with (root/(s['id']+'-console.log')).open('w',encoding='utf-8') as log:result=subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=3600)
 if result.returncode:raise RuntimeError((s['id'],result.returncode))
 print(s['id'],'static complete',flush=True)
