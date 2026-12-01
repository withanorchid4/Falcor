"""Full protocol CPU analysis. All spatial metrics use shared PT-derived mask."""
from pathlib import Path
import argparse,json,sys,statistics,re
R=Path(__file__).resolve().parents[2];sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np,OpenEXR,flip_evaluator
from PIL import Image
ap=argparse.ArgumentParser();ap.add_argument('directory',type=Path);ap.add_argument('--camera-retest',type=Path);ap.add_argument('--truncated-base',action='store_true');ap.add_argument('--response-directory',type=Path);a=ap.parse_args();D=a.directory
meta=json.loads((D/('progress.json' if a.truncated_base else 'complete.json')).read_text());assert not (D/'failure.txt').exists()
if a.truncated_base:
 meta['completion_status']='Methods complete; base reference intentionally truncated to one 65536 spp sequence'
 meta['pt_total_spp']=65536
if a.response_directory:
 assert (a.response_directory/'complete.json').exists() and not (a.response_directory/'failure.txt').exists()
def read(tag,ch='Accumulate.output'):
 directory=a.camera_retest if a.camera_retest and '-camera-' in tag and not tag.startswith('pt-') else D
 if a.response_directory and (tag.startswith('pt-light-') or tag.startswith('pt-camera-') or tag in ['mask-light','mask-camera']):directory=a.response_directory
 fs=list(directory.glob(tag+'.'+ch+'.*.exr'));assert len(fs)==1,(tag,fs)
 c=OpenEXR.File(str(fs[0])).channels();x=c['RGB'].pixels if 'RGB'in c else c['RGBA'].pixels[:,:,:3]
 assert x.shape==(1080,1920,3) and np.isfinite(x).all(),tag
 return np.asarray(x,dtype=np.float32)
def mse(x,y,mask):return float(np.mean((x[mask].astype(np.float64)-y[mask])**2))
def reference(condition,frames):
 spp=frames*8
 if condition=='base' and a.truncated_base:
  ref=read('pt-base-a-65536');old=read('pt-base-a-32768');mask=np.linalg.norm(read('mask-base','Visibility.normW'),axis=-1)>.5
  return ref,old,mask,{'total_spp':65536,'noise_mse_estimate':None,'doubling_mse':mse(ref,old,mask),'pixels':int(mask.sum()),'qualification_note':'Nested 32768/65536 spp check only; independent noise qualification not performed'}
 pa=read(f'pt-{condition}-a-{spp}');pb=read(f'pt-{condition}-b-{spp}');ref=np.ascontiguousarray((pa+pb)*.5);old=np.ascontiguousarray((read(f'pt-{condition}-a-{spp//2}')+read(f'pt-{condition}-b-{spp//2}'))*.5)
 mask=np.linalg.norm(read('mask-'+condition,'Visibility.normW'),axis=-1)>.5
 return ref,old,mask,{'total_spp':spp*2,'noise_mse_estimate':mse(pa,pb,mask)/4,'doubling_mse':mse(ref,old,mask),'pixels':int(mask.sum())}
ref,old,mask,refinfo=reference('base',meta['pt_frames_per_sequence']);light,_,lightmask,lightinfo=reference('light',1024);camera,_,cameramask,camerainfo=reference('camera',1024)
energy=float(np.mean(ref[mask].astype(float)**2));lum=ref@np.array([.2126,.7152,.0722]);exposure=1/max(float(np.percentile(lum[mask],99)),1e-10)
_,_,fp=flip_evaluator.evaluate(ref,ref,'HDR',applyMagma=False,parameters={'ppd':67,'tonemapper':'ACES'})
source=(R/'Source/RenderPasses/FLIPPass/flip.hlsli').read_text();body=source.split('static const float3 MagmaMap[] = {',1)[1].split('};',1)[0];magma=np.array([[float(v) for v in s.split(',')] for s in re.findall(r'float3\(([^)]+)\)',body)])
def png(x,name):
 v=np.maximum(x*exposure,0);v=np.clip(v*(2.51*v+.03)/(v*(2.43*v+.59)+.14),0,1);v=np.where(v<=.0031308,12.92*v,1.055*v**(1/2.4)-.055);Image.fromarray(np.uint8(v*255+.5)).save(D/(name+'.png'))
def flip(ref,x):return flip_evaluator.evaluate(ref,x,'HDR',applyMagma=False,parameters=fp.copy())[0][:,:,0]
def spatial(x,target,valid):
 e=mse(x,target,valid);power=float(np.mean(target[valid].astype(float)**2));return {'mse':e,'rmse':float(np.sqrt(e)),'relative_l2':float(np.sqrt(e/max(power,1e-30))),'luminance_ratio':float((x@np.array([.2126,.7152,.0722]))[valid].mean()/max((target@np.array([.2126,.7152,.0722]))[valid].mean(),1e-30))}
