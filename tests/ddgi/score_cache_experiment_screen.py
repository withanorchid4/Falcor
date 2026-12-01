"""Pilot metrics: common surface mask, scene-linear MSE, reference-noise check."""
from pathlib import Path
import argparse,json,sys,statistics
R=Path(__file__).resolve().parents[2];sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np,OpenEXR,flip_evaluator
from PIL import Image
ap=argparse.ArgumentParser();ap.add_argument('directory',type=Path);a=ap.parse_args();D=a.directory
meta=json.loads((D/'complete.json').read_text());assert not (D/'failure.txt').exists()
def read(tag,ch='Accumulate.output'):
 files=list(D.glob(tag+'.'+ch+'.*.exr'));assert len(files)==1,(tag,files)
 c=OpenEXR.File(str(files[0])).channels();x=c['RGB'].pixels
 assert np.isfinite(x).all(),tag
 return x.astype(np.float64)
spp=meta['pt_frames_per_sequence']*8;n=meta['accumulation'];pa,pb=read('pt-a-'+str(spp)),read('pt-b-'+str(spp));ref=(pa+pb)/2
old=(read('pt-a-'+str(spp//2))+read('pt-b-'+str(spp//2)))/2
mask=np.linalg.norm(read('mask','Visibility.normW'),axis=-1)>.5
noise=float(np.mean((pa[mask]-pb[mask])**2)/4);energy=float(np.mean(ref[mask]**2));lum=ref@np.array([.2126,.7152,.0722]);exposure=1/max(float(np.percentile(lum[mask],99)),1e-10)
def png(x,name):
 x=np.maximum(x*exposure,0);x=np.clip(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0,1);x=np.where(x<=.0031308,x*12.92,1.055*x**(1/2.4)-.055);Image.fromarray(np.uint8(x*255+.5)).save(D/(name+'.png'))
_,_,flipParams=flip_evaluator.evaluate(np.ascontiguousarray(ref,dtype=np.float32),np.ascontiguousarray(ref,dtype=np.float32),'HDR',applyMagma=False,parameters={'ppd':67,'tonemapper':'ACES'})
png(ref,'reference');out={'pilot':True,'reference_spp':spp*2,'reference_noise_mse':noise,'methods':{}}
for mode in ['worldcache','sharc']:
 x=read(mode+'-'+str(n));err=float(np.mean((x[mask]-ref[mask])**2));half=read(mode+'-'+str(n//2));olderr=float(np.mean((x[mask]-old[mask])**2))
 metrics={'mse':err,'global_relative_l2':float(np.sqrt(err/energy)),'mean_luminance_ratio':float((x@np.array([.2126,.7152,.0722]))[mask].mean()/lum[mask].mean()),'reference_noise_over_error':noise/err,'reference_doubling_mse_change':err/olderr-1,'accumulation_tail_mse':float(np.mean((x[mask]-half[mask])**2))}
 gpu={}
 for capture in json.loads((D/(mode+'-timing.json')).read_text()):
  for key,value in capture['events'].items():
   if key.endswith('/gpu_time'):
    v=value.get('records',[]);gpu.setdefault(key,[]).append(statistics.median(v[4:]) if len(v)>4 else value['stats']['mean'])
 flip=flip_evaluator.evaluate(np.ascontiguousarray(ref,dtype=np.float32),np.ascontiguousarray(x,dtype=np.float32),'HDR',applyMagma=False,parameters=flipParams.copy())[0][:,:,0]
 metrics['mean_hdr_flip']=float(flip[mask].mean());np.save(D/(mode+'-hdr-flip.npy'),flip)
 import re
 source=(R/'Source/RenderPasses/FLIPPass/flip.hlsli').read_text();body=source.split('static const float3 MagmaMap[] = {',1)[1].split('};',1)[0]
 palette=np.array([[float(v) for v in s.split(',')] for s in re.findall(r'float3\(([^)]+)\)',body)])
 heat=np.uint8(np.clip(palette[np.uint8(np.clip(flip,0,1)*255)],0,1)*255+.5);heat[~mask]=(32,48,61);Image.fromarray(heat).save(D/(mode+'-hdr-flip.png'))
 metrics['gpu_ms']={k:statistics.median(v) for k,v in gpu.items()};out['methods'][mode]=metrics;png(x,mode)
out['note']='Developmental timings include diagnostics and broad bindings. Not equal-memory; miss-consumption strategies differ; finite-spp pilot reference may limit quality claims.'
(D/'metrics.json').write_text(json.dumps(out,indent=2));print(json.dumps(out,indent=2))
