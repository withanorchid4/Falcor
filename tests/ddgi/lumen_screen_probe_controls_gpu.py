"""Runtime LSP interpolation/jitter/history controls. No PT or timing claim."""
from pathlib import Path
import json,os,runpy,traceback
from falcor import *
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['LSP_CONTROLS_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
class NoRegister:
    def addGraph(self,g):pass
records=[]
try:
    runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene'](OUT/'scene.pyscene')
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    g=factory(lighting_mode='FixedDepth');m.resizeFrameBuffer(161,119)
    for channel in ('GI.color','GI.indirect','Accumulate.output'):g.markOutput(channel)
    m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'scene.pyscene'))
    m.clock.pause();m.scene.animated=False
    p=g.getPass('GI');p.set_properties({'gatherRayStats':True,'lumenScreenProbeAO':False})
    assert p.properties['lumenScreenProbeStochasticInterpolation']
    assert p.properties['lumenScreenProbeReconstructionJitter']
    assert p.properties['lumenScreenProbeTemporalMaxFrames']==32
    budget=None
    def save(tag,frames):
        for _ in range(frames):renderFrame()
        s=dict(p.stats)
        assert s['lumenScreenProbeStageMask']==32767
        assert s['gatherOcclusionRays']==0
        m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag
        m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
        records.append({'tag':tag,'stats':s,'properties':dict(p.properties)})
        (OUT/'progress.json').write_text(json.dumps(records,indent=2))
        return s
    for index,(stochastic,jitter,history) in enumerate(((True,True,10),(False,True,10),
            (False,False,10),(False,False,32),(True,False,32),(True,True,10))):
        epoch=int(p.stats['gatherMethodEpoch'])
        p.set_properties({'lumenScreenProbeStochasticInterpolation':stochastic,
            'lumenScreenProbeReconstructionJitter':jitter,'lumenScreenProbeTemporalMaxFrames':history})
        s=save('case-%d-first'%index,1)
        assert s['lumenScreenProbeFrame']==1,(index,s)
        if index:assert s['gatherMethodEpoch']>epoch
        if budget is None:budget=s['gatherCandidateRays']
        assert s['gatherCandidateRays']==budget,(index,budget,s)
        save('case-%d-settled'%index,80)
    p.set_properties({'finalGatherMode':'KajiyaRTDGI'})
    renderFrame()
    p.set_properties({'lumenScreenProbeStochasticInterpolation':False,'lumenScreenProbeTemporalMaxFrames':32})
    p.set_properties({'finalGatherMode':'LumenScreenProbeGather'})
    save('mode-return',4)
    assert not p.properties['lumenScreenProbeStochasticInterpolation']
    assert p.properties['lumenScreenProbeTemporalMaxFrames']==32
    (OUT/'complete.json').write_text(json.dumps(records,indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
