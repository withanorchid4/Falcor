"""Compare independent timed PT snapshots against saved 65536 spp reference."""
from pathlib import Path
import sys,json,argparse
R=Path(__file__).resolve().parents[2];sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np,OpenEXR,flip_evaluator
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();D=a.directory
B=R/'build/cache-experiment-directional50-unifiedfg-20261201/sponza/captures'
def read(d,tag,ch='Accumulate.output'):
 fs=list(d.glob(tag+'.'+ch+'.*.exr'));assert len(fs)==1,(tag,fs)
 c=OpenEXR.File(str(fs[0])).channels();x=c['RGB'].pixels if 'RGB'in c else c['RGBA'].pixels[:,:,:3]
 assert np.isfinite(x).all();return np.ascontiguousarray(x,dtype=np.float32)
ref=read(B,'pt-base-a-65536');mask=np.linalg.norm(read(B,'mask-base','Visibility.normW'),axis=-1)>.5
power=float(np.mean(ref[mask].astype(np.float64)**2))
def mse(x,y):return float(np.mean((x[mask].astype(np.float64)-y[mask])**2))
_,_,fp=flip_evaluator.evaluate(ref,ref,'HDR',applyMagma=False,parameters={'ppd':67,'tonemapper':'ACES'})
def flip(x,y):return float(flip_evaluator.evaluate(x,y,'HDR',applyMagma=False,parameters=fp.copy())[0][:,:,0][mask].mean())
methods={k:read(B,k+'-16384') for k in ['worldcache','sharc']}
base={k:{'mse':mse(x,ref),'flip':flip(ref,x)} for k,x in methods.items()}
meta=json.loads((D/'complete.json').read_text());rows=[]
for checkpoint in meta['checkpoints']:
 x=read(D,'pt-time-'+str(checkpoint['target_seconds']));e=mse(x,ref)
 row={**checkpoint,'mse_vs_65536':e,'relative_l2_vs_65536':float(np.sqrt(e/power)),'hdr_flip_vs_65536':flip(ref,x),'method_evaluation':{}}
 for k,image in methods.items():
  em=mse(image,x);ef=flip(x,image)
  row['method_evaluation'][k]={'mse':em,'mse_change_vs_high_spp':em/base[k]['mse']-1,'flip':ef,'flip_change_vs_high_spp':ef/base[k]['flip']-1}
 rows.append(row);print(json.dumps(row),flush=True)
result={'reference_spp':65536,'reference_seed_offset':1,'timed_seed_offset':200001,'reference_is_noisy':True,'nested_timed_snapshots':True,'metrics_mask':'shared visible surface mask','high_spp_method_metrics':base,'records':rows}
five=next(v for v in rows if v['target_seconds']==300);ten=next(v for v in rows if v['target_seconds']==600)
result['ten_vs_five']={k:ten[k]/five[k]-1 for k in ['mse_vs_65536','relative_l2_vs_65536','hdr_flip_vs_65536']}
(D/'metrics.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print('10 vs 5:',result['ten_vs_five'])
