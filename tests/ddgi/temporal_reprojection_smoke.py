"""GPU motion/history regression for lightweight Screen Probe accumulation; no PT."""
from pathlib import Path
import os, runpy, json, traceback
from falcor import *

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ['REPROJECTION_SMOKE_OUTPUT'])
OUT.mkdir(parents=True, exist_ok=False)
# Reuse the analytic fixture text without executing its full four-backend test.
source = (ROOT / 'tests/ddgi/screen_probe_adaptive_smoke.py').read_text()
scene = source.split("write_text('''", 1)[1].split("''', encoding=", 1)[0]
scene = scene.replace('float3(.04, 1, 8)', 'float3(.3, 1, 8)')
(OUT / 'thin.pyscene').write_text(scene, encoding='utf-8')
records = []
backend = os.environ.get('REPROJECTION_BACKEND', 'RTXGIDDGI')
name = 'DDGI' if backend == 'RTXGIDDGI' else 'WorldCache'
try:
    m.resizeFrameBuffer(160, 120)
    g = runpy.run_path(str(ROOT / 'scripts' / (backend+'.py')))[backend]
    settings = dict(g.getPass('Accumulate').properties)
    settings.update(maxFrameCount=1, autoReset=True)
    g.updatePass('Accumulate', settings)  # Active reprojection must keep updating past legacy Stop.
    for channel in (name+'.color', name+'.diffuseReflectance', 'Reconstruct.color', 'Accumulate.output', 'Accumulate.historyLength',
                    'Visibility.mvec', 'Visibility.linearZ'):
        g.markOutput(channel)
    m.addGraph(g); m.setActiveGraph(g)
    m.loadScene(str(OUT / 'thin.pyscene')); m.clock.pause(); m.scene.animated = False
    p, accumulation = g.getPass(name), g.getPass('Accumulate')
    p.set_properties({'finalGatherMode': 'ScreenProbeGather'})
    def capture(tag, frames=1):
        for _ in range(frames): renderFrame()
        m.frameCapture.outputDir = str(OUT); m.frameCapture.baseFilename = tag
        m.frameCapture.captureAllOutputs = False; m.frameCapture.capture()
        camera = m.scene.camera
        properties=dict(p.properties)
        active=accumulation.enabled and properties['enableGI'] and (properties['finalGatherMode']=='ScreenProbeGather' or
            (properties['finalGatherMode']=='Traditional' and properties['finalGather'] and not properties['restirGather']))
        records.append({'tag': tag, 'name': name, 'backend': backend, 'count': accumulation.accumulatedFrameCount,
                        'rawChannel':'Reconstruct.color','reprojectionExpected':active,
                        'position': [camera.position.x, camera.position.y, camera.position.z],
                        'target': [camera.target.x, camera.target.y, camera.target.z]})
    capture('first')
    capture('static', 7)
    for i in range(12):
        x = .01 * (i+1)
        m.scene.camera.position = float3(x,3,0); m.scene.camera.target = float3(x,0,0)
        capture('pan-%02d' % i)
    for i in range(8):
        m.scene.camera.position = float3(.12,3-.015*(i+1),0)
        capture('dolly-%02d' % i)
    for i in range(8):
        m.scene.camera.target = float3(.12+.01*(i+1),0,0)
        capture('rotate-%02d' % i)
    m.scene.camera.position = float3(-.4,3,0); m.scene.camera.target = float3(-.4,0,0)
    capture('disocclusion')
    accumulation.enabled = False; capture('disabled')
    accumulation.enabled = True; capture('reenabled')
    p.set_properties({'finalGatherMode': 'Traditional'}); capture('traditional')
    p.set_properties({'finalGatherMode': 'ScreenProbeGather'}); capture('sp-return')
    p.set_properties({'enableGI': False}); capture('gi-off')
    p.set_properties({'enableGI': True}); capture('gi-on')
    p.set_properties({'screenProbeAdaptiveAllocationFraction': 3.}); capture('epoch-reset')
    m.resizeFrameBuffer(161,119); capture('resize')
    (OUT / 'complete.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
except BaseException:
    (OUT / 'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    exit(1)
    raise
else: exit(0)
