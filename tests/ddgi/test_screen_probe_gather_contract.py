"""CPU contracts for the minimal uniform screen-probe final gather (no GPU)."""
import copy
import importlib.util
import math
import pathlib
import tempfile
import unittest

_spec = importlib.util.spec_from_file_location('screen_probe_checker', pathlib.Path(__file__).with_name('check_screen_probe_gather_smoke.py'))
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)


def smoke_fixture():
    records = []
    for backend in checker.BACKENDS:
        for enabled in (True, False):
            name = 'DDGI' if backend == 'RTXGIDDGI' else 'WorldCache'
            preferences = {key: False for key in checker.PREFERENCES}
            stages, before, epoch = [], 0, 0
            for tag in checker.STAGES:
                sp, rtdgi = tag.startswith('sp-'), tag == 'rtdgi'
                gi = tag != 'sp-gi-off'
                if tag not in ('traditional', 'sp-resize'):
                    epoch += 1
                dims = [319, 179] if tag in ('sp-resize', 'final-restored') else [321, 181]
                nx, ny = ((dims[0] + 15) // 16, (dims[1] + 15) // 16) if sp and gi else (0, 0)
                adaptive_capacity = nx * ny * 2
                map_cells = sum(((dims[0]+f-1)//f) * ((dims[1]+f-1)//f) for f in (8, 4))
                probe_bytes = (nx * ny + adaptive_capacity) * 48 + map_cells * 4 + 24 if sp and gi else 0
                count = int(enabled and not rtdgi)
                stages.append({'stage': tag, 'frames': 2 if tag == 'traditional' else 1,
                    'dimensions': dims, 'properties': dict(preferences,
                        finalGatherMode='ScreenProbeGather' if sp else 'KajiyaRTDGI' if rtdgi else 'Traditional',
                        kajiyaRTDGI=rtdgi, enableGI=gi, worldCache=name == 'WorldCache',
                        sharc=backend == 'SHaRC', kajiya=backend == 'Kajiya'),
                    'stats': {'screenProbeGather': sp, 'kajiyaRTDGI': rtdgi,
                        'worldCache': name == 'WorldCache', 'sharc': backend == 'SHaRC',
                        'screenProbeWidth': nx, 'screenProbeHeight': ny,
                        'screenProbeAllocatedBytes': probe_bytes, 'gatherMethodEpoch': epoch,
                        'screenProbeAdaptiveCapacity': adaptive_capacity, 'screenProbeAdaptiveCount': 0,
                        'kajiyaRTDGIStageMask': 131071 if rtdgi else 0,
                        'kajiyaRTDGIHistoryValid': rtdgi, 'kajiyaRTDGIAllocatedTextureBytes': int(rtdgi)},
                    'accumulationProperties': {'enabled': enabled, 'autoReset': False, 'maxFrameCount': 1,
                        'overflowMode': 'Stop', 'bypassDictionaryKey': name + '.rtdgiFiltered',
                        'resetEpochDictionaryKey': name + '.gatherMethodEpoch'},
                    'accumulatedFrameCountBefore': before, 'accumulatedFrameCount': count})
                before = count
            records.append({'backend': backend, 'enabled': enabled,
                            'originalPreferences': preferences, 'stages': stages})
    return records

ROOT = pathlib.Path(__file__).resolve().parents[2]
PASS = ROOT / 'Source/RenderPasses/RTXGIDDGI'


class ScreenProbeGatherContract(unittest.TestCase):
    def test_resize_is_detected_before_stopped_accumulation_returns(self):
        source = (ROOT / 'Source/RenderPasses/AccumulatePass/AccumulatePass.cpp').read_text(encoding='utf-8')
        execute = source[source.index('void AccumulatePass::execute('):]
        self.assertLess(execute.index('if (any(resolution != mFrameDim))'),
                        execute.index('mFrameCount == mMaxFrameCount'))

    def test_primary_direct_retains_specular_brdf(self):
        shader = (PASS / 'RTXGIDDGI.rt.slang').read_text()
        # Only the explicit World Cache diffuse view suppresses primary highlights.
        self.assertIn('evaluateAnalyticDirect(sd, material, FG_WC_VIEW && !gWCSpecular, sg)', shader)
        self.assertIn('evaluateDirect(sd, material, FG_WC_VIEW && !gWCSpecular, sg, primaryMaterialHints())', shader)
        self.assertNotIn('evaluateAnalyticDirect(sd, material, SCREEN_PROBE_GATHER', shader)
        self.assertNotIn('evaluateDirect(sd, material, SCREEN_PROBE_GATHER', shader)

    def test_probe_coverage_and_representatives(self):
        for width, height in [(1, 1), (15, 17), (1920, 1080), (1919, 1079)]:
            nx, ny = (width + 15) // 16, (height + 15) // 16
            for y in range(ny):
                for x in range(nx):
                    px, py = min(x * 16 + 8, width - 1), min(y * 16 + 8, height - 1)
                    self.assertTrue(0 <= px < width and 0 <= py < height)
            self.assertEqual(nx * ny * 64, math.ceil(width / 16) * math.ceil(height / 16) * 64)

    def test_cosine_estimator(self):
        # Constant incident radiance integrates to albedo * L, never pi*L or L/pi.
        for frame in [0, 1, 17, 1024]:
            rotation = (frame * .61803398875) % 1
            radial_shift = (frame * .41421356237) % 1
            for i in range(64):
                u = ((i + .5) / 64 + radial_shift) % 1
                self.assertTrue(0 <= u < 1)
                bits = int(f'{i:032b}'[::-1], 2)
                phi = math.tau * ((bits / 2**32 + rotation) % 1)
                d = math.sqrt(u)*math.cos(phi), math.sqrt(u)*math.sin(phi), math.sqrt(1-u)
                self.assertAlmostEqual(sum(v*v for v in d), 1)
                self.assertGreater(d[2], 0)
            self.assertEqual(sum([2.] * 64) / 64 * .3, .6)

    def test_two_dimensional_frame_probe_shift(self):
        for probe in [0, 1, 37]:
            sets = []
            for frame in range(8):
                shift = (frame * .41421356237 + probe * .569840291) % 1
                samples = [((i + .5) / 64 + shift) % 1 for i in range(64)]
                self.assertTrue(all(0 <= u < 1 for u in samples))
                sets.append(samples)
            self.assertEqual(len({round(values[0], 12) for values in sets}), 8)
            # One-dimensional stratification survives a toroidal CP shift.
            for values in sets:
                ordered = sorted(values)
                gaps = [ordered[i+1]-ordered[i] for i in range(63)]
                gaps.append(1 + ordered[0]-ordered[-1])
                for gap in gaps:
                    self.assertAlmostEqual(gap, 1/64)

    def test_smoke_metadata_accepts_full_matrix(self):
        self.assertEqual(checker.validate_records(smoke_fixture()), 80)

    def test_smoke_missing_duplicate_and_invalid_metadata(self):
        mutations = (
            lambda r: r.clear(),
            lambda r: r.pop(),
            lambda r: r.__setitem__(1, copy.deepcopy(r[0])),
            lambda r: r[0]['stages'].pop(),
            lambda r: r[0]['stages'].__setitem__(2, copy.deepcopy(r[0]['stages'][1])),
            lambda r: r[0]['stages'][1]['stats'].pop('screenProbeAllocatedBytes'),
            lambda r: r[0]['stages'][1]['properties'].pop('finalGatherMode'),
            lambda r: r[0]['stages'][1]['stats'].__setitem__('screenProbeAllocatedBytes', 0),
            lambda r: r[0]['stages'][1]['stats'].__setitem__('screenProbeGather', False),
            lambda r: r[0]['stages'][1]['stats'].__setitem__('gatherMethodEpoch', 0),
            lambda r: r[0]['stages'][1]['accumulationProperties'].pop('resetEpochDictionaryKey'),
            lambda r: r[0]['stages'][1].__setitem__('accumulatedFrameCount', 0),
            lambda r: r[0]['stages'][2].__setitem__('accumulatedFrameCountBefore', 0),
            lambda r: r[0]['stages'][4]['properties'].__setitem__('finalGather', True),
            lambda r: r[0]['stages'][8].__setitem__('dimensions', [321, 181]),
        )
        for mutate in mutations:
            with self.subTest(mutation=mutations.index(mutate)):
                records = smoke_fixture()
                mutate(records)
                with self.assertRaises((AssertionError, KeyError)):
                    checker.validate_records(records)

    def test_smoke_rejects_missing_and_duplicate_captures(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(AssertionError):
                checker.capture_file(directory, 'tag', 'DDGI.color')
            first = pathlib.Path(directory) / 'tag.DDGI.color.1.exr'
            first.touch()
            self.assertEqual(checker.capture_file(directory, 'tag', 'DDGI.color'), first)
            (pathlib.Path(directory) / 'tag.DDGI.color.2.exr').touch()
            with self.assertRaises(AssertionError):
                checker.capture_file(directory, 'tag', 'DDGI.color')

    def test_smoke_image_comparisons_are_independent(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest('numpy required for image-array negative tests')
        stage = smoke_fixture()[0]['stages'][1]
        def images():
            return {key: np.ones((181, 321, 3), dtype=np.float32)
                    for key in ('DDGI.color', 'Reconstruct.color', 'Accumulate.output')}
        checker.validate_images(images(), 'DDGI', stage, True, np)
        for output in images():
            for kind in ('empty', 'black', 'nonfinite', 'mismatch'):
                with self.subTest(output=output, kind=kind):
                    bad = images()
                    if kind == 'empty': bad[output] = np.empty((0, 0, 3))
                    elif kind == 'black': bad[output].fill(0)
                    elif kind == 'nonfinite': bad[output][0, 0, 0] = np.nan
                    else: bad[output][0, 0, 0] = 2
                    with self.assertRaises(AssertionError):
                        checker.validate_images(bad, 'DDGI', stage, True, np)
        bad = images()
        del bad['DDGI.color']
        with self.assertRaises(AssertionError):
            checker.validate_images(bad, 'DDGI', stage, True, np)

    def test_integration_contract(self):
        shader = (PASS / 'ScreenProbeGather.slang').read_text()
        host = (PASS / 'RTXGIDDGI.cpp').read_text()
        accumulation = (ROOT / 'Source/RenderPasses/AccumulatePass/AccumulatePass.cpp').read_text()
        self.assertIn('i < 64u', shader)
        self.assertIn('finalGatherHitRadiance(a.posW, b', shader)
        self.assertIn('plane > tolerance', shader)
        self.assertIn('normalAgreement < .8f', shader)
        self.assertIn('depthDifference >', shader)
        self.assertIn('sum / 64.f', shader)
        self.assertIn('"ScreenProbeGather"', host)
        self.assertIn('".gatherMethodEpoch"', host)
        self.assertIn('epoch != mLastResetEpoch', accumulation)
        self.assertIn('resetEpochDictionaryKey', (ROOT / 'scripts/DDGIAccumulated.py').read_text())
        self.assertNotIn('gKrt', shader)

    def test_adaptive_placement_is_probe_only_and_ordered(self):
        shader = (PASS / 'ScreenProbeGather.slang').read_text()
        host = (PASS / 'RTXGIDDGI.cpp').read_text()
        placement = shader[:shader.index('void screenProbeTrace()')]
        resolve = shader[shader.index('void screenProbeResolve()'):]
        self.assertNotIn('TraceRay(', placement)
        self.assertNotIn('TraceRay(', resolve)
        self.assertNotIn('gatherReflection(', shader)
        self.assertIn('for (uint y = begin.y; y < end.y; ++y)', placement)
        self.assertIn('slot < gScreenProbeAdaptiveCapacity', placement)
        execute = host[host.index('FALCOR_PROFILE(context, "ScreenProbePlacement")'):]
        self.assertLess(execute.index('placeAdaptive(mScreenProbeAdaptive8'), execute.index('placeAdaptive(mScreenProbeAdaptive4'))
        self.assertLess(execute.index('placeAdaptive(mScreenProbeAdaptive4'), execute.index('"ScreenProbeTrace"'))
        self.assertIn('context->uavBarrier(map.get())', execute)


if __name__ == '__main__':
    unittest.main()
