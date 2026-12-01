"""Independent high-spp shared PT reference. Run in Mogwai, separate output."""
from falcor import *
from pathlib import Path
import os,json,runpy,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['WC_REFERENCE_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
N=int(os.environ.get('WC_REFERENCE_FRAMES','8192'))
def frames(n):
    for _ in range(n):renderFrame()
def capture(tag):m.frameCapture.baseFilename=tag;m.frameCapture.capture()
try:
    cfg=json.loads((R/'scripts/scenes/CornellRTXGI.json').read_text());cfg['directionalLight']['enabled']=False;cfg['ceilingPointLight']['enabled']=True
    (O/'cornell.json').write_text(json.dumps(cfg));os.environ['CORNELL_RTXGI_CONFIG']=str(O/'cornell.json')
    for scene in ['CornellLambert','SponzaLambert']:
        g=runpy.run_path(str(R/'scripts/PTReference.py'))['PTReference']
        g.updatePass('Accumulate',{'autoReset':False,'precisionMode':'SingleCompensated'})
        g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g)
        m.loadScene(str(R/'scripts/scenes'/f'{scene}.pyscene'));m.clock.pause();m.scene.camera.animated=False
        if scene=='SponzaLambert':m.scene.getLight('Atrium Point').active=True;m.scene.getLight('Atrium Sun').active=False
        m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
        pt=g.getPass('PT');acc=g.getPass('Accumulate');pt.useFixedSeed=True
        for name,offset in [('a',200001),('b',300001)]:
            acc.reset()
            for i in range(N):
                pt.fixedSeed=offset+i;renderFrame()
                if i+1 in [N//2,N]:capture(f'{scene}-pt-{name}-{(i+1)*8}')
                if (i+1)%512==0:(O/'progress.json').write_text(json.dumps({'scene':scene,'sequence':name,'frame':i+1,'target':N}))
        m.removeGraph(g)
    (O/'complete.json').write_text(json.dumps({'frames_per_sequence':N,'total_spp':N*16,'resolution':[960,540],'seed_offsets':[200001,300001]}))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
