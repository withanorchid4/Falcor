"""Measure Sponza coverage at three bounded adaptive budgets, without PT.

Set SCREEN_PROBE_COVERAGE_OUTPUT to a new directory. Assertions check coverage,
including actual allocation at the 4-pixel level, not radiometric accuracy.
"""
from pathlib import Path
import json
import os
import runpy
import traceback
from falcor import *

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ['SCREEN_PROBE_COVERAGE_OUTPUT'])
OUT.mkdir(parents=True, exist_ok=False)
records = []
try:
    m.resizeFrameBuffer(321, 181)
    g = runpy.run_path(str(ROOT / 'scripts/RTXGIDDGI.py'))['RTXGIDDGI']
    for channel in ('indirect', 'diffuseReflectance'):
        g.markOutput('DDGI.' + channel)
    m.addGraph(g)
    m.setActiveGraph(g)
    m.loadScene(str(ROOT / 'scripts/scenes/SponzaLambert.pyscene'))
    helpers = runpy.run_path(str(ROOT / 'tests/ddgi/four_gi_scene_benchmark.py'), run_name='coverage_helpers')
    helpers['configure_scene'](m, {'sun_override': 'Atrium Sun'})
    m.scene.getLight('Atrium Sun').intensity = float3(50)
    m.scene.getLight('Atrium Point').active = False
    p = g.getPass('DDGI')
    p.set_properties({'finalGatherMode': 'ScreenProbeGather'})
    for fraction in (0., 2., 8.):
        p.set_properties({'screenProbeAdaptiveAllocationFraction': fraction})
        renderFrame()
        m.frameCapture.outputDir = str(OUT)
        m.frameCapture.baseFilename = 'budget-' + str(int(fraction))
        m.frameCapture.captureAllOutputs = False
        m.frameCapture.capture()
        records.append({'fraction': fraction, 'stats': dict(p.stats)})
    (OUT / 'coverage.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
    uniform, default, fine = [r['stats'] for r in records]
    assert uniform['screenProbeAdaptiveCount'] == 0
    assert default['screenProbeUnsupportedPixels'] < uniform['screenProbeUnsupportedPixels']
    assert fine['screenProbeAdaptive4Count'] > 0, '4-pixel refinement was not exercised'
    assert fine['screenProbeUnsupportedPixels'] < default['screenProbeUnsupportedPixels']
    for stats in (uniform, default, fine):
        assert stats['screenProbeAdaptive8Count'] + stats['screenProbeAdaptive4Count'] == stats['screenProbeAdaptiveCount']
        assert stats['screenProbeAdaptiveCount'] <= stats['screenProbeAdaptiveCapacity']
    (OUT / 'complete.txt').write_text('coverage assertions passed', encoding='utf-8')
except BaseException:
    (OUT / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
    exit(1)
    raise
else:
    exit(0)
