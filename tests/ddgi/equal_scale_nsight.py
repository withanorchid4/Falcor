"""Normal-Present Nsight workload with equal-scale calibrated properties."""
from pathlib import Path
import runpy,os,json,time,traceback
R=Path(__file__).resolve().parents[2]
helpers=runpy.run_path(str(R/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='eq_ns_helpers')
out=None
try:
    out=helpers['new_output']();config=helpers['configuration'](single=True)
    method=config['methods'][0]
    props={'commonScaleEnabled':True,'commonMinCell':.128,'commonFirstRadius':1.792}
    props.update(json.loads(os.environ.get('EQ_STATIC_PROPERTIES','{}')).get(method,{}))
    config['equal_scale_properties']=props
    manifest=helpers['snapshot_inputs'](out,config)
    import hashlib
    source=Path(__file__).resolve();target=out/'inputs/tests/ddgi'/source.name
    target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
    manifest.append({'source':str(source),'snapshot':str(target.relative_to(out)),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()})
    helpers['write_json'](out/'input-hashes.json',manifest)
    graph=helpers['make_graph'](method,auxiliary=False,accumulating=True)
    graph.getPass('WorldCache').set_properties(props)
    m.addGraph(graph);m.setActiveGraph(graph);m.loadScene(config['scene'])
    lighting=helpers['configure_scene'](m,config)
    m.profiler.enabled=False
    helpers['write_json'](out/'complete.json',{'stage':'setup complete','config':config,'lighting':lighting,'initial':helpers['state'](m,graph),'trace_completed':False})
except BaseException:
    if out is not None:(out/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    exit(1)
    raise
