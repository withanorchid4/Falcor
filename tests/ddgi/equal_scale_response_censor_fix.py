"""Correct confirmation-window censor metadata in completed score JSON only.
Does not change images, response curves, thresholds or qualified T90 values.
"""
from pathlib import Path
import json
R=Path(__file__).resolve().parents[2];D=R/'build/equal-scale-gi-20261202';changed=[]
for p in D.glob('calibration*/*/response-metrics.json'):
 d=json.loads(p.read_text(encoding='utf-8'))
 for run in d['runs']:
  for m in run['methods'].values():
   end=m['windows'][-1]['end_frame'];m['observation_end_frame']=end;m['last_confirmable_onset_frame']=end-8
   if m['raw_censored']:m['censored_after_frame']=max(0,end-8)
 p.write_text(json.dumps(d,indent=2),encoding='utf-8');changed.append(str(p))
print('Updated censor metadata in',len(changed),'score files')
