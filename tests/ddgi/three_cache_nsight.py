"""Normal Present workload: selected native cache configuration, accumulation off."""
from pathlib import Path
import runpy,json,hashlib,traceback
R=Path(__file__).resolve().parents[2]
h=runpy.run_path(str(R/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='three_nsight_helpers')
out=None
try:
 out=h['new_output']();config=h['configuration'](single=True);method=config['methods'][0]
 props={'commonScaleEnabled':False,'preserveLightHistory':True,**{'worldcache':{'worldCacheDownsample':8},'sharc':{'sharcUpdateDownsample':5},'kajiya':{'kajiyaUpdateStride':6}}[method]}
 config['selected_properties']=props;config['timing_accumulation_enabled']=False
 manifest=h['snapshot_inputs'](out,config)
 source=Path(__file__).resolve();target=out/'inputs/tests/ddgi'/source.name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
 manifest.append({'source':str(source),'snapshot':str(target.relative_to(out)),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()});h['write_json'](out/'input-hashes.json',manifest)
 graph=h['make_graph'](method,auxiliary=False,accumulating=False);graph.getPass('WorldCache').set_properties(props)
 m.addGraph(graph);m.setActiveGraph(graph);m.loadScene(config['scene']);lighting=h['configure_scene'](m,config);m.profiler.enabled=False
 h['write_json'](out/'complete.json',{'stage':'setup complete','config':config,'lighting':lighting,'initial':h['state'](m,graph),'trace_completed':False})
except BaseException:
 if out is not None:(out/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
 exit(1)
 raise
