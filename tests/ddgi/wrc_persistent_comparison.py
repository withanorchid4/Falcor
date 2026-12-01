"""Mogwai worker: stable WRC entries, lifetime/invalidation checks and matched A/B."""
from falcor import *
from pathlib import Path
import json
import os
import runpy
import traceback

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ['WRC_PERSISTENT_OUTPUT'])
CFG = json.loads(os.environ['WRC_PERSISTENT_CASE'])
records = {'case': CFG, 'checks': []}


def frames(count):
    for _ in range(count):
        renderFrame()


def dump(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2), encoding='utf-8')


def progress(stage):
    dump('progress.json', {'stage': stage})


def checked_stats(p):
    s = dict(p.stats)
    assert s['finite'] and s['wrcNonFiniteResults'] == 0, s
    assert s['wrcServedRays'] + s['wrcFallbackRays'] == s['wrcValidRays'], s
    assert s['wrcShadedEntries'] + s['wrcTemporalReusedEntries'] == s['wrcOccupiedEntries'], s
    assert s['wrcResidentEntries'] <= p.properties['wrcTableSize'], s
    assert s['wrcActiveEntries'] == (s['wrcShadedEntries'] if s['wrcPersistentCache'] else s['wrcOccupiedEntries']), s
    assert s['wrcProbeLimitFailures'] <= s['wrcFallbackRays'], s
    assert s['wrcProbeSteps'] <= s['wrcValidRays'] * p.properties['wrcProbeLimit'] * (2 if s['wrcPersistentCache'] else 1), s
    assert s['wrcServedRays'] >= s['wrcOccupiedEntries'], s
    for key, value in s.items():
        if key.startswith('rejected'):
            assert value == 0, (key, value)
    return s


def capture(tag):
    m.frameCapture.outputDir = str(OUT)
    m.frameCapture.baseFilename = tag
    m.frameCapture.captureAllOutputs = False
    m.frameCapture.capture()


