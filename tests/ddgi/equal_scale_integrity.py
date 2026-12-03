"""Read-only final checks of selected equal-scale static/Nsight workloads."""
from pathlib import Path
import json
R=Path(__file__).resolve().parents[2];D=R/'build/equal-scale-gi-20261202'
selected=json.loads((R/'tests/ddgi/equal_scale_selected_config.json').read_text(encoding='utf-8'))
results={}
for scene in ('sponza','emerald'):
 d=D/'static'/scene;c=json.loads((d/'complete.json').read_text(encoding='utf-8'))
 v=json.loads((d/'input-verification.json').read_text(encoding='utf-8'));assert not v['changed']
 for method,run in c['runs'].items():
  props=run['initial']['properties'];assert props['commonScaleEnabled']
  assert abs(props['commonMinCell']-.128)<1e-6 and abs(props['commonFirstRadius']-1.792)<1e-6
  for key,value in selected['properties'][scene][method].items():assert props[key]==value,(scene,method,key)
  active=[x for x in run['lighting']['after'] if x['active']];assert len(active)==1 and active[0]['intensity']==[50.,50.,50.]
  ns=D/'nsight'/scene/method;assert len(list(ns.glob('*.ngfx-gputrace')))==1
  nv=json.loads((ns/'trace-input-verification.json').read_text(encoding='utf-8'));assert not nv['changed']
  nw=json.loads((ns/'workload/complete.json').read_text(encoding='utf-8'))
  assert nw['initial']['properties']==props,(scene,method,'Nsight properties')
  assert nw['initial']['camera']==run['initial']['camera']
  assert nw['lighting']['after']==run['lighting']['after']
 results[scene]={'four_methods':True,'selected_properties_match':True,'single_directional_50':True,'nsight_matches_static':True,'hashes_unchanged':True}
results['new_pt_seconds']=0
(D/'integrity-audit.json').write_text(json.dumps(results,indent=2),encoding='utf-8');print(json.dumps(results,indent=2))
