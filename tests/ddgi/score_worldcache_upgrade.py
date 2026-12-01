"""Linear HDR surface-mask metrics and repeated GPU timings; no tonemap in metrics."""
from pathlib import Path
import argparse,json,sys,statistics
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np
import OpenEXR
from PIL import Image
p=argparse.ArgumentParser();p.add_argument('baseline',type=Path);p.add_argument('updated',type=Path,nargs='?');p.add_argument('--reference',type=Path);a=p.parse_args()
base=a.baseline/'captures';new=a.updated/'captures' if a.updated else None
meta=json.loads((base/'complete.json').read_text());n=meta['frames'];spp=meta['pt_frames_per_sequence']*8
refdir=a.reference if a.reference else base
if a.reference:spp=json.loads((refdir/'complete.json').read_text())['frames_per_sequence']*8
if new:
    updated_meta=json.loads((new/'complete.json').read_text())
    assert all(meta[k]==updated_meta[k] for k in ['warmup','frames']), 'Unequal sample budget'
    assert meta['runs'].keys()==updated_meta['runs'].keys(), 'Unequal scenes'
    for scene in meta['runs']:
        for key,value in meta['runs'][scene]['properties'].items():
            assert key in ['worldCacheFilter'] or updated_meta['runs'][scene]['properties'].get(key)==value, (scene,key)
    if 'conditions' in meta and 'conditions' in updated_meta:assert meta['conditions']==updated_meta['conditions']
result={'metric_domain':'visible surface mask; linear HDR RGB; identical fixed camera and half FG; finite sample reference', 'scenes':{}}
def read(d,tag,channel='Accumulate.output'):
    f=list(d.glob(tag+'.'+channel+'.*.exr'));assert len(f)==1,(d,tag,f)
    channels=OpenEXR.File(str(f[0])).channels()
    im=channels['RGB'].pixels if 'RGB' in channels else channels['RGBA'].pixels[:,:,:3]
    assert np.isfinite(im).all(),tag
    assert im.shape[:2]==(540,960), (tag,im.shape)
    return np.asarray(im,dtype=np.float64)
def timing(d,scene):
    runs=json.loads((d/(scene+'-wc-timing.json')).read_text());out={}
    for run in runs:
        for key,v in run['events'].items():
            if key.endswith('/gpu_time'):
                records=v.get('records',[])
                value=statistics.median(records[4:]) if len(records)>4 else v['stats']['mean']
                out.setdefault(key,[]).append(value)
    return {k:{'batch_medians_ms':v,'median_ms':statistics.median(v)} for k,v in out.items()}
def stats(x,ref,mask):
    delta=x[mask]-ref[mask];energy=np.mean(ref[mask]**2)
    l=np.array([.2126,.7152,.0722]);rl=ref[mask]@l;xl=x[mask]@l
    return {'mse':float(np.mean(delta**2)), 'relative_rmse':float(np.sqrt(np.mean(delta**2)/energy)), 'mean_luminance_ratio':float(xl.mean()/rl.mean()),'mean_abs_luminance_error':float(np.mean(abs(xl-rl)))}
for scene in meta['runs']:
    pa=read(refdir,f'{scene}-pt-a-{spp}');pb=read(refdir,f'{scene}-pt-b-{spp}');ref=(pa+pb)/2
    mask=np.linalg.norm(read(base,scene+'-mask','Visibility.normW'),axis=-1)>.5
    assert mask.any(), 'Empty surface mask'
    if new and list(new.glob(scene+'-geometry.Visibility.normW.*.exr')):
        assert np.allclose(read(new,scene+'-geometry','Visibility.normW'),read(base,scene+'-mask','Visibility.normW'),atol=1e-6), 'Geometry/camera mismatch'
    noise=float(np.mean((pa[mask]-pb[mask])**2)/4)
    oldref=(read(refdir,f'{scene}-pt-a-{spp//2}')+read(refdir,f'{scene}-pt-b-{spp//2}'))/2
    s={'pt_total_spp':2*spp,'reference_noise_mse_estimate':noise,'reference_doubling_mse':float(np.mean((ref[mask]-oldref[mask])**2)), 'baseline':{}, 'updated':{}}
    lum=ref@np.array([.2126,.7152,.0722]);exposure=1/max(float(np.percentile(lum[mask],99)),1e-8)
    def png(x,path):
        v=np.maximum(x*exposure,0);v=np.clip(v*(2.51*v+.03)/(v*(2.43*v+.59)+.14),0,1)
        v=np.where(v<=.0031308,12.92*v,1.055*v**(1/2.4)-.055)
        Image.fromarray(np.uint8(v*255+.5)).save(path)
    png(ref,a.baseline/(scene+'-reference.png'))
    for name,d,outdir in [('baseline',base,a.baseline),('updated',new,a.updated)]:
        if d is None:continue
        for frame in [1,16,64,256,n//2,n]:
            x=read(d,f'{scene}-wc-{frame}');s[name][str(frame)]=stats(x,ref,mask)
        s[name]['gpu']=timing(d,scene)
        s[name]['reference_noise_over_error']=noise/s[name][str(n)]['mse']
        s[name]['reference_doubling_metric_change']=s[name][str(n)]['mse']/stats(read(d,f'{scene}-wc-{n}'),oldref,mask)['mse']-1
        s[name]['reference_qualified']=bool(s[name]['reference_noise_over_error']<.05 and abs(s[name]['reference_doubling_metric_change'])<.05)
        png(read(d,f'{scene}-wc-{n}'),outdir/(scene+'-final.png'))
        for frame in [16,256]:
            s[name]['reset-single-frame-smoke-'+str(frame)]=stats(read(d,f'{scene}-reset-{frame}'),ref,mask)
    if new:
        s['relative_change']={k:s['updated'][str(n)][k]/s['baseline'][str(n)][k]-1 for k in ['mse','relative_rmse','mean_abs_luminance_error']}
    result['scenes'][scene]=s
out=(a.updated if a.updated else a.baseline)/'comparison.json';out.write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result,indent=2))
