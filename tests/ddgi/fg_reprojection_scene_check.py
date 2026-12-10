"""Same-view Sponza static captures for per-pixel FG and Screen Probe; no PT."""
from pathlib import Path
import os,runpy,json,traceback
from falcor import *

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['FG_REPROJECTION_SCENE_OUTPUT'])
OUT.mkdir(parents=True,exist_ok=False)
helpers=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='fg_scene_check')
records=[]
try:
    m.resizeFrameBuffer(640,360)
    for mode in ('Traditional','ScreenProbeGather'):
        g=runpy.run_path(str(ROOT/'scripts/RTXGIDDGI.py'))['RTXGIDDGI']
        for output in ('Reconstruct.color','Accumulate.output','Accumulate.historyLength'):g.markOutput(output)
        m.addGraph(g);m.setActiveGraph(g)
        m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
        helpers['configure_scene'](m,{'sun_override':'Atrium Sun'})
        p=g.getPass('DDGI')
        p.set_properties({'finalGatherMode':mode,'finalGather':True,'halfResolutionGather':False,
                          'gatherDiffuse':True,'gatherSpecular':False,'restirGather':False})
        for _ in range(128):renderFrame()
        # Freeze the cache after warm-up to isolate final-gather convergence from
        # changing world-cache training. This change invalidates accumulation.
        p.set_properties({'updateEnabled':False})
        for frame in range(1,1025):
            renderFrame()
            if frame not in (1,64,256,1024):continue
            tag=mode+'-'+str(frame)
            m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag
            m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
            camera=m.scene.camera
            records.append({'mode':mode,'frames':frame,'tag':tag,'properties':dict(p.properties),'stats':dict(p.stats),
                            'cameraPosition':[camera.position.x,camera.position.y,camera.position.z],
                            'cameraTarget':[camera.target.x,camera.target.y,camera.target.z]})
        m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    exit(1)
    raise
else:exit(0)
