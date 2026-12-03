"""CPU validation/inspection of completed RTDGI smoke captures, no PT."""
from pathlib import Path
import argparse,json,sys
R=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(R/'build/final-gather-python'))
import numpy as np
import OpenEXR
from PIL import Image
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();d=a.directory
meta=json.loads((d/'complete.json').read_text(encoding='utf-8'));result={}
for backend,run in meta.items():
 stages=run['stages'];rows=[]
 for stage in stages:
  tag=backend+'-'+stage['stage'];files=list(d.glob(tag+'.WorldCache.color.*.exr'));assert len(files)==1,(tag,files)
  with OpenEXR.File(str(files[0])) as f:
   c=f.channels();rgb=c['RGBA'].pixels[:,:,:3].copy() if 'RGBA' in c else c['RGB'].pixels.copy()
  assert np.isfinite(rgb).all(),tag+' nonfinite output'
  assert np.max(rgb)>0,tag+' black output'
  stats=stage['stats']
  if stage['stage']!='gi-off':assert stats['kajiyaRTDGIStageMask']==131071
  else:
   assert stage['properties']['enableGI'] is False
   assert stats['kajiyaRTDGIStageMask']==0 and not stats['kajiyaRTDGIHistoryValid'] and stats['kajiyaRTDGIFrame']==0
   indirect=list(d.glob(tag+'.WorldCache.indirect.*.exr'));assert len(indirect)==1
   with OpenEXR.File(str(indirect[0])) as f:
    channels=f.channels();pixels=channels['RGBA'].pixels[:,:,:3] if 'RGBA' in channels else channels['RGB'].pixels
    assert np.isfinite(pixels).all() and np.count_nonzero(pixels)==0,tag+' GI-disabled indirect is nonzero'
  if stage['stage']=='gi-on':assert stats['kajiyaRTDGIResetCount']>rows[-1]['resetCount']
  expected=(288,512) if stage['stage'] in ('resize','reset') else (360,640)
  assert rgb.shape[:2]==expected,(tag,rgb.shape)
  rows.append({'stage':stage['stage'],'mean':float(rgb.mean()),'max':float(rgb.max()),'historyFrame':stats['kajiyaRTDGIFrame'],'resetCount':stats['kajiyaRTDGIResetCount']})
  display=np.maximum(rgb,0);display=display/(1+display);display=np.power(display,1/2.2)
  Image.fromarray(np.uint8(np.rint(display*255))).save(d/(tag+'.png'))
 assert rows[-1]['resetCount']>rows[-2]['resetCount'],backend+' reset not observed'
 result[backend]=rows
(d/'inspection.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
