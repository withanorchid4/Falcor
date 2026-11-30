from pathlib import Path
from falcor import createPass,RenderGraph
ROOT=Path(__file__).resolve().parents[2]
m.loadScene(str(ROOT/'scripts/scenes/BrickRomaSnapQA.pyscene'))
p=createPass('RayTraversalExperiment',{})
g=RenderGraph('GVDBQA');g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g);m.renderFrame()
p.runGVDBQA(str(ROOT/'build/gvdb-port/qa'))
print('GVDB_SYNTHETIC_GPU_DONE',flush=True)
exit()
