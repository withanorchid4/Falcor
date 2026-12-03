"""CPU-only contracts; no build, renderer or GPU dispatch."""
from pathlib import Path
import importlib.util
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'Source/RenderPasses/RTXGIDDGI'
spec = importlib.util.spec_from_file_location('query_host', Path(__file__).with_name('run_cache_query_replay.py'))
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class QueryReplayContract(unittest.TestCase):
    def test_shared_readonly_lookup(self):
        shader = (SOURCE / 'CacheQueryReplay.cs.slang').read_text(encoding='utf-8')
        self.assertIn('#include "WorldCacheDenseEvaluate.cs.slang"', shader)
        self.assertNotIn('Interlocked', shader)
        self.assertNotIn('RWStructuredBuffer<uint> gKeys', shader)
        self.assertIn('normal=record.guideNormal.xyz', shader)
        self.assertIn('normal=record.faceNormal.xyz', shader)
        self.assertIn('hit=denseLookup(', shader)
        dense = (SOURCE / 'WorldCacheDenseEvaluate.cs.slang').read_text(encoding='utf-8')
        self.assertNotIn('Interlocked', dense)
        for resource in ('gKeys', 'gLighting', 'gSharcHashRead', 'gSharcResolvedRead', 'gKjGridRead', 'gKjReadyRead', 'gKjSHRead'):
            self.assertNotIn('RWStructuredBuffer<uint> ' + resource, dense)

    def test_fresh_native_timers_and_validation(self):
        cpp = (SOURCE / 'CacheQueryReplay.cpp').read_text(encoding='utf-8')
        start = cpp.index('for (uint32_t i = 0; i < repetitions; ++i)')
        self.assertGreater(cpp.index('auto timer = GpuTimer::create(mpDevice);'), start)
        self.assertIn('timer->end(); timer->resolve(); context->submit(true);', cpp)
        self.assertIn('current == checksum', cpp)
        self.assertIn('replayHash(replayRead(records))', cpp)
        for forbidden in ('prepareWorldCache(', 'updateWorldCache(', 'setProperties(', 'mFrame++'):
            self.assertNotIn(forbidden, cpp)

    def test_main_first_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                host.validate_completed_main(root)
            for scene, _ in host.SCENES:
                (root / scene).mkdir()
                (root / scene / 'complete.json').write_text('{}', encoding='utf-8')
            host.validate_completed_main(root)

    def test_common_input_guard(self):
        rows = [{'scene': scene, 'method': method,
                 'result': {'inputChecksum': scene, 'queries': 100, 'validQueries': 80}}
                for scene, _ in host.SCENES for method in host.METHODS]
        host.validate_common_inputs(rows)
        rows[-1]['result']['inputChecksum'] = 'different'
        with self.assertRaises(ValueError):
            host.validate_common_inputs(rows)

    def test_selected_native_budgets_and_no_pt(self):
        driver = Path(__file__).with_name('cache_query_replay.py').read_text(encoding='utf-8')
        for setting in ("'worldCacheDownsample': 8", "'sharcUpdateDownsample': 5", "'kajiyaUpdateStride': 6", "'8192'", "'new_pt_seconds': 0"):
            self.assertIn(setting, driver)
        self.assertIn('before == after', driver)
        self.assertIn('cache.cacheFingerprint', driver)

    def test_normal_fg_conventions(self):
        native = (SOURCE / 'RTXGIDDGI.rt.slang').read_text(encoding='utf-8')
        dense = (SOURCE / 'WorldCacheDenseEvaluate.cs.slang').read_text(encoding='utf-8')
        for convention in ('ShadingFrame::createSafe(properties.guideNormal', 'isValidHemisphereReflection(', 'cross(abs(n.z)', 'sqrt(u.x)', 'computeRayOrigin('):
            self.assertIn(convention, native)
            self.assertIn(convention, dense)
        shader = (SOURCE / 'CacheQueryReplay.cs.slang').read_text(encoding='utf-8')
        self.assertIn('denseHemisphere(a,propertiesA,direction)', shader)
        self.assertIn('ExplicitLodTextureSampler(0.f)', shader)
        self.assertIn('SceneRayQuery<1>', shader)


if __name__ == '__main__':
    unittest.main()
