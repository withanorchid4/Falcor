"""Actual Mogwai native-path smoke/benchmark. Run in an isolated runtime."""
import json
import os
from pathlib import Path
from falcor import RenderGraph, createPass, float3
ROOT=Path(__file__).resolve().parents[2]
out=ROOT/'build/falcor-traversal/native-integration-results'
out.mkdir(parents=True,exist_ok=True)
w,h=map(int,os.environ.get('NATIVE_RESOLUTION','320,180').split(','))
m.resizeFrameBuffer(w,h)
m.clock.pause()
m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
camera=json.loads((ROOT/'build/roma-comparison/sponza/cell-0.2/comparison.json').read_text())['camera']
cam=m.scene.camera
cam.position=float3(*camera['position']);cam.target=float3(*camera['target']);cam.up=float3(*camera['up'])
cam.focalLength=camera['focalLength'];cam.frameHeight=camera['frameHeight']
g=RenderGraph('NativeIntegration')
p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':'amd-brixelizer-native','cellSize':.2,'synchronousTiming':True})
g.addPass(p,'Experiment');g.markOutput('Experiment.color');g.markOutput('Experiment.result');m.addGraph(g)
samples=[]
for i in range(220):
    m.renderFrame();s=p.getStats()
    print('NATIVE_FRAME',i,s,flush=True) if i in (0,1,119,219) else None
    assert p.enabled and s['status']=='Ready',s
    assert not s['hasOccupancy'] and s['buildCount']==0,s
    if i>=120:samples.append(s)
p.saveResults(str(out/f'native-{w}x{h}.bin'))
m.frameCapture.outputDir=str(out);m.frameCapture.baseFilename=f'native-{w}x{h}';m.frameCapture.capture()
(out/f'native-{w}x{h}.json').write_text(json.dumps({'camera':camera,'samples':samples},indent=2))
if os.environ.get('NATIVE_COMPARE')=='1':
    comparisons={}
    for algorithm in ('hwrt','sdf','brixelizer'):
        p.algorithm=algorithm
        for _ in range(30):
            m.renderFrame();s=p.getStats();assert p.enabled,s
            if s['status']=='Ready':break
        assert s['status']=='Ready',s
        records=[]
        for i in range(120):
            m.renderFrame();s=p.getStats();assert s['status']=='Ready',s
            if i>=20:records.append(s)
        p.saveResults(str(out/f'{algorithm}-{w}x{h}.bin'))
        comparisons[algorithm]=records
    (out/f'comparison-{w}x{h}.json').write_text(json.dumps(comparisons,indent=2))
p.enabled=False
m.renderFrame()
print('NATIVE_INTEGRATION_PASS',flush=True)
exit()
