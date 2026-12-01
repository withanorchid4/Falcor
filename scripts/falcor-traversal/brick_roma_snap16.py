"""Mogwai: independent process per mode, controlled frozen camera, raw outputs."""
# Archived fixed-output entrypoint: fail before importing Falcor or writing data.
raise RuntimeError('Archived 1126 entrypoint disabled: it would overwrite historical results. Use full_compare.py through run_full_compare.py with a new --output directory.')

import json, os
from pathlib import Path
from falcor import RenderGraph, createPass, float3
ROOT=Path(__file__).resolve().parents[2]
scene=os.environ.get('SNAP_SCENE','sponza');cell=float(os.environ.get('SNAP_CELL','.2'))
w,h=map(int,os.environ.get('SNAP_RESOLUTION','320,180').split(','))
algorithm=os.environ.get('SNAP_ALGORITHM','aabb-roma-brick-snap16')
out=ROOT/'build/falcor-traversal/brick-roma-snap16-1126/results'/f'{scene}-{cell:g}-{w}x{h}'
out.mkdir(parents=True,exist_ok=True)
m.resizeFrameBuffer(w,h);m.clock.pause()
m.loadScene(str(ROOT/'scripts/scenes'/('SponzaLambert.pyscene' if scene=='sponza' else 'EmeraldSquareLambert.pyscene')))
camera=json.loads((ROOT/f'build/roma-comparison/{scene}/cell-0.2/comparison.json').read_text())['camera']
cam=m.scene.camera
cam.position=float3(*camera['position']);cam.target=float3(*camera['target']);cam.up=float3(*camera['up']);cam.focalLength=camera['focalLength'];cam.frameHeight=camera['frameHeight']
g=RenderGraph('BrickSnap');p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':algorithm,'cellSize':cell,'synchronousTiming':True,'snapValidation':os.environ.get('SNAP_VALIDATE')=='1'})
g.addPass(p,'Experiment');g.markOutput('Experiment.result');g.markOutput('Experiment.color');m.addGraph(g)
for i in range(100):
    m.renderFrame();s=p.getStats();assert p.enabled,s
    if s['status']=='Ready':break
else:raise RuntimeError(s)
if algorithm=='aabb-roma-brick-snap16':
    assert s['baseBuildCount']==0 and not s['hasOccupancy'] and not s['hasDenseSdf'],s
samples=[]
for i in range((120 if algorithm=='amd-brixelizer-native' else 20)+100):
    m.renderFrame();s=p.getStats();assert p.enabled and s['status']=='Ready',s
    if i>=(120 if algorithm=='amd-brixelizer-native' else 20):samples.append(s)
if os.environ.get('SNAP_VALIDATE')=='1':
    out=out/'validation';out.mkdir(exist_ok=True)
p.saveResults(str(out/f'{algorithm}.bin'))
(out/f'{algorithm}.json').write_text(json.dumps({'camera':camera,'samples':samples,'resolution':[w,h]},indent=2))
print('BRICK_SNAP_PASS',algorithm,s,flush=True)
p.enabled=False;m.renderFrame();exit()
