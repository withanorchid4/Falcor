"""Score matched 1080p EXRs with linear HDR and official HDR-FLIP metrics.
No per-method exposure or heatmap normalization. Does not execute GPU work.
"""
from pathlib import Path
import argparse,json,sys,statistics
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np,OpenEXR,flip_evaluator
from PIL import Image
ap=argparse.ArgumentParser();ap.add_argument('directory',type=Path);a=ap.parse_args();D=a.directory
meta=json.loads((D/'complete.json').read_text());assert not (D/'failure.txt').exists()
def read(tag,channel='Accumulate.output'):
    files=list(D.glob(tag+'.'+channel+'.*.exr'));assert len(files)==1,(tag,files)
    c=OpenEXR.File(str(files[0])).channels();im=c['RGB'].pixels if 'RGB' in c else c['RGBA'].pixels[:,:,:3]
    assert im.shape==(1080,1920,3) and np.isfinite(im).all(),tag
    return np.ascontiguousarray(im,dtype=np.float32)
def mse(x,y,mask):return float(np.mean((x[mask].astype(np.float64)-y[mask])**2))
mask=np.linalg.norm(read('mask','Visibility.normW'),axis=-1)>.5;assert mask.any()
spp=meta['pt_frames_per_sequence']*8
pa,pb=read('pt-a-'+str(spp)),read('pt-b-'+str(spp));ref=np.ascontiguousarray((pa+pb)*.5)
previous=np.ascontiguousarray((read('pt-a-'+str(spp//2))+read('pt-b-'+str(spp//2)))*.5)
noise=mse(pa,pb,mask)/4;energy=float(np.mean(ref[mask].astype(np.float64)**2))
_,_,parameters=flip_evaluator.evaluate(ref,ref,'HDR',applyMagma=False,parameters={'ppd':67,'tonemapper':'ACES'})
source=(R/'Source/RenderPasses/FLIPPass/flip.hlsli').read_text()
import re
body=source.split('static const float3 MagmaMap[] = {',1)[1].split('};',1)[0]
magma=np.array([[float(v) for v in item.split(',')] for item in re.findall(r'float3\(([^)]+)\)',body)],dtype=np.float32)
lum=ref@np.array([.2126,.7152,.0722]);exposure=1/max(float(np.percentile(lum[mask],99)),1e-10)
def png(x,path):
    x=np.maximum(x*exposure,0);x=np.clip(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0,1)
    x=np.where(x<=.0031308,12.92*x,1.055*x**(1/2.4)-.055)
    Image.fromarray(np.uint8(x*255+.5)).save(path)
png(ref,D/'reference.png');OpenEXR.File({}, {'RGB':ref}).write(str(D/'reference.exr'))
out={'conditions':meta,'metric_domain':'common visible surface mask, scene-linear HDR RGB','metrics':{},'timing':{},'reference':{'spp':2*spp,'noise_mse_estimate':noise,'doubling_mse':mse(ref,previous,mask),'global_relative_noise_rmse':float(np.sqrt(noise/energy)),'hdr_flip_parameters':parameters},'display_exposure_multiplier':exposure}
for mode in ['worldcache','ddgi']:
    x=read(mode+'-'+str(meta['accumulation']));error=mse(x,ref,mask)
    flip=flip_evaluator.evaluate(ref,x,'HDR',applyMagma=False,parameters=parameters.copy())[0][:,:,0]
    curve={str(n):mse(read(mode+'-'+str(n)),ref,mask) for n in meta['runs'][mode]['checkpoints']}
    olderror=mse(x,previous,mask)
    out['metrics'][mode]={'mse':error,'rmse':float(np.sqrt(error)),'global_relative_l2':float(np.sqrt(error/energy)),'mean_hdr_flip':float(flip[mask].mean()),'mean_luminance_ratio':float((x@np.array([.2126,.7152,.0722]))[mask].mean()/lum[mask].mean()),'checkpoint_mse':curve,'reference_noise_over_error':noise/error,'reference_doubling_mse_change':error/olderror-1,'reference_qualified':bool(noise/error<.01 and abs(error/olderror-1)<.01)}
    png(x,D/(mode+'.png'))
    colors=np.uint8(np.clip(magma[np.uint8(np.clip(flip,0,1)*255)],0,1)*255+.5);colors[~mask]=(32,48,61)
    Image.fromarray(colors).save(D/(mode+'-hdr-flip.png'));np.save(D/(mode+'-hdr-flip.npy'),flip)
    timing={}
    for capture in json.loads((D/(mode+'-timing.json')).read_text()):
        for k,v in capture['events'].items():
            if k.endswith('/gpu_time'):
                records=v.get('records',[]);timing.setdefault(k,[]).append(statistics.median(records[4:]) if len(records)>4 else v['stats']['mean'])
    out['timing'][mode]={k:{'batch_medians_ms':v,'median_ms':statistics.median(v)} for k,v in timing.items()}
(D/'metrics.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps({'metrics':out['metrics'],'reference':out['reference']},indent=2))
