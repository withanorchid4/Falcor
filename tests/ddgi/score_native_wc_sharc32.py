"""Score production backend captures against existing matched PT; no GPU work."""
from pathlib import Path
import sys,json,argparse,statistics
R=Path(__file__).resolve().parents[2];sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np,OpenEXR,flip_evaluator
from PIL import Image
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();D=a.directory
meta=json.loads((D/'complete.json').read_text());assert not (D/'failure.txt').exists()
B=R/'build/cache-experiment-directional50-unifiedfg-20261201/sponza/captures'
def read(d,tag,ch='Accumulate.output'):
 fs=list(d.glob(tag+'.'+ch+'.*.exr'));assert len(fs)==1,(tag,fs)
 c=OpenEXR.File(str(fs[0])).channels();x=c['RGB'].pixels if 'RGB'in c else c['RGBA'].pixels[:,:,:3]
 assert np.isfinite(x).all();return np.ascontiguousarray(x,dtype=np.float32)
def mse(x,y,mask):return float(np.mean((x[mask].astype(np.float64)-y[mask])**2))
ref=read(B,'pt-base-a-65536');normal=read(B,'mask-base','Visibility.normW');pos=read(B,'mask-base','Visibility.posW') if list(B.glob('mask-base.Visibility.posW.*.exr')) else None
mask=np.linalg.norm(normal,axis=-1)>.5;power=float(np.mean(ref[mask].astype(np.float64)**2));lum=ref@np.array([.2126,.7152,.0722]);exposure=1/max(float(np.percentile(lum[mask],99)),1e-10)
_,_,fp=flip_evaluator.evaluate(ref,ref,'HDR',applyMagma=False,parameters={'ppd':67,'tonemapper':'ACES'})
def png(x,name):
 v=np.maximum(x*exposure,0);v=np.clip(v*(2.51*v+.03)/(v*(2.43*v+.59)+.14),0,1);v=np.where(v<=.0031308,12.92*v,1.055*v**(1/2.4)-.055);Image.fromarray(np.uint8(v*255+.5)).save(D/(name+'.png'))
png(ref,'reference');out={'protocol':meta,'reference_spp':65536,'reference_noise_qualified':False,'methods':{}}
for mode in ['worldcache','sharc']:
 x=read(D,mode+'-16384');half=read(D,mode+'-8192');n=read(D,mode+'-16384','Visibility.normW');assert np.array_equal(n,normal),'Reference normal mismatch'
 if pos is not None:assert np.array_equal(read(D,mode+'-16384','Visibility.posW'),pos)
 e=mse(x,ref,mask);f=flip_evaluator.evaluate(ref,x,'HDR',applyMagma=False,parameters=fp.copy())[0][:,:,0];fh=flip_evaluator.evaluate(ref,half,'HDR',applyMagma=False,parameters=fp.copy())[0][:,:,0]
 m={'mse':e,'relative_l2':float(np.sqrt(e/power)),'hdr_flip':float(f[mask].mean()),'luminance_ratio':float((x@np.array([.2126,.7152,.0722]))[mask].mean()/lum[mask].mean()),'accumulation_doubling_mse_change':e/mse(half,ref,mask)-1,'accumulation_doubling_flip_change':float(f[mask].mean()/fh[mask].mean()-1),'reference_normals_bitwise_equal':True,'gpu':{}}
 for batch in json.loads((D/(mode+'-timing.json')).read_text()):
  for k,v in batch['events'].items():
   if k.endswith('/gpu_time'):
    records=v.get('records',[]);assert len(records)>4;m['gpu'].setdefault(k,[]).append(statistics.median(records[4:]))
 m['gpu']={k:{'batch_medians_ms':v,'median_ms':statistics.median(v)} for k,v in m['gpu'].items()};out['methods'][mode]=m;png(x,mode)
print(json.dumps(out,indent=2));(D/'metrics.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
