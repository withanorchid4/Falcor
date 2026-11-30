"""Freeze inputs and run the real 1080p app benchmark serially on one GPU."""
from pathlib import Path
import argparse,subprocess,os,json,hashlib,shutil,time
R=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();O=a.output.resolve();O.mkdir(parents=True,exist_ok=False)
exe=R/'build/windows-vs2022/bin/Release/Mogwai.exe'
files=[exe,exe.parent/'plugins/RTXGIDDGI.dll',exe.parent/'plugins/DDGIReconstruct.dll',exe.parent/'plugins/PathTracer.dll',R/'scripts/DDGIAccumulated.py',R/'scripts/PTReference.py',R/'scripts/scenes/SponzaLambert.pyscene',R/'scripts/scenes/Sponza.pyscene',Path(__file__),R/'tests/ddgi/ue_worldcache_ddgi_1080p.py']
files+=list((R/'Source/RenderPasses/RTXGIDDGI').glob('*'))+list((exe.parent/'shaders/RenderPasses/RTXGIDDGI').glob('*'))+list((R/'data/worldcache').glob('*'))
manifest={'started':time.time(),'ue_sha':'f914da43d1d0536efac934ed3e68f808d48475ff','git_head':subprocess.check_output(['git','-C',str(R),'rev-parse','HEAD'],text=True).strip(),'git_status':subprocess.check_output(['git','-C',str(R),'status','--short'],text=True),'gpu':subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],text=True).strip(),'files':{}}
for f in files:
    if not f.is_file():continue
    rel=f.relative_to(R);data=f.read_bytes();manifest['files'][str(rel)]=hashlib.sha256(data).hexdigest();target=O/'snapshot'/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
(O/'working-tree.patch').write_bytes(subprocess.check_output(['git','-C',str(R),'diff','--binary']))
env=os.environ.copy();env.update(UE_WC_BENCH_OUTPUT=str(O/'captures'),FALCOR_MEDIA_FOLDERS=str(R/'media'))
cmd=[str(exe),'--headless','--device-type','d3d12','--script',str(R/'tests/ddgi/ue_worldcache_ddgi_1080p.py'),'--width','1920','--height','1080','--logfile',str(O/'mogwai.log')]
manifest['command']=cmd;(O/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
with (O/'console.log').open('w',encoding='utf-8') as f:result=subprocess.run(cmd,cwd=exe.parent,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=21600)
manifest['exit_code']=result.returncode;manifest['elapsed']=time.time()-manifest['started'];manifest['changed_during_run']=[rel for rel,h in manifest['files'].items() if hashlib.sha256((R/rel).read_bytes()).hexdigest()!=h]
(O/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
if result.returncode or manifest['changed_during_run'] or not (O/'captures/complete.json').exists():raise RuntimeError(f'Benchmark failed or inputs changed: {O}')
print('Completed:',O)
