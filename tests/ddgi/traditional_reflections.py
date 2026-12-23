"""Run using Falcor Release Python, optionally selecting wc, sharc, kajiya or ddgi. No PT."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "build/windows-vs2022/bin/Release"
os.environ["PATH"] = str(BIN) + os.pathsep + os.environ["PATH"]
sys.path[:0] = [str(BIN / "python"), str(ROOT / "build/parity-python")]
import numpy as np
from falcor import Testbed, DeviceType, Logger

Logger.outputs = Logger.OutputFlags.Console
Logger.verbosity = Logger.Level.Error
backend = sys.argv[1] if len(sys.argv) > 1 else 'wc'
assert backend in ('wc', 'sharc', 'kajiya', 'ddgi')
t = Testbed(width=321, height=181, create_window=False, device_type=DeviceType.D3D12)
t.show_ui = False
t.clock.pause()
t.load_scene(Path(__file__).with_suffix('.pyscene'))
g = t.create_render_graph('TraditionalReflections')
g.create_pass('V', 'GBufferRT', dict(samplePattern='Center', useAlphaTest=True, useDOF=False))
gi = g.create_pass('GI', 'RTXGIDDGI', dict(worldCache=backend != 'ddgi', sharc=backend=='sharc',
    kajiya=backend=='kajiya', cacheIndirectOnly=backend in ('wc','sharc'), commonCacheGather=True,
    halfResolutionGather=True, finalGather=True, gatherDiffuse=True, gatherSpecular=False,
    useRTXDI=False, restirGather=False, gatherRayStats=True))
for ch in ('vbuffer','viewW','mvec','mvecW'):
    g.add_edge('V.'+ch,'GI.'+ch)
g.create_pass('R','DDGIReconstruct',{'completedColorKey':'GI.completedColor'})
g.add_edge('GI.color','R.completedColor')
for lobe in ('diffuse','specular'):
    g.add_edge('GI.'+lobe+'RadianceHitDist','R.'+lobe)
    g.add_edge('GI.'+lobe+'Reflectance','R.'+lobe+'Reflectance')
g.add_edge('GI.unfilteredColor','R.direct')
g.add_edge('V.normW','R.normal')
g.add_edge('V.linearZ','R.depth')
g.create_pass('Acc','AccumulatePass',dict(enabled=True,autoReset=False,resetEpochDictionaryKey='GI.gatherMethodEpoch',
    bypassDictionaryKey='GI.internallyFiltered'))
g.add_edge('R.color','Acc.input')
for ch in ('V.posW','GI.gatherSpecular','GI.gatherDiffuse','GI.color','GI.indirect','R.color','Acc.output'):
    g.mark_output(ch)
t.render_graph = g

def read(ch):
    a = np.asarray(g.get_output(ch).to_numpy())[...,:3].astype(np.float32)
    assert np.isfinite(a).all(),ch
    return a

def step(**options):
    if options:
        gi.set_properties(options)
    t.frame()
    return gi.stats['gatherPrimarySpecularRays']

for _ in range(5):
    step()
pos = read('V.posW')
valid = np.abs(pos[...,1]) > .0001
masks = [valid & (np.abs(pos[...,0]-i) < .45) for i in range(-2,3)]
assert all(m.sum()>1000 for m in masks)
cases = [('Traditional', True), ('Traditional', False), ('ScreenProbeGather', True),
         ('KajiyaRTDGI', True), ('LumenScreenProbeGather', True)]
for mode, half in cases:
    if len(sys.argv) > 2 and mode != sys.argv[2]:
        continue
    assert step(finalGatherMode=mode, halfResolutionGather=half, traditionalReflections=False)==0
    assert not np.any(read('GI.gatherSpecular'))
    epoch=gi.stats['gatherMethodEpoch']
    rays=step(traditionalReflections=True,reflectionMaxRoughness=.4)
    assert gi.stats['gatherMethodEpoch']>epoch
    sr=read('GI.gatherSpecular')
    means=[round(float(sr[m].mean()),4) for m in masks]
    print(backend,mode,'half' if half else 'full',rays,means,flush=True)
    assert means[0]>.3 and means[1]>.2 and 0 < means[2] < .8*means[1] and means[3:]==[0,0]
    assert rays <= np.sum((pos[...,0] < .5) & (np.abs(pos[...,0])+np.abs(pos[...,1]) > 0))
    assert rays >= sum(m.sum() for m in masks[:3])*.85
    # Pure mirrors have no primary NEE here. Check composition and accumulator reset.
    for ch in ('GI.indirect','GI.color','R.color','Acc.output'):
        assert np.allclose(read(ch)[masks[0]],sr[masks[0]],atol=.001),ch
    assert np.count_nonzero(sr[...,0][masks[0]])==masks[0].sum()
    narrow=step(reflectionMaxRoughness=.1)
    assert 0<narrow<rays and not np.any(read('GI.gatherSpecular')[masks[1]])
    assert step(traditionalReflections=False)==0
    assert not np.any(read('Acc.output')[masks[0]])
print('PASS',backend)
