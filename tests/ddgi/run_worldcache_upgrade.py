"""Launch actual Mogwai; archive exact source/binary/deployed shader baseline."""
from pathlib import Path
import argparse, os, subprocess, hashlib, json, shutil
R=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--no-pt',action='store_true');p.add_argument('--smoke',action='store_true');a=p.parse_args()
o=a.output.resolve();o.mkdir(parents=True,exist_ok=False)
exe=R/'build/windows-vs2022/bin/Release/Mogwai.exe'
files=list((R/'Source/RenderPasses/RTXGIDDGI').glob('*'))+[exe,exe.parent/'plugins/RTXGIDDGI.dll']
files+=list((exe.parent/'shaders/RenderPasses/RTXGIDDGI').glob('*'))
files+=list((R/'scripts/scenes').glob('*.pyscene'))+list((R/'scripts/scenes').glob('*.py'))
files+=[R/'scripts/scenes/CornellRTXGI.json',R/'scripts/DDGIAccumulated.py',R/'scripts/PTReference.py',Path(__file__),R/'tests/ddgi/worldcache_upgrade_benchmark.py']
manifest={'files':{},'git_head':subprocess.check_output(['git','-C',str(R),'rev-parse','HEAD'],text=True).strip(), 'git_status':subprocess.check_output(['git','-C',str(R),'status','--short'],text=True), 'gpu':subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],text=True).strip()}
for f in files:
    if not f.is_file():continue
    rel=f.relative_to(R);manifest['files'][str(rel)]=hashlib.sha256(f.read_bytes()).hexdigest()
    dst=o/'snapshot'/rel;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(f,dst)
(o/'working-tree.patch').write_bytes(subprocess.check_output(['git','-C',str(R),'diff','--binary']))
env=os.environ.copy();env.update(WC_UPGRADE_OUTPUT=str(o/'captures'),WC_UPGRADE_PT='0' if a.no_pt else '1',FALCOR_MEDIA_FOLDERS=str(R/'media'))
if a.smoke:env.update(WC_UPGRADE_WARMUP='16',WC_UPGRADE_FRAMES='16',WC_UPGRADE_PT_FRAMES='4',WC_UPGRADE_SCENES='CornellLambert')
cmd=[str(exe),'--headless','--device-type','d3d12','--script',str(R/'tests/ddgi/worldcache_upgrade_benchmark.py'),'--width','320' if a.smoke else '960','--height','240' if a.smoke else '540','--logfile',str(o/'mogwai.log')]
manifest['command']=cmd
(o/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
with (o/'console.log').open('w',encoding='utf-8') as f:
    result=subprocess.run(cmd,cwd=exe.parent,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=14400)
manifest['exit_code']=result.returncode
manifest['changed_during_run']=[rel for rel,digest in manifest['files'].items() if hashlib.sha256((R/rel).read_bytes()).hexdigest()!=digest]
(o/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
if result.returncode or manifest['changed_during_run'] or not (o/'captures/complete.json').exists():raise RuntimeError(f'Capture failed or inputs changed: {o}')
print('Completed',o)
