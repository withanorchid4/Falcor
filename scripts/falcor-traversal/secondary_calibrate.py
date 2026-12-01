"""Approved v1 correctness-only calibration, Sponza 160x90. No timing/counter selection."""
import os,json,hashlib
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2];base=Path(os.environ['SECONDARY_OUTPUT']);mode=os.environ.get('SECONDARY_MODE','generate');out=base/mode;out.mkdir(parents=True,exist_ok=False)
m.resizeFrameBuffer(160,90);m.clock.pause();m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
c=json.loads((ROOT/'build/roma-comparison/sponza/cell-0.2/comparison.json').read_text())['camera'];cam=m.scene.camera;cam.position=float3(*c['position']);cam.target=float3(*c['target']);cam.up=float3(*c['up']);cam.focalLength=c['focalLength'];cam.frameHeight=c['frameHeight']
g=RenderGraph('SecondaryV1');p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':'amd-brixelizer-native' if mode=='generate' else mode,'cellSize':.2,'synchronousTiming':False});g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def frame():
 for i in range(20):
  m.renderFrame();s=p.getStats();assert p.enabled,s
  if s['status']=='Ready':return s
 raise RuntimeError(s)
if mode=='generate':
 frame()
 for index,offset in enumerate([0,.05,.1,.2,.3]):
  folder=out/str(index);folder.mkdir();p.generateSecondaryFixture(str(folder),12012026,offset)
  (folder/'manifest.json').write_text(json.dumps({'seed':12012026,'offset':offset,'resolution':[160,90],'fixtureSha256':hashlib.sha256((folder/'fixture.bin').read_bytes()).hexdigest(),'raysSha256':hashlib.sha256((folder/'rays.bin').read_bytes()).hexdigest()},indent=2))
else:
 # Stable primary field, same process as all secondary candidates.
 previous=None;equal=0;lastkey=None;eqkey=0
 for i in range(300 if mode=='amd-brixelizer-native' else 1):
  s=frame();p.saveResults(str(out/'primary.bin'));digest=hashlib.sha256((out/'primary.bin').read_bytes()).hexdigest()
  equal=equal+1 if digest==previous else 1;previous=digest
  if mode=='amd-brixelizer-native':
   key=(s['native']['nativeFreeBricks'],s['native']['nativeBricksAllocated']);eqkey=eqkey+1 if key==lastkey else 1;lastkey=key
   if i+1>=160 and eqkey>=64 and equal>=5:break
 else:
  if mode=='amd-brixelizer-native':raise RuntimeError('stability failed')
 if mode=='amd-brixelizer-native':
  gate={'triggerFrame':i+1,'key':key,'equalOutputChecks':equal,'equalStatFrames':eqkey,'lastIntervalSha256':digest,'preFreezeSha256':digest};p.nativeFreeze=True;frame();p.saveResults(str(out/'frozen-primary.bin'));gate['frozenPrimarySha256']=hashlib.sha256((out/'frozen-primary.bin').read_bytes()).hexdigest();assert gate['frozenPrimarySha256']==digest;(out/'freeze.json').write_text(json.dumps(gate,indent=2))
 for index in range(5):
  source=base/'generate'/str(index);manifest=json.loads((source/'manifest.json').read_text());data=(source/'rays.bin').read_bytes();assert hashlib.sha256(data).hexdigest()==manifest['raysSha256']
  # Identical bytes copied to mode-local file, preserving independent upload evidence.
  path=out/(str(index)+'-rays.bin');path.write_bytes(data);p.loadSecondaryRays(str(path));assert (out/(str(index)+'-rays.bin.upload-readback')).read_bytes()==data
  frame();p.saveResults(str(out/(str(index)+'-result.bin')))
  frame();p.saveResults(str(out/(str(index)+'-repeat.bin')));assert (out/(str(index)+'-result.bin')).read_bytes()==(out/(str(index)+'-repeat.bin')).read_bytes()
p.enabled=False;m.renderFrame();(out/'complete.json').write_text(json.dumps({'complete':True,'mode':mode,'correctnessOnly':True}));print('SECONDARY_CALIBRATION_COMPLETE',mode,flush=True);exit()
