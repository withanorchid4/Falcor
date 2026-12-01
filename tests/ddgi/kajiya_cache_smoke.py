"""Native-cache/common-FG GPU smoke; no PT or timing claims.

The pure validation/exit helpers are also exercised by test_kajiya_native.py.
"""
from pathlib import Path
import json
import math
import os
import runpy
import sys
import traceback


def validate_stats(stats, updates, populated=False):
    # Deliberately indexed: missing telemetry is a test failure, never a zero.
    assert stats['kajiya'] is True, stats
    assert stats['kajiyaDiagnosticsEnabled'] is True, stats
    assert stats['kajiyaUpdates'] == updates, stats
    assert stats['updatedFrames'] == updates, stats
    assert stats['kajiyaNonFinite'] == 0, stats
    assert stats['kajiyaAllocationFailures'] == 0, stats
    assert stats['finite'] is True and stats['nonFiniteTexels'] == 0, stats
    assert math.isfinite(stats['irradianceMax']), stats
    for key in ('rejectedMaterialSamples', 'rejectedDirectSamples',
                'rejectedHistorySamples', 'rejectedRaySamples'):
        assert stats[key] == 0, (key, stats)
    for key in ('kajiyaAllocated', 'kajiyaTracingActive', 'kajiyaReadySummed',
                'kajiyaAccessibilityRays', 'kajiyaValidationRays', 'kajiyaFreshRays',
                'kajiyaQueries', 'kajiyaHits'):
        assert math.isfinite(stats[key]) and stats[key] >= 0, (key, stats)
        if populated:
            assert stats[key] > 0, (key, stats)
    assert stats['kajiyaAllocated'] <= stats['kajiyaCapacity'], stats
    assert stats['kajiyaHits'] <= stats['kajiyaQueries'], stats


def run_checked(action, output, exit_fn):
    try:
        action()
    except BaseException:
        (output / 'failure.txt').write_text(traceback.format_exc())
        exit_fn(1)  # Falcor exit(errorCode), NOT Python's interactive exit().
        raise       # Preserve failure even if the supplied exit function returns.
    else:
        exit_fn(0)


def smoke(m, render_frame, output):
    from falcor import float3
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / 'scripts'))
    factory = runpy.run_path(str(root / 'scripts/CacheNativeComparison.py'))['render_graph_CacheNativeComparison']
    g = factory('kajiya')
    g.getPass('WorldCache').set_properties({'kajiyaDiagnostics': True})
    g.markOutput('Accumulate.output')
    g.updatePass('Accumulate', {'enabled': True, 'autoReset': False, 'precisionMode': 'SingleCompensated'})
    m.addGraph(g)
    m.setActiveGraph(g)
    m.loadScene(str(root / 'scripts/scenes/SponzaLambert.pyscene'))
    m.clock.pause()
    m.scene.animated = False
    m.scene.getLight('Atrium Point').active = False
    m.scene.getLight('Atrium Sun').active = True
    m.scene.getLight('Atrium Sun').intensity = float3(50.)
    m.frameCapture.outputDir = str(output)
    m.frameCapture.captureAllOutputs = False
    records = []

    def record(stage, updates, populated=False, capture=False):
        stats = dict(g.getPass('WorldCache').stats)
        records.append({'stage': stage, 'stats': stats})
        (output / 'progress.json').write_text(json.dumps(records, indent=2))
        validate_stats(stats, updates, populated)
        if capture:
            m.frameCapture.baseFilename = stage
            m.frameCapture.capture()
        return stats

    for frame in range(1, 129):
        render_frame()
        if frame in (1, 2, 16, 64, 128):
            record('warmup-' + str(frame), frame, populated=frame >= 16, capture=frame == 128)

    # Rotation reveals new surfaces without moving clipmap origins. A paused
    # consumer must neither allocate these cells nor revive/modify old entries.
    g.getPass('WorldCache').set_properties({'updateEnabled': False})
    before = record('pause-before', 128)
    camera = m.scene.camera
    target = camera.target
    saved_target = float3(target.x, target.y, target.z)
    p = camera.position
    xyz = (float(p.x), float(p.y), float(p.z))
    camera.target = float3(2 * xyz[0] - target.x, target.y, 2 * xyz[2] - target.z)
    for _ in range(16):
        render_frame()
    rotated = record('pause-rotation', 128, capture=True)
    assert rotated['kajiyaAllocated'] == before['kajiyaAllocated'], (before, rotated)
    assert rotated['kajiyaTracingActive'] == before['kajiyaTracingActive'], (before, rotated)
    camera.target = saved_target

    # Translation is separate: documented clipmap scrolling remains enabled
    # while paused and may release off-grid entries, but cannot allocate more.
    camera.position = float3(xyz[0] + .25, xyz[1], xyz[2])
    for _ in range(16):
        render_frame()
    scrolled = record('pause-camera-scroll', 128, capture=True)
    assert scrolled['kajiyaAllocated'] <= rotated['kajiyaAllocated'], (rotated, scrolled)

    # Reset while paused exposes actual reset counters, before any update can
    # repopulate them (screen queries are still allowed and observational).
    g.getPass('WorldCache').reset()
    render_frame()
    reset = record('reset-paused', 0, capture=True)
    for key in ('kajiyaAllocated', 'kajiyaTracingActive', 'kajiyaReadySummed',
                'kajiyaAccessibilityRays', 'kajiyaValidationRays', 'kajiyaFreshRays', 'kajiyaHits'):
        assert reset[key] == 0, (key, reset)
    g.getPass('WorldCache').set_properties({'updateEnabled': True})
    for frame in range(1, 17):
        render_frame()
        if frame in (1, 2, 16):
            record('reset-resume-' + str(frame), frame, populated=frame == 16, capture=frame == 16)
    (output / 'complete.json').write_text(json.dumps(records, indent=2))


# Mogwai executes scripts in a custom context, not necessarily __main__.
if 'm' in globals():
    from falcor import exit as falcor_exit
    output = Path(os.environ['KAJIYA_SMOKE_OUTPUT'])
    output.mkdir(parents=True, exist_ok=False)
    run_checked(lambda: smoke(m, renderFrame, output), output, falcor_exit)
