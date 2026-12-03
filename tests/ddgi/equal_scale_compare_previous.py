"""CPU comparison of equal-scale selected configurations to prior native defaults."""
from pathlib import Path
import json
R=Path(__file__).resolve().parents[2];D=R/'build/equal-scale-gi-20261202';P=R/'build/four-gi-scenes-20261202';out={}
for scene in ('sponza','emerald'):
 old=json.loads((P/scene/'scene-metrics.json').read_text(encoding='utf-8'));new=json.loads((D/'static'/scene/'scene-metrics.json').read_text(encoding='utf-8'));out[scene]={}
 for m in new['methods']:
  a=old['methods'][m]['captures']['16384'];b=new['methods'][m]['captures']['16384']
  def graph(d):return next(v['median_ms'] for k,v in d['timing'][m].items() if k.endswith('/RenderGraphExe::execute()/gpu_time'))
  out[scene][m]={'mse_change':b['mse_linear_hdr']/a['mse_linear_hdr']-1,'flip_change':b['hdr_flip_mean']/a['hdr_flip_mean']-1,'graph_change':graph(new)/graph(old)-1,'note':'Both spatial rule and selected update budget differ from prior defaults; not a single-variable attribution'}
(D/'comparison-to-previous.json').write_text(json.dumps(out,indent=2),encoding='utf-8');print(json.dumps(out,indent=2))
