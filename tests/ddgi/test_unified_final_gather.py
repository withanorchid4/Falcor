"""CPU-only B-hit units/policy contracts; no Falcor import or GPU required."""
import math
import random
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'Source/RenderPasses/RTXGIDDGI'
UNIFIED = (SOURCE / 'UnifiedFinalGather.slang').read_text(encoding='utf-8')
SHADER = (SOURCE / 'RTXGIDDGI.rt.slang').read_text(encoding='utf-8')


def compose_scalar(kind, value, local, albedo):
    # Execute the actual shader adapter expressions lane-wise. No GPU/material
    # mocking: these expressions contain only float3 componentwise arithmetic.
    body = UNIFIED.split('float3 fgComposeRadiance(', 1)[1].split('\n}', 1)[0]
    expressions = re.findall(r'return ([^;]+);', body)
    expression = expressions[kind].replace('cached.value', 'value').replace('M_PI', 'pi')
    return eval(expression, {'__builtins__': {}}, dict(value=value, local=local, albedo=albedo, pi=math.pi))


class UnifiedFinalGatherContract(unittest.TestCase):
    def test_adapter_matches_original_backend_math(self):
        rng = random.Random(9124)
        for _ in range(1000):
            value, local, albedo = rng.random()*100, rng.random()*20, rng.random()
            self.assertEqual(compose_scalar(0, value, local, albedo), value)
            self.assertEqual(compose_scalar(1, value, local, albedo), local + albedo*value/math.pi)
            self.assertEqual(compose_scalar(2, value, local, albedo), local + albedo*value)
        # Outgoing black is valid, not a signal to shade local or multiply albedo.
        self.assertEqual(compose_scalar(0, 0., 17., .25), 0.)
        # Irradiance and incident indirect retain emission/direct local exactly once.
        self.assertEqual(compose_scalar(1, 0., 17., .25), 17.)
        self.assertEqual(compose_scalar(2, 0., 17., .25), 17.)

    def test_validity_is_acceptance_not_energy(self):
        constructor = UNIFIED.split('FinalGatherCacheResult fgCacheValue(', 1)[1].split('\n}', 1)[0]
        self.assertIn('result.valid = true;', constructor)
        self.assertNotIn('isfinite', constructor)
        consumer = UNIFIED.split('float3 commonCacheConsume(', 1)[1].split('// Returns B', 1)[0]
        self.assertIn('if (cached.valid) return finiteRadiance(cached.value, 0u);', consumer)
        self.assertEqual(consumer.count('kjCacheLocal(sd, sg)'), 1)
        self.assertLess(consumer.index('commonCacheLookup('), consumer.index('kjCacheLocal('))
        self.assertIn('return local;', consumer)  # Miss keeps native local sanitization.

    def test_ddgi_and_optional_cache_policies(self):
        self.assertIn('evaluateDirect(sd, material, false, sg)', UNIFIED)
        self.assertIn('incidentDirection, volume), kFgDiffuseIrradiance)', UNIFIED)
        self.assertNotIn('float3(0.9f)', UNIFIED)  # Probe-training cap is not B-hit math.
        self.assertIn('if (screenCacheLookup(sd, radiance))', UNIFIED)
        self.assertIn('if (!cached && wrcLookup(', UNIFIED)
        self.assertIn('if (sd.mtl.isEmissive())', UNIFIED)
        self.assertIn('InterlockedAdd(gFgCacheCounters[cacheSource], 1u);', UNIFIED)
        self.assertNotIn('TraceRay(', UNIFIED)
        self.assertNotIn('#include', UNIFIED)
        self.assertIn('#include "UnifiedFinalGather.slang"', SHADER)
        self.assertIn('UnifiedFinalGather.slang', (SOURCE / 'CMakeLists.txt').read_text())

    def test_camera_sampling_miss_and_native_amd_stay_outside_adapter(self):
        gather = SHADER.split('float3 gatherReflection(', 1)[1].split('// Common primary direct-specular', 1)[0]
        self.assertEqual(gather.count('source.sample('), 1)
        self.assertEqual(gather.count('TraceRay('), 1)
        self.assertIn('radiance = evaluateProbeMiss(sample.wo);', gather)
        self.assertIn('return finiteRadiance(sample.weight * radiance, 3u);', gather)
        self.assertIn('#if AMD_GI12_NATIVE_GATHER', SHADER)
        self.assertNotIn('AMD_GI12_NATIVE_GATHER', UNIFIED)


if __name__ == '__main__':
    unittest.main()
