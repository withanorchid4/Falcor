"""Native rigid translation, old-location clearing, and lifecycle checks in Mogwai."""
import array,json,math
from pathlib import Path
from falcor import RenderGraph,createPass
ROOT=Path(__file__).resolve().parents[2]
out=ROOT/'build/falcor-traversal/native-integration-rigid';out.mkdir(parents=True,exist_ok=True)
m.resizeFrameBuffer(321,179);m.clock.pause();m.clock.time=0
m.loadScene(str(ROOT/'scripts/scenes/NativeBrixelizerRigid.pyscene'))
g=RenderGraph('NativeRigid');p=createPass('RayTraversalExperiment',dict(enabled=True,algorithm='amd-brixelizer-native',cellSize=.1,synchronousTiming=True))
g.addPass(p,'Experiment');g.markOutput('Experiment.result');g.markOutput('Experiment.color');m.addGraph(g)
def settle(n=120):
    for _ in range(n):
        m.renderFrame();s=p.getStats();assert p.enabled,s
    return s
def save(name):
    path=out/(name+'.bin');p.saveResults(str(path));a=array.array('f');a.frombytes(path.read_bytes());assert all(map(math.isfinite,a));return a
settle();before=save('before')
m.clock.time=1
settle();after=save('after')
old=[i for i in range(2,len(before),4) if before[i]>0 and after[i]==0]
new=[i for i in range(2,len(before),4) if before[i]==0 and after[i]>0]
assert len(old)>100 and len(new)>100,(len(old),len(new))
def equivalent(a,b):
    assert a[2::4]==b[2::4]
    assert max(abs(x-y) for x,y in zip(a[0::4],b[0::4]))<1e-4
p.rebuild();settle();rebuilt=save('rebuilt');equivalent(after,rebuilt)
p.algorithm='hwrt';settle(8);save('hwrt')
p.algorithm='amd-brixelizer-native';settle();returned=save('returned');equivalent(returned,after)
p.enabled=False;m.renderFrame();p.enabled=True;settle();equivalent(save('reenabled'),after)
p.enabled=False;m.renderFrame()
(out/'verification.json').write_text(json.dumps(dict(oldPixelsCleared=len(old),newPixelsHit=len(new),rebuildHitExactDepthTolerance=1e-4,modeSwitchHitExactDepthTolerance=1e-4,disableEnableHitExactDepthTolerance=1e-4),indent=2))
print('NATIVE_RIGID_PASS',len(old),len(new),flush=True)
exit()
