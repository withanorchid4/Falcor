"""Fresh-process primary-ray SDF/DDA accuracy and GPU timing benchmark."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
ROOT = Path(__file__).resolve().parents[2]

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--executable',type=Path,default=ROOT/'build/falcor-traversal/sdf-dda-quality-1201/runtime/Mogwai.exe')
    ap.add_argument('--smoke',action='store_true')
    args=ap.parse_args(); out=args.output.resolve()
    if out.exists(): raise FileExistsError('Choose a new output directory: '+str(out))
    out.mkdir(parents=True)
    sources={str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (ROOT/'Source/RenderPasses/RayTraversalExperiment').iterdir() if p.is_file()}
    meta=dict(started=time.strftime('%Y-%m-%d %H:%M:%S'),smoke=args.smoke,sourceSha256=sources,
        executableSha256=hashlib.sha256(args.executable.read_bytes()).hexdigest(),
        pluginSha256=hashlib.sha256((args.executable.parent/'plugins/RayTraversalExperiment.dll').read_bytes()).hexdigest(),cases=[])
    (out/'manifest.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
    for scene in (['sponza'] if args.smoke else ['sponza','emerald-square']):
        for cell in ([.4] if args.smoke else [.2,.4,.8,1.6]):
            for repeat in range(1 if args.smoke else 3):
                case=out/scene/f'cell-{cell:g}'/f'run-{repeat}'; case.mkdir(parents=True)
                config=dict(output=str(case),scene=scene,cell=cell,resolution=[321,179] if args.smoke else [1920,1080],
                    warmup=2 if args.smoke else 20,frames=3 if args.smoke else 100,algorithms=['sdf','dda','dda-absolute','hwrt'])
                cfg=case/'config.json'; cfg.write_text(json.dumps(config,indent=2),encoding='utf-8')
                print('RUN',scene,cell,repeat,flush=True)
                command=[str(args.executable.resolve()),'--headless','--script',str(ROOT/'scripts/falcor-traversal/hdda_compare.py'),'--logfile',str(case/'falcor.log')]
                if args.smoke: command.insert(2,'--enable-debug-layer')
                with (case/'stdout.log').open('w',encoding='utf-8') as log:
                    subprocess.run(command,cwd=case,env=dict(os.environ,HDDA_COMPARE_CONFIG=str(cfg)),stdout=log,stderr=subprocess.STDOUT,check=True,timeout=1800)
                data=json.loads((case/'timings.json').read_text(encoding='utf-8'))
                assert all(len(s)==config['frames'] for s in data['samples'].values())
                meta['cases'].append(dict(scene=scene,cell=cell,repeat=repeat,timings=str(case/'timings.json')))
                changed=[p for p,h in sources.items() if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h]
                if changed: raise RuntimeError('Production sources changed during benchmark: '+str(changed))
                (out/'manifest.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
                print('PASS',scene,cell,repeat,flush=True)
    print('SDF_DDA_QUALITY_PASS',len(meta['cases']),flush=True)
if __name__=='__main__': main()
