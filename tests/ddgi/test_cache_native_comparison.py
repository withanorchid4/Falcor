"""CPU source contracts for native training + common screen consumption (no GPU)."""
import hashlib
import re
import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'Source/RenderPasses/RTXGIDDGI'


def source(name):
    return (SOURCE / name).read_text(encoding='utf-8')


class CacheNativeComparisonContract(unittest.TestCase):
    def test_retired_shared_path_framework_not_exposed(self):
        self.assertFalse(list(SOURCE.glob('CacheExperiment*')))
        self.assertNotIn('CacheExperiment', source('CMakeLists.txt'))
        self.assertNotIn('CacheExperiment', source('RTXGIDDGI.cpp'))
        for name in ('CacheExperiment.py', 'CacheExperimentScreen.py'):
            self.assertFalse((ROOT / 'scripts' / name).exists())

    def test_default_true_property_and_shader_wiring(self):
        self.assertIn('bool commonCacheGather = true;', source('RTXGIDDGI.h'))
        cpp = source('RTXGIDDGI.cpp')
        self.assertIn('p["commonCacheGather"] = mOptions.commonCacheGather;', cpp)
        self.assertIn('else if (name == "commonCacheGather") next.commonCacheGather = value;', cpp)
        self.assertIn('addDefine("COMMON_CACHE_GATHER", mOptions.commonCacheGather ? "1" : "0")', cpp)
        for flag in ('sharcCompact', 'sharcLocalOnlyGather', 'cacheIndirectOnly'):
            self.assertIn(f'bool {flag} = false;', source('RTXGIDDGI.h'))
            self.assertIn(f'p["{flag}"] = mOptions.{flag};', cpp)

    def test_one_shared_fallback_and_raw_queries(self):
        shader = source('RTXGIDDGI.rt.slang')
        unified = source('UnifiedFinalGather.slang')
        lookup = unified.split('FinalGatherCacheResult commonCacheLookup(', 1)[1].split('float3 commonCacheConsume(', 1)[0]
        self.assertNotIn('inout SampleGenerator', lookup)
        self.assertNotIn('sampleNext', lookup)
        self.assertNotIn('evaluateAnalyticDirect', lookup)
        self.assertIn('sharcLookup(sharcHit(', lookup)
        self.assertIn('wcLookupValid(', lookup)
        amd = lookup.split('#if AMD_GI12_CACHE', 1)[1].split('#elif KAJIYA_CACHE', 1)[0]
        self.assertEqual(amd.count('return fgCacheMiss();'), 4)
        self.assertIn('HashGridCache_FindCell(query,tile)', amd)
        self.assertIn('query.direction = segment/segmentLength; query.hit_distance = segmentLength;', amd)
        self.assertNotIn('properties.diffuseReflectionAlbedo *', amd)
        kajiya = lookup.split('#elif KAJIYA_CACHE', 1)[1].split('#elif SHARC_CACHE', 1)[0]
        self.assertIn('fgCacheValue(cached, kFgIncidentIndirect)', kajiya)
        self.assertIn('1u, false, rng, cached', kajiya)
        self.assertNotIn('sg', kajiya)
        gather = shader.split('float3 gatherReflection(', 1)[1].split('// Two specialized', 1)[0]
        self.assertEqual(gather.count('TraceRay('), 1)
        self.assertIn('finalGatherHitRadiance(primary.posW, sd, sample.wo, payload.hitT,', gather)
        self.assertIn('return finiteRadiance(sample.weight * radiance, 3u);', gather)
        self.assertIn('if (gWCFilter != 0u)', unified)
        self.assertIn('if (!cacheValid) radiance = float3(0.f);', unified)
        self.assertIn('radiance += wcClampRadiance(', unified)
        self.assertIn('radiance = sharcQueryPath(sd, segmentLength, primaryWeight, sg);', unified)
        sharc = source('SharcTrace.slang')
        self.assertIn('#if SHARC_LOCAL_ONLY_GATHER', sharc)
        self.assertIn('segmentLength > cell * sqrt(3.f) && footprint > cell', sharc)

    def test_indirect_only_preserves_local_light_on_previous_vertices(self):
        cpp = source('RTXGIDDGI.cpp')
        switch = cpp.split('if (next.cacheIndirectOnly !=', 1)[1].split('\n    }', 1)[0]
        for action in ('mWorldCacheReset = true;', 'refreshLighting = true;', '++mGatherMethodEpoch;'):
            self.assertIn(action, switch)
        fg = source('UnifiedFinalGather.slang')
        self.assertIn('commonCacheLocal(sd, sg) + (cached.valid ? cached.value : float3(0.f))', fg)
        wc = source('LumenWorldCache.cs.slang').split('void backprop(', 1)[1]
        self.assertIn('incoming = gWCDirect[next];', wc)
        self.assertIn('incoming += wcLoadLighting(nextEntry)', wc)
        self.assertIn('#if !CACHE_INDIRECT_ONLY\n        sample += wcClampRadiance(gWCDirect[coord]);', wc)
        terminal = source('LumenWorldCacheTrace.slang').split('void traceWorldCacheLastBounce(', 1)[1].split('\n}', 1)[0]
        self.assertIn('value += properties.emission + properties.diffuseReflectionAlbedo', terminal)
        sh = source('SharcTrace.slang').split('void updateSharcCache()', 1)[1]
        self.assertIn('#if SHARC_SEPARATE_EMISSIVE', sh)
        self.assertLess(sh.index('vertex.emissive = direct;'), sh.index('direct = float3(0.f);'))
        self.assertLess(sh.index('direct = float3(0.f);'), sh.index('SharcUpdateHit(params,state,vertex,direct,'))
        sdk = (ROOT / 'external/sharc/include/SharcCommon.h').read_text()
        self.assertIn('sharcRadiance += sharcHitData.emissive;', sdk)

    def test_near_hit_uses_finest_cells_and_excludes_local_light(self):
        host = source('LumenWorldCache.cpp')
        self.assertIn('cell*mOptions.worldCacheNearHitCells', host)
        self.assertIn('2.f*mOptions.worldCacheFirstRadius/float(mOptions.worldCacheResolution)', host)
        wc = source('LumenWorldCache.cs.slang').split('void backprop(', 1)[1]
        self.assertLess(wc.index('gWCIndirectSum[entry]'), wc.index('sample += wcClampRadiance(gWCDirect[coord])'))
        self.assertIn('if ((nextChild & kWCUnready) == 0u) nextEntry = nextChild;', wc)
        fg = source('UnifiedFinalGather.slang').split('float3 commonCacheConsume(', 1)[1]
        lookup, body = fg.split('if (shade)', 1)
        self.assertIn('bool shade = mixed && segmentLength <= gWCMinCell;', lookup)
        self.assertIn('shade = shade || segmentLength <= gWCNearHitDistance;', lookup)
        self.assertIn('if (slot == WC_INVALID)', lookup)
        self.assertIn('return commonCacheLocal(sd, sg);', lookup)
        local, fallback = body.split('\n    }', 1)
        self.assertIn('gWCIndirectLighting[slot]', local)
        self.assertIn('commonCacheLocal(sd, sg) + indirect', local)
        self.assertNotIn('wcLoadLighting', local)
        self.assertIn('wcLoadLighting(slot)', fallback.split('#endif', 1)[0])

    def test_native_update_resolve_sources_frozen(self):
        # WC and SHaRC training now have an opt-in indirect-only branch.
        # Pin both branches; SHaRC resolve and the SDK remain unchanged.
        expected = {
            'LumenWorldCacheTrace.slang': 'ecacf279463d8e95647ffa5b2794a164eaebc8a56b9bd40b6f502a6002706977',
            'LumenWorldCache.cs.slang': 'ad32a4a0083c06948d18f68214555e909b51dc953f2c4138612eb976e8c5f520',
            # Host scale/budget bindings and parameter construction now have explicit
            # opt-in experiment controls, covered by test_common_cache_scale.py.
            # Keep native resolve and update transport byte-frozen below (not SDK edits).
            'SharcCache.cs.slang': '08617e0190a5a8f35dce3f4c76a6f1b2ab4f7579a486d9d5b6e1a7a41bdeeb84',
        }
        for name, digest in expected.items():
            with self.subTest(name=name):
                text = source(name)
                if name == 'LumenWorldCache.cs.slang':
                    # Pin the full shader and the source without the near-hit-only blocks.
                    self.assertEqual(hashlib.sha256(text.encode()).hexdigest(),
                                     '60cf926dfba48b3cad048301c867a003b626015594ba8814a21905484ecd1f43')
                    text = re.sub(r'(?ms)^#if WC_NEAR_HIT\n.*?^#endif\n', '', text)
                self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), digest)
        update = source('SharcTrace.slang').split('[shader("raygeneration")]', 1)[1]
        self.assertEqual(hashlib.sha256(('[shader("raygeneration")]' + update).encode()).hexdigest(),
                         '836b47657af4681efbd326c5744c460eb4c761935448a11ac5cf445b23c4d932')

    def test_graph_factory_runs_native_pass_only(self):
        class Pass:
            def __init__(self, kind, properties):
                self.kind, self.properties = kind, dict(properties)
            def set_properties(self, properties):
                self.properties.update(properties)

        class Graph:
            def __init__(self, name):
                self.passes = {}
            def addPass(self, render_pass, name):
                self.passes[name] = render_pass
            def getPass(self, name):
                return self.passes[name]
            def addEdge(self, *args):
                pass
            def markOutput(self, *args):
                pass

        falcor = types.ModuleType('falcor')
        falcor.RenderGraph, falcor.createPass = Graph, Pass
        with patch.dict(sys.modules, {'falcor': falcor}), patch.object(sys, 'path', [str(ROOT / 'scripts')] + sys.path):
            # Ensure the real existing graph factory runs against the CPU stub.
            with patch.dict(sys.modules):
                sys.modules.pop('DDGIAccumulated', None)
                factory = runpy.run_path(str(ROOT / 'scripts/CacheNativeComparison.py'))['render_graph_CacheNativeComparison']
                for backend in ('wc', 'sharc', 'kajiya'):
                    for compact in (False, True):
                        graph = factory(backend, compact)
                        native = graph.getPass('WorldCache')
                        self.assertEqual(native.kind, 'RTXGIDDGI')
                        p = native.properties
                        for flag in ('worldCache', 'commonCacheGather', 'finalGather', 'halfResolutionGather', 'gatherDiffuse'):
                            self.assertTrue(p[flag])
                        for flag in ('gatherSpecular', 'restirGather', 'useRTXDI', 'useWRC', 'wrcScreenCache', 'worldCacheFilter', 'sharcLocalOnlyGather'):
                            self.assertFalse(p[flag])
                        self.assertEqual(p['sharc'], backend == 'sharc')
                        self.assertEqual(p['kajiya'], backend == 'kajiya')
                        self.assertEqual(p['sharcCompact'], compact)
                        self.assertIn('Reconstruct', graph.passes)
                        self.assertIn('Accumulate', graph.passes)
                        self.assertFalse(any(p.kind == 'CacheExperiment' for p in graph.passes.values()))
                        for key in ('vertices', 'wcVertices', 'screen', 'backend'):
                            self.assertNotIn(key, native.properties)
                with self.assertRaises(ValueError):
                    factory('invalid-backend')


if __name__ == '__main__':
    unittest.main()
