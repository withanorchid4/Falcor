"""Host launcher for the WC-only dense evaluation prototype (no PT)."""
from pathlib import Path
import argparse,os,subprocess,sys,json
R=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--smoke',action='store_true');a=p.parse_args()
env=dict(os.environ);env['WC_DENSE_OUTPUT']=str(a.output.resolve())
if a.smoke:env.update(WC_DENSE_WARMUP='8',WC_DENSE_SETTLE='8',WC_DENSE_FRAMES='4')
command=[str(R/'build/windows-vs2022/bin/Release/Mogwai.exe'),'--headless','--width=1920','--height=1080','--script='+str(R/'tests/ddgi/wc_dense_convergence.py'),'--logfile='+str(a.output.with_suffix('.log'))]
a.output.parent.mkdir(parents=True,exist_ok=True)
with a.output.with_suffix('.console.log').open('w',encoding='utf-8') as log:
 result=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=7200)
if result.returncode:raise RuntimeError(('Mogwai failed',result.returncode))
subprocess.run([sys.executable,'-I',str(R/'tests/ddgi/score_wc_dense_convergence.py'),str(a.output)],check=True,timeout=1200)
