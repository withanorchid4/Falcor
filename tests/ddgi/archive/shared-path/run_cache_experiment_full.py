"""Archive exact test inputs, GPU telemetry and run the full 1080p protocol."""
from pathlib import Path
import argparse,os,subprocess,json,time,hashlib,threading
R=Path(__file__).resolve().parents[2];ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);ap.add_argument('--scene',default='SponzaLambert',choices=['SponzaLambert','CornellLambert']);a=ap.parse_args();O=a.output.resolve();O.mkdir(parents=True,exist_ok=False)
exe=R/'build/windows-vs2022/bin/Release/Mogwai.exe'
files=list((R/'Source/RenderPasses/RTXGIDDGI').glob('*'))+list((exe.parent/'shaders/RenderPasses/RTXGIDDGI').glob('*'))+list((exe.parent/'shaders/SHARC').glob('*'))
files += list((R/'scripts/scenes').glob('*.pyscene'))+list((R/'scripts/scenes').glob('*.py'))+[R/'scripts/scenes/CornellRTXGI.json',R/'scripts/CacheExperimentScreen.py',R/'scripts/PTReference.py',Path(__file__),R/'tests/ddgi/cache_experiment_full.py',exe,exe.parent/'plugins/RTXGIDDGI.dll',exe.parent/'plugins/PathTracer.dll']
manifest={'started':time.time(),'scene':a.scene,'files':{},'gpu':subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],text=True).strip(),'git_head':subprocess.check_output(['git','-C',str(R),'rev-parse','HEAD'],text=True).strip(),'git_status':subprocess.check_output(['git','-C',str(R),'status','--short'],text=True)}
for f in files:
 if f.is_file():
  rel=f.relative_to(R);data=f.read_bytes();manifest['files'][str(rel)]=hashlib.sha256(data).hexdigest();dst=O/'snapshot'/rel;dst.parent.mkdir(parents=True,exist_ok=True);dst.write_bytes(data)
(O/'working-tree.patch').write_bytes(subprocess.check_output(['git','-C',str(R),'diff','--binary']))
stop=threading.Event()
def telemetry():
 with (O/'gpu-telemetry.csv').open('w',encoding='utf-8') as f:
  f.write('epoch,temperature_gpu,graphics_clock_mhz,memory_clock_mhz,power_w,gpu_utilization_percent,memory_used_mib\n')
  while not stop.is_set():
   try:
    s=subprocess.check_output(['nvidia-smi','--query-gpu=temperature.gpu,clocks.current.graphics,clocks.current.memory,power.draw,utilization.gpu,memory.used','--format=csv,noheader,nounits'],text=True,timeout=10).strip();f.write(str(time.time())+','+s+'\n');f.flush()
   except Exception as e:f.write('# '+str(e)+'\n')
   stop.wait(5)
t=threading.Thread(target=telemetry,daemon=True);t.start()
env=os.environ.copy();env.update(CACHE_FULL_OUTPUT=str(O/'captures'),CACHE_FULL_SCENE=a.scene,FALCOR_MEDIA_FOLDERS=str(R/'media'))
cmd=[str(exe),'--headless','--device-type','d3d12','--script',str(R/'tests/ddgi/cache_experiment_full.py'),'--width','1920','--height','1080','--logfile',str(O/'mogwai.log')];manifest['command']=cmd;(O/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
try:
 with (O/'console.log').open('w',encoding='utf-8') as f:r=subprocess.run(cmd,cwd=exe.parent,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=28800)
 manifest['exit_code']=r.returncode
finally:
 stop.set();t.join(timeout=15);manifest['elapsed']=time.time()-manifest['started'];manifest['changed_during_run']=[p for p,h in manifest['files'].items() if hashlib.sha256((R/p).read_bytes()).hexdigest()!=h];(O/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
if manifest.get('exit_code') or manifest['changed_during_run'] or not (O/'captures/complete.json').exists():raise RuntimeError(f'Full test failed or inputs changed: {O}')
print('Completed',O)
