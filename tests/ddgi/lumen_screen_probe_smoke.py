"""GPU integration, shared lighting and ray accounting. No PT reference."""
from pathlib import Path
import os, runpy, json, traceback
from falcor import *
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['LUMEN_SCREEN_PROBE_OUTPUT'])
OUT.mkdir(parents=True,exist_ok=False)
class NoRegister:
    def addGraph(self,g): pass
records=[]
try:
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene'](OUT/'noise.pyscene')
    m.resizeFrameBuffer(160,120)
    m.profiler.enabled=False
    g=factory(lighting_mode='FixedDepth');g.markOutput('GI.indirect');g.markOutput('GI.color');g.markOutput('Accumulate.output')
    m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'noise.pyscene'))
    m.clock.pause();m.scene.animated=False
    p=g.getPass('GI');p.set_properties({'gatherRayStats':True})
    def save(tag,frames=1):
        for _ in range(frames):renderFrame()
        m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag
        m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
        stats=dict(p.stats)
        records.append({'tag':tag,'stats':stats,'properties':dict(p.properties)})
        (OUT/'progress.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
    for mode in ('LumenScreenProbeGather','KajiyaRTDGI'):
        p.set_properties({'finalGatherMode':mode,'comparisonLighting':True})
        save(mode+'-first',2);save(mode+'-static',128)
        if mode=='KajiyaRTDGI':
            p.set_properties({'comparisonLighting':False});save('native-lighting',2)
            p.set_properties({'comparisonLighting':True});save('comparison-lighting',2)
        for i in range(12):
            m.scene.camera.position=float3(.02*(i+1),3,0);m.scene.camera.target=float3(.02*(i+1),0,0)
            save(mode+'-move-%02d'%i)
        save(mode+'-stop',64)
        p.set_properties({'enableGI':False});save(mode+'-off',2)
        p.set_properties({'enableGI':True});save(mode+'-on',3)
        m.resizeFrameBuffer(161,119);save(mode+'-resize',3)
        p.reset();save(mode+'-reset',3)
        m.resizeFrameBuffer(160,120)
    p.set_properties({'finalGatherMode':'Traditional','finalGather':True});save('traditional',2)
    p.set_properties({'finalGatherMode':'ScreenProbeGather'});save('simplified',2)
    p.set_properties({'finalGatherMode':'LumenScreenProbeGather'});save('return',8)
    # Static camera/receiver + moved shadow caster must discard long direct history.
    dynamic=(OUT/'noise.pyscene').read_text().replace('sceneBuilder.addLight(sun)','')+"""
point=PointLight('Indoor')
point.position=float3(0,3,0)
point.intensity=float3(20)
sceneBuilder.addLight(point)
blockerMaterial=PBRTDiffuseMaterial('Blocker')
blockerMaterial.baseColor=float4(0,0,0,1)
blocker=sceneBuilder.addNode('MovingBlocker',Transform(translation=float3(-.8,1,0),scaling=float3(.6)))
sceneBuilder.addMeshInstance(blocker,sceneBuilder.addTriangleMesh(TriangleMesh.createCube(),blockerMaterial))
animation=Animation('BlockerMotion',blocker,2.)
animation.addKeyframe(0.,Transform(translation=float3(-.8,1,0),scaling=float3(.6)))
animation.addKeyframe(.9,Transform(translation=float3(-.8,1,0),scaling=float3(.6)))
animation.addKeyframe(1.,Transform(translation=float3(.8,1,0),scaling=float3(.6)))
animation.addKeyframe(2.,Transform(translation=float3(.8,1,0),scaling=float3(.6)))
sceneBuilder.addAnimation(animation)
"""
    (OUT/'dynamic.pyscene').write_text(dynamic)
    g.markOutput('GI.unfilteredColor')
    m.loadScene(str(OUT/'dynamic.pyscene'));m.scene.animated=True;m.clock.pause();m.clock.time=0.
    save('shadow-before',512)
    m.clock.time=1.;save('shadow-moved',1);save('shadow-settled',8)
    (OUT/'complete.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1);raise
else:exit(0)
