"""GPU-only four-interactive-entry regression; no PT or performance claims.
Set SCREEN_PROBE_SMOKE_OUTPUT to a fresh directory. Run the CPU checker afterward.
"""
import json
import os
from pathlib import Path
import runpy
import traceback

root = Path(__file__).resolve().parents[2]
out = Path(os.environ['SCREEN_PROBE_SMOKE_OUTPUT'])
out.mkdir(parents=True, exist_ok=False)
helpers = runpy.run_path(str(root / 'tests/ddgi/four_gi_scene_benchmark.py'), run_name='screen_probe_helpers')


class NoRegister:
    def addGraph(self, graph):
        pass


records = []
try:
    for backend in ('RTXGIDDGI', 'LumenWorldCache', 'SHaRC', 'Kajiya'):
        for enabled in (True, False):
            m.resizeFrameBuffer(321, 181)
            g = runpy.run_path(str(root / 'scripts' / (backend + '.py')),
                              init_globals={'m': NoRegister()})[backend]
            name = 'DDGI' if backend == 'RTXGIDDGI' else 'WorldCache'
            # AccumulatePass has no setProperties override. updatePass recreates it;
            # merge ALL factory properties once before running, retaining both keys.
            settings = dict(g.getPass('Accumulate').properties)
            settings.update(enabled=enabled, autoReset=False, maxFrameCount=1)
            g.updatePass('Accumulate', settings)
            accumulation = g.getPass('Accumulate')  # Never replace/reset it during transitions.
            for output in (name + '.color', 'Reconstruct.color', 'Accumulate.output'):
                g.markOutput(output)
            m.addGraph(g)
            m.setActiveGraph(g)
            m.loadScene(str(root / 'scripts/scenes/SponzaLambert.pyscene'))
            helpers['configure_scene'](m, {'sun_override': 'Atrium Sun'})
            sun = m.scene.getLight('Atrium Sun')
            sun.active = True
            sun.intensity = helpers['float3'](50.)
            m.scene.getLight('Atrium Point').active = False
            p = g.getPass(name)
            preference_keys = ('finalGather', 'halfResolutionGather', 'restirGather',
                               'useRTXDI', 'useWRC', 'commonCacheGather',
                               'gatherDiffuse', 'gatherSpecular')
            original = {key: dict(p.properties)[key] for key in preference_keys}
            stages = []

            def capture(stage, frames=1, dimensions=(321, 181)):
                before = accumulation.accumulatedFrameCount
                for _ in range(frames):
                    renderFrame()
                m.frameCapture.outputDir = str(out)
                m.frameCapture.baseFilename = backend + ('-on-' if enabled else '-off-') + stage
                m.frameCapture.captureAllOutputs = False
                m.frameCapture.capture()
                stages.append({'stage': stage, 'frames': frames, 'dimensions': list(dimensions),
                               'properties': dict(p.properties), 'stats': dict(p.stats),
                               'accumulationProperties': dict(accumulation.properties),
                               'accumulatedFrameCountBefore': before,
                               'accumulatedFrameCount': accumulation.accumulatedFrameCount})
                (out / 'progress.json').write_text(json.dumps(
                    {'backend': backend, 'enabled': enabled, 'stages': stages}, indent=2), encoding='utf-8')

            capture('traditional', frames=2)  # Hit maxFrameCount/Stop before switching.
            p.set_properties({'finalGatherMode': 'ScreenProbeGather'})
            capture('sp-first')  # FIRST rendered frame, not a later converged capture.
            p.set_properties({'finalGatherMode': 'KajiyaRTDGI'})
            capture('rtdgi')
            p.set_properties({'finalGatherMode': 'ScreenProbeGather'})
            capture('sp-return')
            p.set_properties({'finalGatherMode': 'Traditional'})
            capture('restored')
            p.set_properties({'finalGatherMode': 'ScreenProbeGather'})
            capture('sp-again')
            p.set_properties({'enableGI': False})
            capture('sp-gi-off')
            p.set_properties({'enableGI': True})
            capture('sp-gi-on')
            m.resizeFrameBuffer(319, 179)
            capture('sp-resize', dimensions=(319, 179))
            p.set_properties({'finalGatherMode': 'Traditional'})
            capture('final-restored', dimensions=(319, 179))
            records.append({'backend': backend, 'enabled': enabled, 'originalPreferences': original,
                            'stages': stages})
            m.removeGraph(g)
    (out / 'complete.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
except BaseException:
    (out / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
    exit(1)
    raise
else:
    exit(0)
