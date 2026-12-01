"""Separate opt-in GPU transport fixture; not run by CPU tests or strict smoke.
Run in Mogwai with KAJIYA_TRANSPORT_OUTPUT pointing at a NEW output directory.
Makes Cornell's red wall emissive as a fixture; no PT. Exercises runtime USE_EMISSIVE_LIGHTS
on/off recompilation, inactive emitter, positive/finite actual indirect images.
This is only a positive/finite toggle smoke, NOT one-owner energy validation.
Does NOT prove thin-plane normal maps/black-texture membership: those need a
purpose-built geometry/texture fixture in addition to the CPU/source contracts.
"""
from pathlib import Path
import json
import os
import runpy
import sys


def validate(m, render_frame, output):
    from falcor import float3
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / 'scripts'))
    factory = runpy.run_path(str(root / 'scripts/CacheNativeComparison.py'))['render_graph_CacheNativeComparison']
    helpers = runpy.run_path(str(root / 'tests/ddgi/kajiya_cache_smoke.py'))
    read_exr = runpy.run_path(str(root / 'tests/probe_gi/check_results.py'))['read_exr']
    g = factory('kajiya')
    p = g.getPass('WorldCache')
    p.set_properties({'kajiyaDiagnostics': True})
    g.markOutput('WorldCache.indirect')
    m.addGraph(g)
    m.setActiveGraph(g)
    m.loadScene(str(root / 'tests/ddgi/kajiya_emissive_fixture.pyscene'))
    m.clock.pause()
    m.scene.animated = False
    settings = m.scene.renderSettings
    settings.useAnalyticLights = False
    settings.useEnvLight = False
    m.scene.renderSettings = settings
    # RTXGI Cornell has only white/red/green; no ceiling emitter named Light.
    light = m.scene.getMaterial('red')
    assert light is not None, 'Cornell red wall material missing'
    light.emissiveColor = float3(4.)
    original = 1.
    light.emissiveFactor = original
    m.frameCapture.outputDir = str(output)
    m.frameCapture.captureAllOutputs = False
    records = []
    for tag, nee, factor in (('active-on', True, original),
                             ('active-off', False, original),
                             ('inactive-on', True, 0.),
                             ('restored-on', True, original)):
        light.emissiveFactor = factor
        settings.useEmissiveLights = nee
        m.scene.renderSettings = settings
        p.reset()
        for _ in range(128):
            render_frame()
        stats = dict(p.stats)
        helpers['validate_stats'](stats, 128, populated=factor > 0)
        m.frameCapture.baseFilename = tag
        m.frameCapture.capture()
        images = list(output.glob(tag + '.WorldCache.indirect.*.exr'))
        assert len(images) == 1, (tag, images)
        _, _, pixels = read_exr(images[0])  # requires every RGB pixel finite
        assert min(pixels) >= -1e-6, (tag, min(pixels))
        mean = sum(pixels) / len(pixels)
        if factor > 0:
            assert mean > 0, (tag, mean)
        else:
            assert max(map(abs, pixels)) < 1e-6, (tag, max(map(abs, pixels)))
        records.append(dict(stage=tag, emissiveNEE=nee, emissionFactor=factor,
                            indirectMean=mean, stats=stats))
        (output / 'progress.json').write_text(json.dumps(records, indent=2))
    (output / 'complete.json').write_text(json.dumps(records, indent=2))


if 'm' in globals():
    from falcor import exit as falcor_exit
    root = Path(__file__).resolve().parents[2]
    output = Path(os.environ['KAJIYA_TRANSPORT_OUTPUT'])
    output.mkdir(parents=True, exist_ok=False)
    checked = runpy.run_path(str(root / 'tests/ddgi/kajiya_cache_smoke.py'))['run_checked']
    checked(lambda: validate(m, renderFrame, output), output, falcor_exit)
