"""Reference-only continuation after explicitly truncating the base PT budget."""
from falcor import *
from pathlib import Path
import os,json,runpy,traceback
R=Path(__file__).resolve().parents[2]
O=Path(os.environ['CACHE_FULL_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
try:
 for condition in ['light','camera']:
  g=runpy.run_path(str(R/'scripts/PTReference.py'))['PTReference']
  g.updatePass('Accumulate',{'enabled':True,'autoReset':False,'precisionMode':'SingleCompensated'})
  g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g)
  m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));m.clock.pause();m.scene.camera.animated=False
  m.scene.getLight('Atrium Point').active=False;m.scene.getLight('Atrium Sun').active=True
  m.scene.getLight('Atrium Sun').intensity=float3(12.5 if condition=='light' else 50.)
  if condition=='camera':
   p=m.scene.camera.position;m.scene.camera.position=float3(float(p.x)+.75,float(p.y),float(p.z))
  m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
  renderFrame();g.markOutput('Visibility.normW');renderFrame()
  m.frameCapture.baseFilename='mask-'+condition;m.frameCapture.capture()
  g.unmarkOutput('Visibility.normW');renderFrame()
  pt=g.getPass('PT');pt.useFixedSeed=True;acc=g.getPass('Accumulate')
  for label,offset in [('a',1),('b',100001)]:
   acc.reset()
   for i in range(1024):
    pt.fixedSeed=offset+i;renderFrame()
    if i+1 in [512,1024]:
     m.frameCapture.baseFilename=f'pt-{condition}-{label}-{(i+1)*8}';m.frameCapture.capture()
    if (i+1)%256==0:(O/'progress.json').write_text(json.dumps({'stage':f'PT {condition} {label} {i+1}'}))
  m.removeGraph(g)
 (O/'complete.json').write_text(json.dumps({'conditions':['light','camera'],'frames_per_sequence':1024,'spp_per_frame':8,'reason':'base PT intentionally stopped after 65536 spp; reference-only continuation'}))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
