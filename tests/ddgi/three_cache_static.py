"""Native-scale three-cache quality/performance driver; no new PT."""
from pathlib import Path
import runpy, hashlib, os, json
R=Path(__file__).resolve().parents[2]
h=runpy.run_path(str(R/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='three_cache_helpers')
PROPS={'worldcache':{'worldCacheDownsample':8},'sharc':{'sharcUpdateDownsample':5},'kajiya':{'kajiyaUpdateStride':6}}
original_graph=h['make_graph']; original_state=h['state']; original_snapshot=h['snapshot_inputs']
def make_graph(method,auxiliary=True,accumulating=False):
    g=original_graph(method,auxiliary,accumulating)
    g.getPass('WorldCache').set_properties({'commonScaleEnabled':False,'preserveLightHistory':True,**PROPS[method]})
    return g
def state(renderer,graph):
    result=original_state(renderer,graph)
    result['cache_resources']=dict(graph.getPass('WorldCache').cacheResourceStats)
    return result
def snapshot(output,config):
    config.update(consumer='shared half-resolution final gather and reconstruction',resource_budgets='native spatial scales; WC downsample8, SHaRC downsample5, Kajiya stride6',timing_accumulation_enabled=False)
    manifest=original_snapshot(output,config)
    for name in ('three_cache_static.py','three_cache_experiment_host.py'):
        source=R/'tests/ddgi'/name;target=output/'inputs/tests/ddgi'/name
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
        manifest.append({'source':str(source),'snapshot':str(target.relative_to(output)),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()})
    h['write_json'](output/'input-hashes.json',manifest)
    return manifest
# Reuse frozen driver with one explicit timing-only change: disable screen accumulation.
# Keep historical script untouched. Assert the exact insertion target to avoid silent drift.
source=(R/'tests/ddgi/four_gi_scene_benchmark.py').read_text(encoding='utf-8')
old="            renderer.profiler.enabled = True\n            run['timing_warmup_render_seconds'] = frames(32)"
assert source.count(old)==1
source=source.replace(old,"            acc.enabled = False\n"+old)
ns={'__file__':str(R/'tests/ddgi/four_gi_scene_benchmark.py'),'__name__':'three_driver'}
exec(compile(source,str(R/'tests/ddgi/four_gi_scene_benchmark.py'),'exec'),ns)
ns.update(make_graph=make_graph,state=state,snapshot_inputs=snapshot)
ns['benchmark'](m,renderFrame,exit)
