"""Mogwai actual-GPU native ablation, deterministic frozen field and randomized dispatches."""
import json,os,random,hashlib,struct,subprocess,time
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2]
scene=os.environ.get('ABLATION_SCENE','sponza')
assert scene in ('sponza','emerald-square'),scene
base=Path(os.environ.get('ABLATION_OUTPUT',str(ROOT/'build/falcor-traversal/ablation-native-1127')))
out=base/('run-'+os.environ.get('ABLATION_RUN','0'))
variants=(-1,0,1,2,4) if scene=='emerald-square' else (-1,0,1,2,3,4)
out.mkdir(parents=True,exist_ok=True)
m.resizeFrameBuffer(1920,1080);m.clock.pause()
m.loadScene(str(ROOT/'scripts/scenes'/('EmeraldSquareLambert.pyscene' if scene=='emerald-square' else 'SponzaLambert.pyscene')))
camera=json.loads((ROOT/f'build/roma-comparison/{scene}/cell-0.2/comparison.json').read_text())['camera']
cam=m.scene.camera
cam.position=float3(*camera['position']);cam.target=float3(*camera['target']);cam.up=float3(*camera['up'])
cam.focalLength=camera['focalLength'];cam.frameHeight=camera['frameHeight']
g=RenderGraph('NativeAblation');p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':'amd-brixelizer-native','cellSize':.2,'synchronousTiming':True})
g.addPass(p,'Experiment');g.markOutput('Experiment.color');g.markOutput('Experiment.result');m.addGraph(g)
def frame(v):
    p.nativeDiagnostic=v;m.renderFrame();s=p.getStats();assert p.enabled and s['status']=='Ready',s
    return s

def dump(name):
    path=out/(name+'.bin');p.saveResults(str(path));return path.read_bytes()
initial_smi=subprocess.check_output(['nvidia-smi'],text=True)
(out/'initial-nvidia-smi.txt').write_text(initial_smi)
stability=[];warmup_smi=[]
if scene=='emerald-square':
    previous=None;consecutive=0;previous_a=None;equal_a=0
    for i in range(4096):
        if i%256==0:
            warmup_smi.append({'frame':i,'time':time.time(),'text':subprocess.check_output(['nvidia-smi'],text=True)})
            (out/'warmup-nvidia-smi.json').write_text(json.dumps(warmup_smi,indent=2))
        s=frame(0)
        key=(s['native']['nativeFreeBricks'],s['native']['nativeBricksAllocated'])
        consecutive=consecutive+1 if key==previous else 1;previous=key
        if (i+1)%16==0:
            current=dump('prefreeze-A');digest=hashlib.sha256(current).hexdigest()
            equal_a=equal_a+1 if digest==previous_a else 1;previous_a=digest
            stability.append({'frame':i+1,'stats':s,'sha256':digest,'consecutiveStats':consecutive,'consecutiveA':equal_a})
            (out/'stability.json').write_text(json.dumps(stability,indent=2))
            print('FIELD_STABILITY',i+1,key,consecutive,equal_a,flush=True)
        if i+1>=400 and consecutive>=64 and equal_a>=5:
            break
    else:
        (out/'failure.json').write_text(json.dumps({'scene':scene,'camera':camera,'reason':'Native field failed live-update stability gate within 4096 frames','frozen':False,'timingSamples':0,'lastStats':s},indent=2))
        raise RuntimeError('Native field failed live-update stability gate within 4096 frames')
else:
    for i in range(160):frame(-1)
p.nativeFreeze=True
frame(-1);official=dump('official')
frame(0);a=dump('A')
assert a==official,'A differs from official'
for i in range(5):
    frame(0);assert dump('stable-'+str(i))==a,'frozen A changed'
frame(5);assert dump('oracle-A')==a,'record A differs'
frame(1);b=dump('B')
violations=0
for aa,bb in zip(struct.iter_unpack('4f',a),struct.iter_unpack('4f',b)):
    if aa[0]!=bb[0] or aa[2]!=bb[2] or bb[3]!=0:violations+=1
assert violations==0,('oracle termination differs',violations)
equivalence={}
for v,name in (((2,'C'),) if scene=='emerald-square' else ((2,'C'),(3,'D'))):
    frame(v);data=dump(name);equivalence[name]=data==a
    if name=='C':assert data==a,name+' differs'
print('VARIANT_EQUIVALENCE',equivalence,flush=True)
frame(4);dump('E')
print('ABLATION_A_B_C_EQUIVALENCE_PASS_D_STATUS',equivalence.get('D','not run: invalid on Sponza'),flush=True)
# Warm all compiled variants before timing.
for i in range(25):
    for v in variants:frame(v)
samples=[];smi=[];rng=random.Random(1127+int(os.environ.get('ABLATION_RUN','0')))
for i in range(110):
    order=list(variants);rng.shuffle(order)
    if i%10==0:
        smi.append({'round':i,'time':time.time(),'text':subprocess.check_output(['nvidia-smi'],text=True)})
    for v in order:
        s=frame(v);samples.append({'round':i,'variant':v,'stats':s})
    # Readback outside measured dispatch validates unchanged field every measurement round.
    frame(0);assert dump('current-A')==a,'A changed during measurement'
(out/'results.json').write_text(json.dumps({'scene':scene,'camera':camera,'initialSmi':initial_smi,'liveFieldStability':stability,'samples':samples,'smi':smi,'validation':{'exactAOfficial':True,'exactCD':equivalence,'stableA':True,'BTerminationErrors':violations}},indent=2))
print('ABLATION_COMPLETE',out,flush=True)
p.enabled=False;m.renderFrame();exit()
