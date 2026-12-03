"""CPU source contracts for native training + common screen consumption (no GPU)."""
import hashlib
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
        for flag in ('sharcCompact', 'sharcLocalOnlyGather'):
            self.assertIn(f'bool {flag} = false;', source('RTXGIDDGI.h'))
            self.assertIn(f'p["{flag}"] = mOptions.{flag};', cpp)

    def test_one_shared_fallback_and_raw_queries(self):
        shader = source('RTXGIDDGI.rt.slang')
        common = shader.split('float3 commonCacheLocal(', 1)[1].split('// One camera-side reflection', 1)[0]
        self.assertEqual(common.count('evaluateAnalyticDirect('), 1)
        self.assertIn('evaluateAnalyticDirect(sd, material, true, sg)', common)
        # WC/SH retain their single shared fallback. Kajiya owns local NEE
        # separately because its cache contains incident indirect, not outgoing L.
        amd = common.split('#if AMD_GI12_CACHE', 1)[1].split('#elif KAJIYA_CACHE', 1)[0]
        kajiya = common.split('#elif KAJIYA_CACHE', 1)[1].split('#elif SHARC_CACHE', 1)[0]
        wc_sh = common.split('#elif SHARC_CACHE', 1)[1]
        self.assertEqual(wc_sh.count('return commonCacheLocal(sd, sg);'), 1)
        self.assertEqual(amd.count('return commonCacheLocal('), 4)
        self.assertIn('HashGridCache_FindCell(query,tile)', amd)
        self.assertIn('query.direction = segment/segmentLength; query.hit_distance = segmentLength;', amd)
        self.assertIn('if (any(properties.emission > 0.f))', amd)
        self.assertNotIn('properties.diffuseReflectionAlbedo *', amd)
        self.assertIn('return commonCacheLocal(sd, sg);', wc_sh)
        self.assertNotIn('kjCacheLocal', wc_sh)
        self.assertEqual(kajiya.count('kjCacheLocal(sd, sg)'), 2)
        self.assertIn('properties.diffuseReflectionAlbedo * cached', kajiya)
        self.assertIn('sharcLookup(sharcHit(', common)
        self.assertIn('wcLookupValid(', common)
        self.assertIn('if (hit) return finiteRadiance(cached, 0u);', common)
        for forbidden in ('wcClampRadiance', 'wcLookupFiltered', 'HashGridGetVoxelSize',
                          'segmentLength', 'primaryWeight', 'TraceRay(', 'sampleNext', 'for ('):
            self.assertNotIn(forbidden, kajiya + wc_sh)
        gather = shader.split('float3 gatherReflection(', 1)[1].split('[shader', 1)[0]
        self.assertEqual(gather.count('TraceRay('), 1)
        self.assertIn('#if COMMON_CACHE_GATHER && (SHARC_CACHE || LUMEN_WORLD_CACHE || KAJIYA_CACHE || AMD_GI12_CACHE)\n'
                      '        radiance = commonCacheConsume(primary.posW, sd, sg);\n#elif SHARC_CACHE', gather)
        # Legacy native WC clamp/filter and SHaRC path remain reachable when off.
        self.assertIn('if (gWCFilter != 0u)', gather)
        self.assertIn('radiance = wcClampRadiance(', gather)
        self.assertIn('radiance = sharcQueryPath(', gather)
        sharc = source('SharcTrace.slang')
        self.assertIn('#if SHARC_LOCAL_ONLY_GATHER', sharc)
        self.assertIn('segmentLength > cell * sqrt(3.f) && footprint > cell', sharc)

    def test_native_update_resolve_sources_frozen(self):
        # Fingerprints of the pre-common-consumer working tree, not git HEAD:
        # preserve the already-present production/WRC changes too.
        expected = {
            'LumenWorldCacheTrace.slang': '99d876302a898fb8e4f22eb4d6d113b3942137bfdaa8f444e64fcb040c543f2a',
            'LumenWorldCache.cs.slang': '2e2b0ce00e40872ffd83cc2f00b589b5b6b781d0933195b96c52dc9e3a73feb0',
            # Host scale/budget bindings and parameter construction now have explicit
            # opt-in experiment controls, covered by test_common_cache_scale.py.
            # Keep native resolve and update transport byte-frozen below (not SDK edits).
            'SharcCache.cs.slang': '08617e0190a5a8f35dce3f4c76a6f1b2ab4f7579a486d9d5b6e1a7a41bdeeb84',
        }
        for name, digest in expected.items():
            with self.subTest(name=name):
                self.assertEqual(hashlib.sha256(source(name).encode()).hexdigest(), digest)
        update = source('SharcTrace.slang').split('[shader("raygeneration")]', 1)[1]
        self.assertEqual(hashlib.sha256(('[shader("raygeneration")]' + update).encode()).hexdigest(),
                         'e25cd2fc4a849a8769201b4099e87a1b0452704d202206ffda44c2ea006a01d3')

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
