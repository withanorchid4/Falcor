"""Long static convergence, motion and stop regression. No PT reference."""
from pathlib import Path
import os, runpy, json, traceback, time
from falcor import *

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['REPROJECTION_STATIC_OUTPUT'])
OUT.mkdir(parents=True,exist_ok=False)
runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene'](OUT/'noise.pyscene')
try:
    m.resizeFrameBuffer(160,120)
    g=runpy.run_path(str(ROOT/'scripts/RTXGIDDGI.py'))['RTXGIDDGI']
    for channel in ('DDGI.color','Reconstruct.color','Accumulate.output','Accumulate.historyLength','Visibility.posW'):g.markOutput(channel)
    m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'noise.pyscene'))
    m.clock.pause();m.scene.animated=False
    mode=os.environ.get('REPROJECTION_MODE','ScreenProbeGather')
    half=os.environ.get('REPROJECTION_HALF_RESOLUTION','0')=='1'
    g.getPass('DDGI').set_properties({'finalGatherMode':mode,'finalGather':True,'halfResolutionGather':half,
        'gatherDiffuse':True,'gatherSpecular':False,'restirGather':False,'updateEnabled':False})
    (OUT/'configuration.json').write_text(json.dumps({'mode':mode,'halfResolution':half,
        'properties':dict(g.getPass('DDGI').properties),'rawChannel':'Reconstruct.color'},indent=2),encoding='utf-8')
    records=[]
    def capture(tag):
        renderFrame()
        m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag
        m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
        records.append({'tag':tag,'count':g.getPass('Accumulate').accumulatedFrameCount})
    start=time.monotonic()
    for i in range(256):capture('static-%03d'%(i+1))
    target=max(256,int(os.environ.get('REPROJECTION_STATIC_FRAMES','256')))
    seconds=float(os.environ.get('REPROJECTION_STATIC_SECONDS','120'))
    checkpoints=[{'frames':32,'tag':'static-032'},{'frames':256,'tag':'static-256'}]
    for frame in range(257,target+1):
        stopping=frame==target or (seconds>0 and time.monotonic()-start>=seconds)
        if frame in (1024,4096,16384) or stopping:
            tag='converged-%05d'%frame
            capture(tag);checkpoints.append({'frames':frame,'tag':tag})
        else:renderFrame()
        if stopping:break
    (OUT/'convergence.json').write_text(json.dumps({'checkpoints':checkpoints,'seconds':time.monotonic()-start,
        'requestedFrames':target,'budgetSeconds':seconds,'noPT':True},indent=2),encoding='utf-8')
    for i in range(12):
        x=.02*(i+1)
        m.scene.camera.position=float3(x,3,0);m.scene.camera.target=float3(x,0,0)
        capture('moving-%03d'%(i+1))
    for i in range(96):capture('stop-%03d'%(i+1))
    g.getPass('Accumulate').reset();capture('reset')
    m.resizeFrameBuffer(161,119);capture('resize')
    (OUT/'complete.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    exit(1)
    raise
else:exit(0)
