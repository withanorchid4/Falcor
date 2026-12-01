"""Serial GPU runner. Fresh process per representation to avoid resident-memory bias.
Randomized mode order (seed 20261126); not per-frame alternating.
"""
# Archive-only runner: its fixed output would overwrite 1126 evidence and mix
# fresh outputs with retired adapter JSON. Stop before imports/filesystem writes.
raise RuntimeError('Archived 1126 runner disabled: fixed output may overwrite historical data. Use run_full_compare.py with a new --output directory instead.')

import argparse,json,os,random,subprocess,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--scenes',nargs='+',default=['sponza','emerald-square']);p.add_argument('--cells',nargs='+',default=['.2','.4']);p.add_argument('--resolution',default='1920,1080');p.add_argument('--repeat',type=int,default=1);p.add_argument('--modes',nargs='+');a=p.parse_args()
out=ROOT/'build/falcor-traversal/brick-roma-snap16-1126';out.mkdir(parents=True,exist_ok=True)
exe=out/'runtime/Mogwai.exe';rng=random.Random(20261126);manifest=[]
for scene in a.scenes:
    for cell in a.cells:
        for rep in range(a.repeat):
            modes=list(a.modes or ['aabb-roma-brick-snap16','amd-brixelizer-native','sdf','hwrt']);rng.shuffle(modes)
            for mode in modes:
                env=dict(os.environ,SNAP_SCENE=scene,SNAP_CELL=cell,SNAP_RESOLUTION=a.resolution,SNAP_ALGORITHM=mode,SNAP_VALIDATE='0')
                log=out/f'{scene}-{float(cell):g}-{mode}-{rep}.log'
                start=time.time()
                with log.open('w',encoding='utf-8') as f:
                    result=subprocess.run([str(exe),'--headless','--script',str(ROOT/'scripts/falcor-traversal/brick_roma_snap16.py')],env=env,stdout=f,stderr=subprocess.STDOUT,timeout=900,cwd=ROOT)
                manifest.append(dict(scene=scene,cell=cell,mode=mode,repeat=rep,elapsed=time.time()-start,exitCode=result.returncode,log=str(log)))
                (out/('manifest-'+'-'.join(a.scenes)+'.json')).write_text(json.dumps(manifest,indent=2))
                print(manifest[-1],flush=True)
                if result.returncode:raise RuntimeError(f'Failed {log}')
