"""GPU-only four-backend interactive-graph mode switching. Coordinator launches this."""
from pathlib import Path
import os, runpy, json, traceback
R = Path(__file__).resolve().parents[2]
out = Path(os.environ['FG_MODE_SMOKE_OUTPUT'])
out.mkdir(parents=True, exist_ok=False)
helpers = runpy.run_path(str(R / 'tests/ddgi/four_gi_scene_benchmark.py'), run_name='fg_mode_helpers')
class NoRegister:
    def addGraph(self, graph): pass
records = []
try:
    m.resizeFrameBuffer(320, 180)
    for script, variable, name in (
        ('RTXGIDDGI.py', 'RTXGIDDGI', 'DDGI'),
        ('LumenWorldCache.py', 'LumenWorldCache', 'WorldCache'),
        ('SHaRC.py', 'SHaRC', 'WorldCache'),
        ('Kajiya.py', 'Kajiya', 'WorldCache'),
    ):
        for enabled in (True, False):
            graph = runpy.run_path(str(R / 'scripts' / script), init_globals={'m': NoRegister()})[variable]
            graph.updatePass('Accumulate', {'enabled': enabled, 'autoReset': False,
                'maxFrameCount': 1, 'precisionMode': 'Single',
                'bypassDictionaryKey': name + '.rtdgiFiltered'})
            for output in ('Accumulate.output', name + '.color', 'Reconstruct.color'): graph.markOutput(output)
            m.addGraph(graph); m.setActiveGraph(graph)
            m.loadScene(str(R / 'scripts/scenes/SponzaLambert.pyscene'))
            lighting = helpers['configure_scene'](m, {'sun_override': 'Atrium Sun'})
            p, accumulation = graph.getPass(name), graph.getPass('Accumulate')
            original = dict(p.properties)
            preferences = ('finalGather', 'halfResolutionGather', 'restirGather', 'useRTXDI',
                'useWRC', 'commonCacheGather', 'gatherDiffuse', 'gatherSpecular')
            for bad in ({'finalGatherMode': 'invalid'}, {'finalGatherMode': 'Traditional', 'kajiyaRTDGI': True}):
                try: p.set_properties(bad)
                except Exception: pass
                else: raise AssertionError('invalid mode accepted')
            stages = []
            def capture(stage, frames=3):
                for _ in range(frames): renderFrame()
                assert accumulation.enabled == enabled
                filtered = bool(dict(p.properties)['kajiyaRTDGI'] and dict(p.properties)['enableGI'])
                count = accumulation.accumulatedFrameCount
                assert count == (0 if filtered or not enabled else 1), (stage, count)
                if filtered:
                    assert dict(p.stats)['kajiyaRTDGIStageMask'] == 131071
                    assert dict(p.stats)['kajiyaRTDGIHistoryValid']
                elif not dict(p.properties)['kajiyaRTDGI']:
                    assert dict(p.stats)['kajiyaRTDGIAllocatedTextureBytes'] == 0
                m.frameCapture.outputDir = str(out)
                m.frameCapture.baseFilename = variable + ('-on-' if enabled else '-off-') + stage
                m.frameCapture.captureAllOutputs = False
                m.frameCapture.capture()
                stages.append({'stage': stage, 'accumulatedFrameCount': count,
                    'properties': dict(p.properties), 'stats': dict(p.stats)})
            capture('traditional')
            p.set_properties({'finalGatherMode': 'KajiyaRTDGI'}); capture('rtdgi')
            for key in preferences: assert dict(p.properties)[key] == original[key], key
            # Edit a saved preference while forced RTDGI stays active, then exercise serialization.
            edited = not original['halfResolutionGather']
            expected = {key: original[key] for key in preferences}
            expected['halfResolutionGather'] = edited
            p.set_properties({'halfResolutionGather': edited})
            assert dict(p.properties)['halfResolutionGather'] == edited
            serialized = dict(p.properties)
            assert serialized['finalGatherMode'] == 'KajiyaRTDGI' and serialized['kajiyaRTDGI'] is True
            for key in preferences: assert serialized[key] == expected[key], key
            p.set_properties({'finalGatherMode': 'Traditional'})
            restored = dict(p.properties)
            assert restored['finalGatherMode'] == 'Traditional' and restored['kajiyaRTDGI'] is False
            for key in preferences: assert restored[key] == expected[key], key
            p.set_properties(serialized)
            replayed = dict(p.properties)
            assert replayed['finalGatherMode'] == 'KajiyaRTDGI' and replayed['kajiyaRTDGI'] is True
            for key in preferences: assert replayed[key] == expected[key], key
            p.set_properties({'halfResolutionGather': original['halfResolutionGather']})
            p.set_properties({'enableGI': False}); capture('rtdgi-gi-off', frames=1)
            p.set_properties({'enableGI': True}); capture('rtdgi-gi-on')
            m.resizeFrameBuffer(321, 181); capture('rtdgi-resize')
            p.set_properties({'finalGatherMode': 'Traditional'}); capture('restored', frames=1)
            for key in preferences: assert dict(p.properties)[key] == original[key], key
            p.set_properties({'kajiyaRTDGI': True}); capture('rtdgi-legacy')
            p.set_properties({'kajiyaRTDGI': False}); capture('restored-legacy', frames=1)
            records.append({'backend': variable, 'enabled': enabled, 'lighting': lighting, 'stages': stages})
            m.removeGraph(graph); m.resizeFrameBuffer(320, 180)
    (out / 'complete.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
except BaseException:
    (out / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
    exit(1)
    raise
else:
    exit(0)
