"""Opt-in equal-spatial-scale variant of the four-GI static benchmark.
EQ_STATIC_PROPERTIES is a JSON mapping method -> explicit calibrated properties.
Uses GI_BENCH_* output/scene/sun/warmup/accumulation variables.
"""
from pathlib import Path
import runpy,json,os
R=Path(__file__).resolve().parents[2]
helpers=runpy.run_path(str(R/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='eq_helpers')
original=helpers['make_graph']
overrides=json.loads(os.environ.get('EQ_STATIC_PROPERTIES','{}'))
def make_graph(method,auxiliary=True,accumulating=False):
    graph=original(method,auxiliary,accumulating)
    props={'commonScaleEnabled':True,'commonMinCell':.128,'commonFirstRadius':1.792}
    props.update(overrides.get(method,{}))
    graph.getPass('WorldCache').set_properties(props)
    return graph
helpers['benchmark'].__globals__['make_graph']=make_graph
# Extend the existing frozen-source snapshot with this wrapper and calibration.
original_snapshot=helpers['snapshot_inputs']
def snapshot(output,config):
    config['equal_scale']={'minimum_cell':.128,'first_radius':1.792,'distance':'Euclidean','calibrated_properties':overrides}
    manifest=original_snapshot(output,config)
    import hashlib
    source=Path(__file__).resolve();target=output/'inputs/tests/ddgi'/source.name
    target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
    manifest.append({'source':str(source),'snapshot':str(target.relative_to(output)),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()})
    helpers['write_json'](output/'input-hashes.json',manifest)
    return manifest
helpers['benchmark'].__globals__['snapshot_inputs']=snapshot
helpers['benchmark'](m,renderFrame,exit)
