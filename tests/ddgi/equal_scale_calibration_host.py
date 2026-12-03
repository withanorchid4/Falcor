"""Serial GPU response calibration for selected scenes, then CPU scoring.
Configuration JSON: output, scenes{id,path,sun}, methods, budgets{scene:{method:value}}.
No PT rendering. Run only after coordinating the shared GPU window.
"""
from pathlib import Path
import os,sys,json,subprocess,argparse,time
R=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('config',type=Path);a=p.parse_args()
c=json.loads(a.config.read_text(encoding='utf-8'));root=Path(c['output']);root.mkdir(parents=True,exist_ok=True)
for s in c['scenes']:
 d=root/s['id'];env=dict(os.environ)
 env.update(EQ_OUTPUT=str(d),EQ_SCENE=s['path'],EQ_SUN=s['sun'],EQ_METHODS=','.join(c.get('methods',['worldcache','sharc','kajiya','amdgi12'])),EQ_BUDGETS=json.dumps(c.get('budgets',{}).get(s['id'],{})))
 command=[str(R/'build/windows-vs2022/bin/Release/Mogwai.exe'),'--headless','--width=1920','--height=1080','--script='+str(R/'tests/ddgi/equal_scale_response.py'),'--logfile='+str(root/(s['id']+'.log'))]
 (root/(s['id']+'-launch.json')).write_text(json.dumps({'command':command,'budgets':c.get('budgets',{}).get(s['id'],{})},indent=2),encoding='utf-8')
 with (root/(s['id']+'-console.log')).open('w',encoding='utf-8') as log:process=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=3600)
 if process.returncode:raise RuntimeError((s['id'],process.returncode))
 subprocess.run([sys.executable,'-I',str(R/'tests/ddgi/equal_scale_response_score.py'),str(d),'--output',str(d/'response-metrics.json')],check=True,timeout=900)
 print(s['id'],'response complete',flush=True)
