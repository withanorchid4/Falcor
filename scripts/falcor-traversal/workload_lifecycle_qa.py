"""Sponza 160x90 lifecycle QA, old diffuse ONLY exercises resource lifetime, not GI."""
import os,json,hashlib
from pathlib import Path
from falcor import RenderGraph,createPass
ROOT=Path(__file__).resolve().parents[2];out=Path(os.environ['WORKLOAD_QA_OUTPUT']);out.mkdir(exist_ok=False)
mode=os.environ['WORKLOAD_MODE'];events=[]
def save(): (out/'qa.json').write_text(json.dumps({'mode':mode,'events':events,'diffuseValidity':'invalid/degenerate; lifecycle only'},indent=2))
m.resizeFrameBuffer(160,90);m.clock.pause();m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
g=RenderGraph('Lifecycle');p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':mode,'cellSize':.2,'synchronousTiming':True});g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def note(label):
 s=p.getStats();events.append({'label':label,'stats':s});save();return s
def reject(label):
 try:p.saveWorkload(str(out/'must-not-export.u32'))
 except Exception as e:events.append({'label':label,'rejected':True,'error':str(e)});save();return
 raise AssertionError('save accepted invalid capture: '+label)
def frame(label,w=160,h=90):
 for i in range(20):
  m.renderFrame();s=p.getStats()
  assert p.enabled,s
  if s['status']=='Ready':break
 else:raise AssertionError(s)
 note(label)
 if p.workloadDiagnostic:
  assert s['workloadCaptureValid'] and s['workloadCounterElements']==w*h*24,s
  p.saveWorkload(str(out/(label+'.u32')));assert (out/(label+'.u32')).stat().st_size==w*h*24*4
 else:assert not s['workloadCaptureValid'] and s['workloadCounterElements']==0,s
 if p.workloadDiffuse:assert s['workloadRayElements']==w*h*2,s
 else:assert s['workloadRayElements']==0,s
 return s
def cleared(label):
 s=note(label);assert not s['workloadCaptureValid'] and s['workloadCounterElements']==0 and s['workloadRayElements']==0 and s['workloadTraceCachedPasses']==0 and not s['workloadRayGeneratorCached'],s
 assert s.get('native',{}).get('diagnosticCachedPasses',0)==0,s
 reject(label)
try:
 # Cold pass: diagnostic enabled before the first field construction/frame.
 p.workloadDiagnostic=True;reject('cold-before-frame');frame('cold-diagnostic')
 if mode=='amd-brixelizer-native':
  previous=None;equal=0;lastkey=None;eqkey=0;history=[]
  for i in range(300):
   m.renderFrame();s=p.getStats();assert s['status']=='Ready',s
   k=(s['native']['nativeFreeBricks'],s['native']['nativeBricksAllocated']);eqkey=eqkey+1 if k==lastkey else 1;lastkey=k
   if (i+1)%16==0:
    p.saveResults(str(out/'live-check.bin'));digest=hashlib.sha256((out/'live-check.bin').read_bytes()).hexdigest();equal=equal+1 if digest==previous else 1;previous=digest
    history.append({'frame':i+1,'equalOutputChecks':equal,'equalStatFrames':eqkey,'sha256':digest})
   if i+1>=160 and eqkey>=64 and equal>=5:
    p.saveResults(str(out/'freeze-gate.bin'));final_hash=hashlib.sha256((out/'freeze-gate.bin').read_bytes()).hexdigest()
    if final_hash!=previous:equal=0;previous=None;continue
    gate={'triggerFrame':i+1,'key':k,'equalOutputChecks':equal,'equalStatFrames':eqkey,'lastIntervalSha256':previous,'preFreezeSha256':final_hash}
    events.append({'freezeGate':gate,'history':history});save();break
  else:raise AssertionError('stability gate failed')
  p.nativeFreeze=True;frame('frozen-diagnostic');p.saveResults(str(out/'frozen-primary.bin'))
  gate['frozenPrimarySha256']=hashlib.sha256((out/'frozen-primary.bin').read_bytes()).hexdigest();assert gate['frozenPrimarySha256']==gate['preFreezeSha256'];save()
 for diag,diff in [(False,False),(True,False),(True,True),(False,True),(False,False)]:
  before=(p.workloadDiagnostic,p.workloadDiffuse)
  p.workloadDiagnostic=diag;p.workloadDiffuse=diff
  if before!=(diag,diff):reject('setter-before-frame-'+str((diag,diff)))
  s=frame('combo-'+str(int(diag))+str(int(diff)))
  if not diag:
   assert s.get('native',{}).get('diagnosticCachedPasses',0)==(1 if diff and mode=='amd-brixelizer-native' else 0)
 p.workloadDiagnostic=True;reject('enable-diagnostic-before-frame');frame('before-resize')
 m.resizeFrameBuffer(161,91);frame('resize-161',161,91)
 m.resizeFrameBuffer(160,90);frame('resize-back')
 p.enabled=False;cleared('disabled');p.enabled=True;p.nativeFreeze=False;reject('reenable-before-frame');frame('reenabled')
 p.rebuild();cleared('rebuild-before-frame');frame('rebuilt')
 p.algorithm='aabb-roma-brick-snap16' if mode=='amd-brixelizer-native' else 'amd-brixelizer-native';cleared('algorithm-before-frame');frame('algorithm-switched')
 p.enabled=False;cleared('final-disabled');events.append({'complete':True});save();print('LIFECYCLE_QA_COMPLETE',out,flush=True)
except Exception as e:events.append({'failure':str(e)});save();raise
exit()
