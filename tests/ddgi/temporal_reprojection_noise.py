"""Moving diffuse plane under a finite emissive ceiling: noise/timing, no PT.

Set REPROJECTION_NOISE_OUTPUT to a new directory. Report temporal fluctuation,
not error to ground truth; the slow pan also produces slight true lighting change.
"""
from pathlib import Path
import os, runpy, json, traceback
from falcor import *

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['REPROJECTION_NOISE_OUTPUT'])
OUT.mkdir(parents=True,exist_ok=False)
runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene'](OUT/'noise.pyscene')
try:
    m.resizeFrameBuffer(160,120)
    g=runpy.run_path(str(ROOT/'scripts/RTXGIDDGI.py'))['RTXGIDDGI']
    for output in ('DDGI.color','Reconstruct.color','Accumulate.output','Accumulate.historyLength'): g.markOutput(output)
    m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'noise.pyscene'))
    m.clock.pause();m.scene.animated=False
    mode=os.environ.get('REPROJECTION_MODE','ScreenProbeGather')
    half=os.environ.get('REPROJECTION_HALF_RESOLUTION','0')=='1'
    g.getPass('DDGI').set_properties({'finalGatherMode':mode,'finalGather':True,'halfResolutionGather':half,
        'gatherDiffuse':True,'gatherSpecular':False,'restirGather':False,'updateEnabled':False})
    (OUT/'configuration.json').write_text(json.dumps({'mode':mode,'halfResolution':half,
        'properties':dict(g.getPass('DDGI').properties),'rawChannel':'Reconstruct.color'},indent=2),encoding='utf-8')
    for _ in range(8):renderFrame()
    for i in range(32):
        x=.02*(i+1)
        m.scene.camera.position=float3(x,3,0);m.scene.camera.target=float3(x,0,0)
        renderFrame()
        m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename='pan-%02d'%i
        m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
    m.resizeFrameBuffer(1280,720)
    for _ in range(8):renderFrame()
    m.profiler.enabled=True
    for _ in range(8):renderFrame()
    m.profiler.start_capture()
    for i in range(32):
        x=.64+.002*(i+1)
        m.scene.camera.position=float3(x,3,0);m.scene.camera.target=float3(x,0,0)
        renderFrame()
    (OUT/'timing.json').write_text(json.dumps(m.profiler.end_capture()),encoding='utf-8')
    m.profiler.enabled=False
    (OUT/'complete.txt').write_text('32 pan frames, 32 timing frames at 1280x720; no PT',encoding='utf-8')
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    exit(1)
    raise
else:exit(0)
