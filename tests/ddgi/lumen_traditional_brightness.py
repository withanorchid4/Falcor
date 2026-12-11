"""Reproduce LSP/Traditional brightness differences before attribution. No PT.

Traditional is explicitly full-resolution/diffuse-only for measurable GI.indirect.
Its cache lighting is NOT the mature paths' fixed-depth lighting contract.
"""
from pathlib import Path
import json,os,runpy,traceback,time
from falcor import *
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['LSP_BRIGHTNESS_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
class NoRegister:
    def addGraph(self,g):pass
records=[]
try:
    helper=runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))
    helper['write_noise_scene'](OUT/'ceiling-1.pyscene')
    text=(OUT/'ceiling-1.pyscene').read_text()
    (OUT/'ceiling-20.pyscene').write_text(text.replace('emitter.emissiveFactor = 1.','emitter.emissiveFactor = 20.'))
    pure=text.replace("black=StandardMaterial('Black')","black=PBRTDiffuseMaterial('Black')")
    pure=pure.replace('black.metallic=1.\n','').replace('black.roughness=0.\n','')
    (OUT/'ceiling-pure-1.pyscene').write_text(pure)
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    bench=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='brightness_helper')
    fixtures=[('ceiling-1',OUT/'ceiling-1.pyscene',160,120),
              ('ceiling-20',OUT/'ceiling-20.pyscene',160,120),
              ('sponza',ROOT/'scripts/scenes/SponzaLambert.pyscene',320,180)]
    fixtures.append(('ceiling-pure-1',OUT/'ceiling-pure-1.pyscene',160,120))
    user_scene=os.environ.get('LSP_BRIGHTNESS_SCENE')
    if user_scene:fixtures.append(('user',Path(user_scene),320,180))
    selected=os.environ.get('LSP_BRIGHTNESS_FIXTURES')
    if selected:fixtures=[f for f in fixtures if f[0] in selected.split(',')]
    backend=os.environ.get('LSP_BRIGHTNESS_BACKEND','ddgi')
    cases=[('traditional','Traditional',False),('traditional-nocache','Traditional',False),('lumen-off','LumenScreenProbeGather',False),
           ('lumen-on','LumenScreenProbeGather',True),('kajiya-off','KajiyaRTDGI',False),
           ('lumen-fixed','LumenScreenProbeGather',False),('kajiya-fixed','KajiyaRTDGI',False),
           ('kajiya-native','KajiyaRTDGI',False)]
    selected_cases=os.environ.get('LSP_BRIGHTNESS_CASES')
    if selected_cases:cases=[c for c in cases if c[0] in selected_cases.split(',')]
    for fixture,path,w,h in fixtures:
        for case,mode,ao in cases:
            m.resizeFrameBuffer(w,h)
            g=factory(backend=backend)
            for channel in ('GI.indirect','GI.color','Accumulate.output','Visibility.posW','Visibility.normW'):
                g.markOutput(channel)
            p=g.getPass('GI')
            p.set_properties({'finalGatherMode':mode,'halfResolutionGather':False,'gatherDiffuse':True,
                'gatherSpecular':False,'lumenScreenProbeAO':ao,'kajiyaRTDGIAO':False,'useRTXDI':False,
                'gatherLightingMode':'FixedDepth' if case.endswith('-fixed') else 'KajiyaNative' if case.endswith('-native') else os.environ.get('LSP_BRIGHTNESS_LIGHTING','CommonCache')})
            if case=='traditional-nocache':
                assert backend=='ddgi','Far-volume isolation only applies to DDGI.'
                p.set_properties({'autoBounds':False,'gridMin':float3(10000), 'gridMax':float3(10010)})
            g.getPass('Accumulate').set_properties({'temporalReprojection':False})
            m.addGraph(g);m.setActiveGraph(g)
            start=time.monotonic();m.loadScene(str(path));m.clock.pause();m.scene.animated=False
            if fixture=='sponza':
                bench['configure_scene'](m,{'sun_override':'Atrium Sun'})
                m.scene.camera.position=float3(-9,1.6,0);m.scene.camera.target=float3(8,2.5,0)
                m.scene.camera.focalLength=18.;m.scene.camera.frameHeight=24.
            for _ in range(256):renderFrame()
            preparation=time.monotonic()-start
            for index in range(32):
                renderFrame()
                tag='%s-%s-%02d'%(fixture,case,index)
                m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag
                m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
                if index in (0,31):
                    record={'fixture':fixture,'case':case,'tag':tag,'backend':backend,
                        'properties':dict(p.properties),'stats':dict(p.stats),
                        'accumulation':dict(g.getPass('Accumulate').properties),
                        'preparationSeconds':preparation,'warmupFrames':256,'sampleFrames':32,
                        'camera':{'position':[m.scene.camera.position.x,m.scene.camera.position.y,m.scene.camera.position.z],
                                  'target':[m.scene.camera.target.x,m.scene.camera.target.y,m.scene.camera.target.z]}}
                    records.append(record)
                    (OUT/'progress.json').write_text(json.dumps(records,indent=2))
            m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps({'records':records,'noPT':True,
        'note':'Traditional full-resolution diffuse-only; hit-lighting mode is explicit in each case properties. AO on/off are separate cases.'},indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