try:
    progress('setup')
    factory = runpy.run_path(str(ROOT / 'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
    factory.__globals__.pop('DDGIAccumulated', None)
    g = factory('half')
    p = g.getPass('DDGI')
    scene = CFG.get('scene', 'sponza')
    runpy.run_path(str(ROOT / 'scripts/scenes' / ('sponza_rtxgi.py' if scene == 'sponza' else 'emerald_rtxgi.py')))['configure_graph'](g)
    settings = {'useWRC': True, 'wrcPersistentCache': CFG.get('persistent', False),
                'wrcPersistentMaxAge': CFG.get('age', 8), 'wrcMaxAge': 0,
                'wrcGroupByMaterial': False, 'wrcScreenCache': CFG.get('screen', True),
                'wrcShadeSamples': 1, 'gatherSpecular': False,
                'primaryShadingNormalCorrection': True, 'jitterHalfGather': False,
                'showWrcCells': False, 'rasterProbeUpdate': False, 'multiviewProbeCapture': False}
    if CFG.get('smoke'):
        settings.update(gridCounts=uint3(8, 6, 8))
    p.set_properties(settings)
    g.updatePass('Visibility', {'adjustShadingNormals': True})
    g.updatePass('Accumulate', {'enabled': True, 'autoReset': False, 'precisionMode': 'SingleCompensated'})
    m.addGraph(g)
    m.setActiveGraph(g)
    m.loadScene(str(ROOT / 'scripts/scenes' / ('SponzaLambert.pyscene' if scene == 'sponza' else 'EmeraldSquareLambert.pyscene')))
    m.clock.pause()
    m.scene.animated = False
    progress('warmup')
    frames(CFG.get('warmup', 1024))
    records['initial'] = checked_stats(p)
    records['properties'] = dict(p.properties)
    if CFG.get('smoke'):
        for persistent in (False, True, False, True):
            before = dict(p.stats)
            p.set_properties({'wrcPersistentCache': persistent})
            frames(1)
            first = checked_stats(p)
            assert first['updatedFrames'] == before['updatedFrames'] + 1, (before, first)
            if before['wrcPersistentCache'] != persistent:
                assert first['wrcInvalidations'] > before['wrcInvalidations'], first
                assert first['wrcTemporalReusedEntries'] == 0, first
            frames(16)
            after = checked_stats(p)
            if persistent:
                assert after['wrcTemporalReusedEntries'] > 0 and after['wrcExpiredEntries'] > 0, after
            records['checks'].append({'toggle': persistent, 'stats': after})
        p.set_properties({'wrcPersistentMaxAge': 1})
        frames(4)
        zero = checked_stats(p)
        assert zero['wrcRetainedEntries'] == zero['wrcTemporalReusedEntries'] == 0, zero
        records['checks'].append({'age_one': zero})
        p.set_properties({'wrcPersistentMaxAge': 8, 'wrcTableSize': 64, 'wrcProbeLimit': 16})
        frames(40)
        for i in range(16):
            frames(1)
            s = checked_stats(p)
            assert s['wrcFallbackRays'] > 0, s
        records['checks'].append({'collision_overflow': s})
        p.set_properties({'wrcTableSize': 262144, 'wrcGroupByMaterial': True})
        frames(48)
        records['checks'].append({'grouped': checked_stats(p)})
        p.set_properties({'batchProbeUpdates': True, 'probesPerFrame': 64, 'wrapProbeBatches': True})
        frames(80)
        for _ in range(12):
            frames(1)
            batched = checked_stats(p)
        records['checks'].append({'batched': batched})
        p.set_properties({'batchProbeUpdates': False})
        frames(48)
        before = dict(p.stats)
        m.scene.camera.position += float3(0.3, 0, 0)
        frames(1)
        moved = checked_stats(p)
        assert moved['wrcInvalidations'] == before['wrcInvalidations'], moved
        records['checks'].append({'camera_motion': moved})
        camera_pos, camera_target = m.scene.camera.position, m.scene.camera.target
        m.scene.camera.position += float3(64, 0, 0)
        m.scene.camera.target += float3(64, 0, 0)
        frames(1)
        records['checks'].append({'camera_teleport': checked_stats(p)})
        m.scene.camera.position, m.scene.camera.target = camera_pos, camera_target
        frames(1)
        checked_stats(p)
        before = dict(p.stats)
        sun = m.scene.getLight(1)
        intensity = sun.intensity
        sun.intensity = intensity * 0.5
        frames(1)
        changed = checked_stats(p)
        assert changed['wrcInvalidations'] > before['wrcInvalidations'] and changed['wrcTemporalReusedEntries'] == 0, changed
        sun.intensity = intensity
        frames(1)
        checked_stats(p)
        records['checks'].append({'light_invalidation': changed})
        before = dict(p.stats)
        p.set_properties({'updateEnabled': False, 'wrcPersistentCache': False})
        frames(2)
        frozen = dict(p.stats)
        assert frozen['updatedFrames'] == before['updatedFrames'] and frozen['fgWrcHits'] == 0, frozen
        p.set_properties({'updateEnabled': True})
        frames(1)
        checked_stats(p)
        records['checks'].append({'frozen_toggle': frozen})
        p.set_properties({'wrcPersistentCache': True, 'wrcBypassSharing': True})
        frames(1)
        bypass = checked_stats(p)
        assert bypass['wrcServedRays'] == 0, bypass
        records['checks'].append({'bypass': bypass})
    else:
        progress('timing')
        m.profiler.enabled = True
        frames(8)
        m.profiler.start_capture()
        frames(CFG.get('timing', 512))
        dump('timing.json', m.profiler.end_capture())
        m.profiler.enabled = False
        records['snapshots'] = []
        for _ in range(16):
            frames(1)
            records['snapshots'].append(checked_stats(p))
        if CFG.get('quality', True):
            progress('quality')
            g.markOutput('Accumulate.output')
            g.markOutput('Visibility.normW')
            g.getPass('Accumulate').reset()
            total = CFG.get('qualityFrames', 2048)
            for i in range(1, total + 1):
                renderFrame()
                if i in (total // 2, total):
                    capture(str(i))
            # Single-frame indirect images expose added temporal correlation/noise.
            g.markOutput('DDGI.indirect')
            for i in range(4):
                frames(1)
                capture('raw-' + str(i))
    dump('complete.json', records)
    progress('complete')
except Exception:
    (OUT / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
    progress('failed')
    exit(1)
exit()
