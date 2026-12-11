"""Common cache / fixed depth / Kajiya-native integration and lifecycle. No PT."""
from pathlib import Path
import os,json,runpy,traceback
from falcor import *
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['FG_LIGHTING_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
class NoRegister:
    def addGraph(self,g):pass
rows=[]
try:
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene'](OUT/'scene.pyscene')
    backends=os.environ.get('FG_LIGHTING_BACKENDS','ddgi,wc,sharc,kajiya').split(',')
    for backend in backends:
        m.resizeFrameBuffer(161,119);g=factory(backend=backend)
        for ch in ('GI.color','GI.indirect','Accumulate.output'):g.markOutput(ch)
        m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'scene.pyscene'))
        m.clock.pause();m.scene.animated=False
        p=g.getPass('GI');p.set_properties({'lumenScreenProbeAO':False,'kajiyaRTDGIAO':False})
        assert p.properties['gatherLightingMode']=='CommonCache'
        def save(tag,frames=1,first=False):
            for _ in range(frames):renderFrame()
            props=dict(p.properties);s=dict(p.stats);lighting=props['gatherLightingMode']
            assert s['gatherLightingMode']==lighting
            assert s['comparisonLighting']==(lighting=='FixedDepth')
            cache=s['cacheResourceStats']
            if lighting=='FixedDepth':assert cache['totalBytes']==0,(tag,cache)
            elif backend=='ddgi':
                # CacheResourceAccounting explicitly excludes SDK DDGI resources.
                assert s['updatedFrames']>0 and s['totalProbes']>0,(tag,s)
            else:assert cache['totalBytes']>0,(tag,cache)
            if first and props['finalGatherMode']=='LumenScreenProbeGather':assert s['lumenScreenProbeFrame']==1,(tag,s)
            if first and props['finalGatherMode']=='KajiyaRTDGI':assert s['kajiyaRTDGIFrame']==1,(tag,s)
            name=backend+'-'+tag
            m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=name
            m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
            rows.append({'tag':name,'properties':props,'stats':s})
            (OUT/'progress.json').write_text(json.dumps(rows,indent=2))
        save('lumen-common-first',first=True);save('lumen-common',32)
        epoch=p.stats['gatherMethodEpoch'];p.set_properties({'gatherLightingMode':'FixedDepth'})
        save('lumen-fixed',first=True);assert p.stats['gatherMethodEpoch']>epoch
        p.set_properties({'gatherLightingMode':'CommonCache'});save('lumen-cache-return',first=True)
        p.set_properties({'finalGatherMode':'KajiyaRTDGI'});save('kajiya-common',first=True)
        p.set_properties({'comparisonLighting':False});save('kajiya-native',first=True)
        assert p.properties['gatherLightingMode']=='KajiyaNative'
        p.set_properties({'comparisonLighting':True});save('kajiya-fixed',first=True)
        p.set_properties({'gatherLightingMode':'CommonCache'});save('kajiya-cache-return',first=True)
        # get/set round trip must not reinterpret the legacy false alias as Native.
        p.set_properties(dict(p.properties));save('roundtrip')
        assert p.properties['gatherLightingMode']=='CommonCache'
        p.set_properties({'finalGatherMode':'Traditional','halfResolutionGather':False,'gatherSpecular':False})
        save('traditional-common',4)
        p.set_properties({'gatherLightingMode':'FixedDepth'});save('traditional-fixed',4)
        p.set_properties({'finalGatherMode':'LumenScreenProbeGather','gatherLightingMode':'CommonCache'})
        m.resizeFrameBuffer(163,117);save('resize',3)
        p.set_properties({'enableGI':False});renderFrame()
        p.set_properties({'enableGI':True});save('gi-return',2)
        m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps({'records':rows,'backends':backends,'noPT':True},indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
