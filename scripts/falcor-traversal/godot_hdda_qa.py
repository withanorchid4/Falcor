"""Actual-Mogwai synthetic fixed-point source-semantics QA entrypoint."""
from pathlib import Path
import json
from falcor import createPass, RenderGraph
ROOT=Path(__file__).resolve().parents[2]
p=createPass('RayTraversalExperiment',{})
out=ROOT/'build/falcor-traversal/godot-aligned-1130/qa-v2'
p.runGodotQA(str(out))
m.resizeFrameBuffer(65,65)
m.loadScene(str(ROOT/'scripts/scenes/Sponza.pyscene'))
g=RenderGraph('StatsRegression16')
p=createPass('RayTraversalExperiment',dict(enabled=True,algorithm='aabb-roma-brick-snap16',cellSize=1.6,synchronousTiming=True))
g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
for _ in range(32):
    m.renderFrame();stats=p.getStats()
    assert p.enabled,stats
    if stats['status']=='Ready':break
else:raise AssertionError(stats)
assert stats['structureMs']==stats['brixelizerBuildMs'] and stats['structureMs']>0,stats
assert abs(stats['prepareGpuMs']-stats['voxelizationMs']-stats['structureMs'])<1e-8,stats
(out/'stats16.json').write_text(json.dumps(stats,indent=2),encoding='utf-8')
print('GODOT_HDDA_GPU_QA_OUTPUT_PASS',flush=True)
exit()
