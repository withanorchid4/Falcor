"""Reuse established PT scoring/heatmaps for exactly the three native caches."""
from pathlib import Path
import runpy,argparse
R=Path(__file__).resolve().parents[2]
h=runpy.run_path(str(R/'tests/ddgi/score_four_gi_scenes.py'),run_name='three_score')
def method_runs(meta):
 runs=meta['runs']
 if not isinstance(runs,dict) or set(runs)!={'worldcache','sharc','kajiya'}:raise ValueError('Expected WC/SHaRC/Kajiya exactly')
 for method,run in runs.items():
  props=run['final']['properties']
  expected={'commonScaleEnabled':False,'preserveLightHistory':True,'kajiyaUpdateStride':6} if method=='kajiya' else {'commonScaleEnabled':False,'preserveLightHistory':True,'sharcUpdateDownsample':5} if method=='sharc' else {'commonScaleEnabled':False,'preserveLightHistory':True,'worldCacheDownsample':8}
  if any(props.get(k)!=v for k,v in expected.items()):raise ValueError('Wrong selected properties: '+method)
  resources=run['final']['cache_resources']
  if not resources:raise ValueError('Missing memory accounting')
 return list(runs.items())
h['score'].__globals__['method_runs']=method_runs
if __name__=='__main__':h['main']()
