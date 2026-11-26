"""Nsight driver: cycles official and A-E after native field warmup."""
import json,time
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2]
m.resizeFrameBuffer(1920,1080);m.clock.pause();m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
c=json.loads((ROOT/'build/roma-comparison/sponza/cell-0.2/comparison.json').read_text())['camera'];cam=m.scene.camera
cam.position=float3(*c['position']);cam.target=float3(*c['target']);cam.up=float3(*c['up']);cam.focalLength=c['focalLength'];cam.frameHeight=c['frameHeight']
g=RenderGraph('ProfileAblation');p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':'amd-brixelizer-native','cellSize':.2})
g.addPass(p,'Experiment');g.markOutput('Experiment.color');g.markOutput('Experiment.result');m.addGraph(g)
for _ in range(180):m.renderFrame()
p.nativeFreeze=True;p.nativeDiagnostic=5;m.renderFrame()
start=time.monotonic()
while time.monotonic()-start < 120:
    for v in (-1,0,1,2,3,4):
        p.nativeDiagnostic=v;m.renderFrame();assert p.enabled,p.getStats()
exit()
