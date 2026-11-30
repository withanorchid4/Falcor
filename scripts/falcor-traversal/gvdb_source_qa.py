"""Run source-faithful GVDB on copied synthetic fixtures (Mogwai)."""
import os
from pathlib import Path
from falcor import createPass, RenderGraph
ROOT = Path(__file__).resolve().parents[2]
m.loadScene(str(ROOT / 'scripts/scenes/BrickRomaSnapQA.pyscene'))
p = createPass('RayTraversalExperiment', {})
g = RenderGraph('GVDBSourceQA'); g.addPass(p, 'Experiment'); g.markOutput('Experiment.result'); m.addGraph(g); m.renderFrame()
p.runGVDBSourceQA(os.environ['GVDB_SOURCE_QA'])
print('GVDB_SOURCE_QA_DONE', flush=True)
exit()
