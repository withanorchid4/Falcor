"""LSP tiny/odd viewports and global-light history policy. No PT reference."""
from pathlib import Path
import json, os, runpy, traceback
from falcor import *

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['LSP_AUDIT_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
class NoRegister:
    def addGraph(self,g): pass
records=[]
try:
    runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene'](OUT/'scene.pyscene')
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    g=factory(lighting_mode='FixedDepth');g.markOutput('GI.color');g.markOutput('GI.indirect');g.markOutput('Accumulate.output')
    m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'scene.pyscene'))
    m.clock.pause();m.scene.animated=False
    p=g.getPass('GI');p.set_properties({'lumenScreenProbeAO':False})
    def save(tag,frames=1,valid=None,previous_frame=None):
        for _ in range(frames):renderFrame()
        s=dict(p.stats)
        if valid is not None:assert s['lumenScreenProbeScreenHistoryValid']==valid,(tag,s)
        if previous_frame is not None:assert s['lumenScreenProbeFrame']==previous_frame+frames,(tag,s)
        assert s['lumenScreenProbeStageMask']==(131071 if p.properties['lumenScreenProbeAO'] else 32767)
        m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag
        m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
        records.append({'tag':tag,'stats':s})
        (OUT/'progress.json').write_text(json.dumps(records,indent=2))
        return int(s['lumenScreenProbeFrame'])
    for w,h in ((1,1),(1,17),(17,1),(7,9),(17,17),(31,33)):
        m.resizeFrameBuffer(w,h)
        for ao in (False,True):
            p.set_properties({'lumenScreenProbeAO':ao})
            # All eight placement jitter phases, including partial last tiles.
            save('tiny-%dx%d-ao%d'%(w,h,ao),8)
    m.resizeFrameBuffer(161,119);p.set_properties({'lumenScreenProbeAO':False})
    frame=save('light-warm',16,valid=True)
    sun=m.scene.getLight('Sun')
    for tag,value,valid in (('sun-exact-four',4.,True),('sun-above-four',20.,False),
            ('sun-recover',20.,True),('sun-small-decrease',10.,True),
            ('sun-exact-quarter',2.5,True),('sun-below-quarter',.1,False),
            ('sun-zero',0.,False),('sun-zero-stable',0.,True),('sun-on',1.,False)):
        sun.intensity=float3(value)
        frame=save(tag,valid=valid,previous_frame=frame)
    # A tiny RGBE map makes this test independent of optional media downloads.
    (OUT/'sky.hdr').write_bytes(b'#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 1 +X 1\n'+bytes((128,128,128,129)))
    m.scene.setEnvMap(str(OUT/'sky.hdr'))
    frame=save('sky-warm',8,valid=True)
    for tag,value,valid in (('sky-exact-four',4.,True),('sky-above-four',20.,False),
                          ('sky-recover',20.,True),('sky-below-quarter',1.,False)):
        m.scene.envMap.intensity=value
        frame=save(tag,valid=valid,previous_frame=frame)
    m.scene.envMap.tint=float3(.01)
    save('sky-tint-change',valid=False,previous_frame=frame)
    # Grazing view of a plane: retain the agreed fixed 1% gate and record its
    # behavior separately, without silently relaxing rejection near silhouettes.
    m.scene.envMap=None
    g.markOutput('Visibility.posW')
    m.scene.camera.position=float3(0,.2,3);m.scene.camera.target=float3(0,0,0)
    m.scene.camera.up=float3(0,1,0)
    for _ in range(64):renderFrame()
    for i in range(16):save('grazing-static-%02d'%i)
    for i in range(16):
        x=.01*(i+1)
        m.scene.camera.position=float3(x,.2,3);m.scene.camera.target=float3(x,0,0)
        save('grazing-pan-%02d'%i)
    (OUT/'complete.json').write_text(json.dumps(records,indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
