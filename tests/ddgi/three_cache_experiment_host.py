"""Serial main experiment host. Run query diagnostics separately afterwards."""
from pathlib import Path
import argparse,os,json,subprocess,sys
R=Path(__file__).resolve().parents[2]
SCENES=[{'id':'sponza','path':str(R/'scripts/scenes/SponzaLambert.pyscene'),'sun':'Atrium Sun'}, {'id':'emerald','path':str(R/'scripts/scenes/EmeraldSquareLambert.pyscene'),'sun':'Day'}]
def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--smoke',action='store_true');a=p.parse_args()
 root=a.output.resolve();root.mkdir(parents=True,exist_ok=False)
 for s in (SCENES[:1] if a.smoke else SCENES):
  env=dict(os.environ);env.update(GI_BENCH_OUTPUT=str(root/s['id']),GI_BENCH_SCENE=s['path'],GI_BENCH_SUN=s['sun'],GI_BENCH_METHODS='worldcache,sharc,kajiya',GI_BENCH_WARMUP='8' if a.smoke else '8192',GI_BENCH_ACCUM='4' if a.smoke else '16384')
  cmd=[str(R/'build/windows-vs2022/bin/Release/Mogwai.exe'),'--headless','--width=1920','--height=1080','--script='+str(R/'tests/ddgi/three_cache_static.py'),'--logfile='+str(root/(s['id']+'.log'))]
  with (root/(s['id']+'-console.log')).open('w',encoding='utf-8') as log:result=subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=5400)
  if result.returncode:raise RuntimeError((s['id'],result.returncode))
  if not (root/s['id']/'complete.json').is_file():raise RuntimeError('Missing complete.json')
  print(s['id'],'main experiment complete',flush=True)
if __name__=='__main__':main()
