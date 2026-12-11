"""Mature FG static/moving noise, cache independence and native ray budgets. No PT."""
from pathlib import Path
import os,runpy,json,traceback,time
from falcor import *
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['LUMEN_SCREEN_PROBE_OUTPUT'])
OUT.mkdir(parents=True,exist_ok=False)
class NoRegister:
    def addGraph(self,g):pass
records=[]
try:
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene'](OUT/'noise.pyscene')
    metal=(OUT/'noise.pyscene').read_text().replace("PBRTDiffuseMaterial('Lambert')","StandardMaterial('Metal')")
    metal=metal.replace('material.baseColor = float4(.5, .5, .5, 1)', 'material.baseColor = float4(.8, .7, .6, 1)\nmaterial.metallic=1.\nmaterial.roughness=.3')
    (OUT/'metal.pyscene').write_text(metal)
    mirror=(OUT/'noise.pyscene').read_text().replace('black.baseColor=float4(0,0,0,1)','black.baseColor=float4(.8,.8,.8,1)')
    (OUT/'mirror.pyscene').write_text(mirror)
    def capture(g,p,tag):
        m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag
        m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
        stats=dict(p.stats)
        assert stats['comparisonLighting'] and stats['gatherRayStats']
        expected=131071 if stats['lumenScreenProbeGather'] else 131071
        key='lumenScreenProbeStageMask' if stats['lumenScreenProbeGather'] else 'kajiyaRTDGIStageMask'
        assert stats[key]==expected,(tag,stats)
        records.append({'tag':tag,'stats':stats})
        (OUT/'progress.json').write_text(json.dumps(records,indent=2))
    for mode in ('LumenScreenProbeGather','KajiyaRTDGI'):
        m.resizeFrameBuffer(160,120)
        g=factory(comparison_mode=mode,lighting_mode='FixedDepth')
        for channel in ('GI.color','GI.indirect','GI.unfilteredColor','Accumulate.output','Visibility.posW'):g.markOutput(channel)
        m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'noise.pyscene'))
        m.clock.pause();m.scene.animated=False
        p=g.getPass('GI');p.set_properties({'gatherRayStats':True})
        for _ in range(64):renderFrame()
        for i in range(32):renderFrame();capture(g,p,mode+'-static-%02d'%i)
        for i in range(32):
            x=.015*(i+1);m.scene.camera.position=float3(x,3,0);m.scene.camera.target=float3(x,0,0)
            renderFrame();capture(g,p,mode+'-pan-%02d'%i)
        for _ in range(64):renderFrame()
        for i in range(16):renderFrame();capture(g,p,mode+'-stop-%02d'%i)
        for fixture in ('metal','mirror'):
            m.loadScene(str(OUT/(fixture+'.pyscene')));m.clock.pause();m.scene.animated=False
            for _ in range(32):renderFrame()
            for i in range(16):renderFrame();capture(g,p,mode+'-'+fixture+'-%02d'%i)
        m.removeGraph(g)
    # Four backend selectors must be observationally identical with cache-free lighting.
    for backend in ('ddgi','wc','sharc','kajiya'):
        m.resizeFrameBuffer(321,181)
        g=factory(backend=backend,lighting_mode='FixedDepth');g.markOutput('GI.indirect');g.markOutput('GI.color');g.markOutput('Accumulate.output')
        m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'noise.pyscene'))
        p=g.getPass('GI');p.set_properties({'gatherRayStats':True,'showProbes':True})
        for _ in range(16):renderFrame()
        capture(g,p,'backend-'+backend)
        m.removeGraph(g)
    # Complex geometry and real lighting; count atomics and timing are separate runs.
    helper=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='lumen_scene_helper')
    for mode in ('LumenScreenProbeGather','KajiyaRTDGI'):
        m.resizeFrameBuffer(640,360)
        g=factory(comparison_mode=mode,lighting_mode='FixedDepth');g.markOutput('GI.color');g.markOutput('GI.indirect')
        m.addGraph(g);m.setActiveGraph(g)
        loading=time.monotonic();m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
        helper['configure_scene'](m,{'sun_override':'Atrium Sun'})
        m.clock.pause();m.scene.animated=False
        p=g.getPass('GI');p.set_properties({'gatherRayStats':True})
        for _ in range(64):renderFrame()
        for i in range(6):renderFrame();capture(g,p,mode+'-sponza-budget-%02d'%i)
        prep=time.monotonic()-loading
        p.set_properties({'gatherRayStats':False})
        for _ in range(16):renderFrame()
        m.profiler.enabled=True
        for _ in range(8):renderFrame()
        m.profiler.start_capture()
        for _ in range(32):renderFrame()
        timing=m.profiler.end_capture();m.profiler.enabled=False
        (OUT/(mode+'-timing.json')).write_text(json.dumps({'preparationSeconds':prep,'capture':timing}))
        m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps({'records':records,'noPT':True},indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
