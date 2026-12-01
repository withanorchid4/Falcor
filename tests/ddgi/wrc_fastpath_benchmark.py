"""Matched WRC scheduling/diagnostics A/B; launches through Mogwai --script."""
from falcor import *
from pathlib import Path
import os, json, runpy, traceback
ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ['WRC_FAST_OUTPUT'])
CFG = json.loads(os.environ['WRC_FAST_CASE'])
def frames(n):
    for _ in range(n): renderFrame()
def dump(n, x): (OUT / n).write_text(json.dumps(x, indent=2), encoding='utf-8')
try:
    factory = runpy.run_path(str(ROOT / 'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
    factory.__globals__.pop('DDGIAccumulated', None)
    g = factory('half')
    scene = CFG.get('scene', 'sponza')
    runpy.run_path(str(ROOT / 'scripts/scenes' / ('sponza_rtxgi.py' if scene == 'sponza' else 'emerald_rtxgi.py')))['configure_graph'](g)
    p = g.getPass('DDGI')
    p.set_properties({'useWRC':True, 'wrcFastPath':CFG['fast'], 'wrcPersistentCache':CFG.get('persistent',False),
                      'wrcMaxAge':0, 'wrcGroupByMaterial':False, 'wrcScreenCache':True,
                      'gatherSpecular':False, 'showWrcCells':False,
                      'batchProbeUpdates':CFG.get('batch',False), 'probesPerFrame':256, 'wrapProbeBatches':True})
    g.updatePass('Visibility', {'adjustShadingNormals':True})
    g.updatePass('Accumulate', {'enabled':True,'autoReset':False,'precisionMode':'SingleCompensated'})
    m.addGraph(g); m.setActiveGraph(g)
    m.loadScene(str(ROOT / 'scripts/scenes' / ('SponzaLambert.pyscene' if scene == 'sponza' else 'EmeraldSquareLambert.pyscene')))
    m.clock.pause(); m.scene.animated=False
    frames(CFG.get('warmup',256))
    m.profiler.enabled=True; frames(8); m.profiler.start_capture()
    frames(CFG.get('timing',256)); dump('timing.json',m.profiler.end_capture()); m.profiler.enabled=False
    stats = dict(p.stats)
    assert stats['finite'] and stats['wrcNonFiniteResults'] == 0, stats
    assert stats['wrcDiagnosticCountersValid'] == (not CFG['fast']), stats
    if not CFG['fast']:
        assert stats['wrcServedRays'] + stats['wrcFallbackRays'] == stats['wrcValidRays'], stats
        assert stats['wrcShadedEntries'] + stats['wrcTemporalReusedEntries'] == stats['wrcOccupiedEntries'], stats
    result={'case':CFG,'properties':dict(p.properties),'stats':stats}
    if CFG.get('quality',False):
        g.markOutput('Accumulate.output'); g.getPass('Accumulate').reset(); frames(CFG.get('qualityFrames',512))
        m.frameCapture.outputDir=str(OUT); m.frameCapture.baseFilename='quality'; m.frameCapture.captureAllOutputs=False; m.frameCapture.capture()
    dump('complete.json',result)
except Exception:
    (OUT/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8'); exit(1)
exit()