result={'protocol':meta,'reference':refinfo,'response_references':{'light':lightinfo,'camera':camerainfo},'flip_parameters':fp,'display_exposure_multiplier':exposure,'methods':{}}
png(ref,'reference');png(light,'reference-light');png(camera,'reference-camera')
for mode in ['worldcache','sharc']:
 print('Analyzing',mode,flush=True);x=read(mode+'-'+str(meta['accumulation']));half=read(mode+'-'+str(meta['accumulation']//2));m=spatial(x,ref,mask);f=flip(ref,x);m['mean_hdr_flip']=float(f[mask].mean());m['reference_noise_over_error']=None if refinfo['noise_mse_estimate'] is None else refinfo['noise_mse_estimate']/m['mse'];m['reference_doubling_mse_change']=m['mse']/mse(x,old,mask)-1;m['reference_doubling_flip_change']=m['mean_hdr_flip']/float(flip(old,x)[mask].mean())-1
 m['accumulation_doubling_mse_change']=m['mse']/mse(half,ref,mask)-1;m['accumulation_doubling_flip_change']=m['mean_hdr_flip']/float(flip(ref,half)[mask].mean())-1;m['tail_mse']=mse(x,half,mask)
 m['reference_qualified']=bool(m['reference_noise_over_error'] is not None and m['reference_noise_over_error']<.01 and abs(m['reference_doubling_mse_change'])<.01 and abs(m['reference_doubling_flip_change'])<.01)
 m['steady_qualified']=bool(abs(m['accumulation_doubling_mse_change'])<.01 and abs(m['accumulation_doubling_flip_change'])<.01)
 png(x,mode);heat=np.uint8(np.clip(magma[np.uint8(np.clip(f,0,1)*255)],0,1)*255+.5);heat[~mask]=(32,48,61);Image.fromarray(heat).save(D/(mode+'-hdr-flip.png'));np.save(D/(mode+'-hdr-flip.npy'),f)
 # Common linear luminance error scale (fixed relative to reference mean, no per-method normalization).
 err=np.abs((x-ref)@np.array([.2126,.7152,.0722]));scale=max(float(lum[mask].mean())*.25,1e-8);shade=np.clip(err/scale,0,1);rgb=np.stack([shade,shade,shade],axis=-1);rgb[~mask]=0;Image.fromarray(np.uint8(rgb*255+.5)).save(D/(mode+'-luminance-error.png'))
 m['luminance_error_map_max']=scale;m['steady_curve']={str(n):mse(read(mode+'-'+str(n)),ref,mask) for n in meta['checkpoints']}
 m['cold']={}
 for n in [i for i in meta['checkpoints'] if i<=512]:
  m['cold'][str(n)]={'accumulated_mse':mse(read(mode+'-cold-'+str(n)),ref,mask),'instant_mse':mse(read(mode+'-cold-'+str(n),'Reconstruct.color'),ref,mask)}
 prev=None;smape=[];instant=[];sum_img=np.zeros_like(ref,dtype=np.float64)
 # epsilon fixed from reference, shared by both methods; SMAPE is RGB-channel mean.
 eps=max(float(lum[mask].mean())*.01,1e-6)
 for n in range(1,101):
  cur=read(mode+'-temporal-'+str(n));instant.append(mse(cur,ref,mask));sum_img+=cur
  if prev is not None:smape.append(float(np.mean(2*np.abs(cur[mask]-prev[mask])/(np.abs(cur[mask])+np.abs(prev[mask])+eps))))
  prev=cur
 mean=sum_img/100;m['temporal']={'frames':100,'smape_epsilon':eps,'mean_adjacent_smape':float(np.mean(smape)),'p95_adjacent_smape':float(np.percentile(smape,95)),'mean_single_frame_mse':float(np.mean(instant)),'temporal_mean_bias_mse':mse(mean,ref,mask),'smape_records':smape}
 m['light_response']={str(n):spatial(read(mode+'-light-'+str(n)),light,lightmask) for n in meta['response_checkpoints']}
 for response in m['light_response'].values():response['reference_noise_over_error']=lightinfo['noise_mse_estimate']/max(response['mse'],1e-30)
 m['camera_endpoint']=spatial(read(mode+'-camera-128'),camera,cameramask);m['camera_endpoint']['reference_noise_over_error']=camerainfo['noise_mse_estimate']/max(m['camera_endpoint']['mse'],1e-30);png(read(mode+'-light-256'),mode+'-light-256');png(read(mode+'-camera-128'),mode+'-camera-128')
 gpu={}
 for capture in json.loads((D/(mode+'-timing.json')).read_text()):
  for key,value in capture['events'].items():
   if key.endswith('/gpu_time'):
    records=value.get('records',[]);gpu.setdefault(key,[]).append(statistics.median(records[4:]) if len(records)>4 else value['stats']['mean'])
 m['gpu']={key:{'batch_medians_ms':v,'median_ms':statistics.median(v)} for key,v in gpu.items()};result['methods'][mode]=m
result['notes']=['Spatial quality is screen RGB vs independent PT, not surface PT','Light response compares instantaneous frames so includes FG noise','Moving-camera intermediate frames are qualitative only; endpoint has matched PT','All methods share fixed masks/exposure/FLIP parameters','Telemetry and input hash verification are in parent run directory']
(D/'metrics-full.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps({k:{a:v[a] for a in ['mse','relative_l2','mean_hdr_flip','reference_qualified','steady_qualified','temporal']} for k,v in result['methods'].items()},indent=2))
