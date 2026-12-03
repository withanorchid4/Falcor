"""CPU spatial-block response analysis of existing linear GI captures.
16x16 pooling reduces Monte Carlo noise; pixel-response scores remain separate.
"""
from pathlib import Path
import argparse,json,runpy,sys
R=Path(__file__).resolve().parents[2]
h=runpy.run_path(str(R/'tests/ddgi/equal_scale_response_score.py'))
np=h['np']
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);p.add_argument('--block',type=int,default=16);a=p.parse_args()
d=a.directory;meta=h['load_json'](d/'complete.json');out={'metric':'surface-weighted RGB spatial block mean response','block_pixels':a.block,'source':str(d),'methods':{}}
for method,run in meta['runs'].items():
 captures={v['label']:v for v in run['captures']};n=h['read_rgb'](h['resolve_capture'](d,captures['oldmean'],'Visibility.normW'));mask=np.linalg.norm(n,axis=-1)>.5
 b=a.block;hh=(mask.shape[0]+b-1)//b;ww=(mask.shape[1]+b-1)//b
 padded=np.pad(mask,((0,hh*b-mask.shape[0]),(0,ww*b-mask.shape[1])))
 count=padded.reshape(hh,b,ww,b).sum(axis=(1,3));valid=count>=b*b*.5
 def pooled(label):
  x=h['read_rgb'](h['resolve_capture'](d,captures[label],'Accumulate.output')).astype(np.float64)*mask[:,:,None]
  x=np.pad(x,((0,hh*b-x.shape[0]),(0,ww*b-x.shape[1]),(0,0)))
  return x.reshape(hh,b,ww,b,3).sum(axis=(1,3))/np.maximum(count[:,:,None],1)
 windows=[(v['response_start'],v['response_end'],pooled(label)) for label,v in captures.items() if label.startswith('response-')];windows.sort(key=lambda x:x[0])
 result=h['response_metrics'](pooled('oldmean'),pooled('newmean'),pooled('newmean-second'),[pooled('noise-%02d'%i) for i in range(8)],windows,valid)
 result['valid_blocks']=int(valid.sum());result['observation_end_frame']=windows[-1][1]
 result['last_confirmable_onset_frame']=windows[-1][1]-8
 if result['raw_censored']:result['censored_after_frame']=result['last_confirmable_onset_frame']
 result['timing']=h['parse_timing'](h['load_json'](d/(method+'-timing.json')))
 out['methods'][method]=result
path=d/('block-response-%d.json'%a.block);path.write_text(json.dumps(out,indent=2),encoding='utf-8')
for m,v in out['methods'].items():print(m,v['t90_status'],v['t90_frames'],'floor/amplitude',round(v['matched_4_vs_64_noise_normalized'],4))
