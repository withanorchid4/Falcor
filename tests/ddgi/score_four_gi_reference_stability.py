"""CPU-only nested-checkpoint reference stability; no independent noise claim."""
from pathlib import Path
import sys,json,runpy
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np
import flip_evaluator
helpers=runpy.run_path(str(R/'tests/ddgi/score_four_gi_scenes.py'))
read=helpers['read_rgb']
O=R/'build/four-gi-scenes-20261202'
results={}
configs=[('sponza',R/'build/cache-experiment-directional50-unifiedfg-20261201/sponza/captures','pt-base-a-32768.Accumulate.output.0.exr','pt-base-a-65536.Accumulate.output.0.exr','mask-base.Visibility.normW.0.exr'),('emerald',O/'emerald-reference-r2','reference-half.Accumulate.output.0.exr','reference-final.Accumulate.output.0.exr','reference-mask.Visibility.normW.0.exr')]
for scene,d,half,full,norm in configs:
 a=read(d/half);b=read(d/full);mask=np.linalg.norm(read(d/norm),axis=-1)>.5
 mse=float(np.mean((a[mask].astype(np.float64)-b[mask])**2));power=float(np.mean(b[mask].astype(np.float64)**2))
 _,_,params=flip_evaluator.evaluate(b,b,'HDR',applyMagma=False,parameters={'ppd':67,'tonemapper':'ACES'})
 f=flip_evaluator.evaluate(b,a,'HDR',applyMagma=False,parameters=params)[0][:,:,0]
 changes={}
 methods=json.loads((O/scene/'scene-metrics.json').read_text(encoding='utf-8'))['methods']
 for method in methods:
  x=read(O/scene/(method+'-accum-16384.Accumulate.output.0.exr'))
  ehalf=float(np.mean((x[mask].astype(np.float64)-a[mask])**2));efull=float(np.mean((x[mask].astype(np.float64)-b[mask])**2))
  changes[method]={'mse_against_half':ehalf,'mse_against_final':efull,'mse_relative_change':efull/ehalf-1}
 results[scene]={'nested_checkpoint_difference_mse':mse,'relative_l2':float(np.sqrt(mse/power)),'hdr_flip':float(f[mask].mean()),'independent_noise_qualified':False,'note':'Nested samples share history; difference is a stability observation, not an independent noise variance estimate.','method_score_changes':changes}
(O/'reference-stability.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
print(json.dumps(results,indent=2))
