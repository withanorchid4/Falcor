"""SPDX-License-Identifier: MIT. Frozen r3 correctness-gated primary-only BDF/SDF comparison."""
import array,hashlib,json,math,os,random
from pathlib import Path
from falcor import RenderGraph,createPass,float3
cfg=json.loads(Path(os.environ['GLOBAL_BDF_COMPARE_CONFIG']).read_text());out=Path(cfg['output']);out.mkdir(parents=True,exist_ok=False)
revision='global-bdf-comparison-r4';assert cfg['revision']==revision
protocol_path=Path(cfg['protocol']);protocol_sha=hashlib.sha256(protocol_path.read_bytes()).hexdigest();assert protocol_sha==cfg['protocolSha256']
protocol=json.loads(protocol_path.read_text());assert protocol['revision']==revision
assert all(hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest for path,digest in protocol['fingerprints'].items()),'frozen inputs mismatch'
algorithms=['bdf-global','sdf-global-reference'];width,height=1920,1080
m.resizeFrameBuffer(width,height);m.clock.pause();m.loadScene(cfg['scene'])
cam=m.scene.camera;cam.position=float3(0,0,8);cam.target=float3(0,0,0);cam.up=float3(0,1,0)
camera={k:[getattr(cam,k).x,getattr(cam,k).y,getattr(cam,k).z] if k in ('position','target','up') else getattr(cam,k) for k in ('position','target','up','focalLength','frameHeight')}
g=RenderGraph('GlobalBDFComparison');p=createPass('RayTraversalExperiment',dict(enabled=True,algorithm='bdf-global',globalResolution=128,globalStrict=False,cellSize=.2,synchronousTiming=False,skipVisualization=True));g.addPass(p,'E');g.markOutput('E.result');m.addGraph(g)
def settle():
 for _ in range(30):
  m.renderFrame();s=p.getStats();assert p.enabled,s
  if s['status']=='Ready':return s
 raise RuntimeError(s)
def capture(label):
 f=out/(label+'.bin');p.saveResults(str(f));raw=f.read_bytes();assert len(raw)==width*height*16;v=array.array('f');v.frombytes(raw);assert all(map(math.isfinite,v));assert all(x in (0.,1.) for x in v[2::4]);return v,hashlib.sha256(raw).hexdigest()
s=settle();build=s['buildCount'];h=s['globalActualCell'];captures={};hashes={}
for alg in algorithms:
 p.algorithm=alg;settle();captures[alg],hashes[alg]=capture(alg+'-quality')
# Field pair already captured. HWRT switch retires fields; quality gate before a fresh frozen field build.
p.algorithm='hwrt';settle();truth,hashes['hwrt']=capture('hwrt-quality')
metrics={};delta=[];extra=0;problems=0
for alg in algorithms:
 v=captures[alg];fn=fp=bad=0;errors=[]
 for i in range(0,len(v),4):
  hit=v[i+2]>0;th=truth[i+2]>0;flags=int(v[i+3]);assert flags==v[i+3] and flags>=0 and flags&~31==0
  fn+=int(not hit and th);fp+=int(hit and not th);bad+=int(bool(flags&23))
  if hit and th:errors.append(abs(v[i]-truth[i]))
 metrics[alg]={'FN':fn,'FP':fp,'badFlags1234or16':bad,'truthHits':sum(x>0 for x in truth[2::4]),'rays':width*height,'maxAbsoluteDepthError':max(errors,default=0)};problems+=bad
b,sdf=captures[algorithms[0]],captures[algorithms[1]]
for i in range(0,len(b),4):
 th=truth[i+2]>0;bh=b[i+2]>0;sh=sdf[i+2]>0;extra+=int((bh!=th) and (sh==th))
 if th and bh and sh:delta.append(max(0,abs(b[i]-truth[i])-abs(sdf[i]-truth[i]))/h)
delta.sort();quality={'revision':revision,'protocolSha256':protocol_sha,'metrics':metrics,'BDFExtraFNFP':extra,'pairedRays':len(delta),'p99Delta':delta[math.ceil(.99*len(delta))-1] if delta else None,'maxDelta':max(delta,default=None),'thresholds':{'extraFNFP':0,'p99Delta':.1,'maxDelta':.25,'badFlags':0},'camera':camera,'hashes':hashes,'h':h}
quality['pass']=bool(not problems and extra==0 and delta and quality['p99Delta']<=.1 and quality['maxDelta']<=.25)
(out/'quality.json').write_text(json.dumps(quality,indent=2))
def run_timing():
 p.algorithm='bdf-global';stats=settle();build=stats['buildCount'];p.synchronousTiming=True
 # Warm each mode >=30 and discard 3 after every mode switch. Blocks have 10 samples/mode,10 pairs =>100.
 samples={a:[] for a in algorithms};rng=random.Random(120100+cfg['process'])
 for alg in algorithms:
  p.algorithm=alg
  for _ in range(30):m.renderFrame()
 before={}
 for alg in algorithms:
  p.algorithm=alg;m.renderFrame();_,before[alg]=capture(alg+'-before-timing')
  assert before[alg]==hashes[alg],('rebuilt field output differs',alg)
 for block in range(10):
  order=algorithms.copy();rng.shuffle(order)
  for alg in order:
   p.algorithm=alg
   for _ in range(3):m.renderFrame()
   for frame in range(10):
    m.renderFrame();st=p.getStats();assert st['status']=='Ready' and st['buildCount']==build and abs(p.cellSize-.2)<1e-6 and st['globalActualCell']==h,st
    samples[alg].append({'block':block,'frame':frame,'traceMs':st['traceMs'],'buildCount':st['buildCount']})
 after={}
 for alg in algorithms:
  p.algorithm=alg;m.renderFrame();_,after[alg]=capture(alg+'-after-timing');assert after[alg]==before[alg]
 (out/'timings.json').write_text(json.dumps({'revision':revision,'protocolSha256':protocol_sha,'samples':samples,'camera':camera,'grid':stats,'quality':quality,'before':before,'after':after,'seed':120100+cfg['process'],'note':'trace GPU sync dispatch only; joint CPU field build excludes export/readback/upload'},indent=2));print('GLOBAL_BDF_COMPARISON_PASS',flush=True);p.enabled=False;m.renderFrame()

def gated_timing(quality, callback):
 if not quality['pass']:
  return False
 callback()
 return True

timing_valid=gated_timing(quality,run_timing)
(out/'process-status.json').write_text(json.dumps({'revision':revision,'protocolSha256':protocol_sha,'qualityPass':quality['pass'],'timingValid':timing_valid},indent=2))
if not timing_valid:
 print('QUALITY_FAILED_NO_TIMING',quality,flush=True)
 p.enabled=False
exit()
