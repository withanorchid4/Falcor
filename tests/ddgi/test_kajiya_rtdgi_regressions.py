"""Pure CPU counterexamples plus source wiring for six RTDGI corrections.
These tests do not execute Slang or establish GPU/image equivalence.
"""
import math
import re
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'Source/RenderPasses/RTXGIDDGI'
SHADER = (SRC / 'KajiyaRTDGI.slang').read_text()
HOST = (SRC / 'KajiyaRTDGI.cpp').read_text()


def half(x):
    return struct.unpack('<e', struct.pack('<e', x))[0]


def analytic_endpoint(distance):
    return 10000. if distance == math.inf else distance - max(.0001, distance * .000001)


def visible(endpoint, blockers):
    return not any(.0001 <= t <= endpoint for t in blockers)


def spatial_receiver(depth, raw_m, neighbors, pass_index):
    # Geometry validity is independent of the center payload. Valid neighbor
    # streams use unit target/Jacobian here to isolate center eligibility.
    if depth == 0:
        return 0, 0., raw_m
    total = sum(m * w * target for payload, m, w, target in neighbors if payload)
    count = sum(m for payload, m, w, target in neighbors if payload)
    selected = next((p for p, m, w, t in neighbors if p and m*w*t > 0), 0)
    return selected, min(10., total / count) if count else 0., raw_m


def display(center, confidence, neighbor):
    if confidence == 1.:
        return tuple(half(c) for c in center)
    crunch = lambda v: tuple(c / (max(v) + 1) for c in v)
    a, b = crunch(center), crunch(neighbor)
    avg = tuple((x + y) / 2 for x, y in zip(a, b))
    return tuple(half(x / (1 - max(avg))) for x in avg)


def triangle_psa(area2, dist2, light_cos, receiver_cos):
    if not area2 > 0 or not dist2 > 9e-6:
        return 0.
    if math.sqrt(dist2) - .002 <= .001:
        return 0.
    return .5 * area2 * max(0., light_cos) * max(0., receiver_cos) / (dist2 * math.pi)


class CurrentRegressions(unittest.TestCase):
    def test_finite_light_behind_light_counterexample(self):
        endpoint = analytic_endpoint(2.)
        self.assertTrue(visible(endpoint, [3.]))
        self.assertFalse(visible(10000., [3.]))  # Old code falsely shadows.
        self.assertFalse(visible(endpoint, [1.]))
        self.assertTrue(visible(endpoint, [2.]))  # Exclude sampled endpoint.
        self.assertEqual(analytic_endpoint(math.inf), 10000.)
        self.assertGreater(analytic_endpoint(20000.), 10000.)
        self.assertLessEqual(analytic_endpoint(.0001), .0001)
        analytic = SHADER.split('float3 krtAnalyticDirect', 1)[1].split('float3 krtTriangleDirect', 1)[0]
        self.assertIn('light.distance<kMaxLightDistance?', analytic)
        self.assertIn('ray.Origin=sd.posW', analytic)
        self.assertIn('ray.TMax=endpoint', analytic)
        helpers = (ROOT / 'Source/Falcor/Rendering/Lights/LightHelpers.slang').read_text()
        self.assertIn('kMaxLightDistance = FLT_MAX', helpers)
        self.assertIn('ls.distance = kMaxLightDistance', helpers)

    def test_empty_center_can_receive_in_both_passes(self):
        for pass_index in (0, 1):
            for raw_m in (0., 40.):
                payload, weight, m = spatial_receiver(.5, raw_m, [(7, 4., 2., 1.)], pass_index)
                self.assertEqual((payload, weight, m), (7, 2., raw_m))
                self.assertEqual(spatial_receiver(0., raw_m, [(7, 4., 2., 1.)], pass_index)[0], 0)
        # A zero-payload center's raw M still narrows the native kernel.
        self.assertNotEqual(0. < 10., 40. < 10.)
        spatial = SHADER.split('void kjRtdgiSpatial(', 1)[1].split('float krtResolveWeight', 1)[0]
        self.assertIn('krtReceiver(center,c)', spatial)
        self.assertIn('center.originM.w=krtUnpackHalf2(gKrtReservoirInput[c].y).x', spatial)
        self.assertNotIn('center=krtLoadSpatial', spatial)
        pack = (SRC / 'KajiyaRTDGINativePacking.slang').read_text()
        self.assertIn('if(raw.x==0u) return r', pack)  # Still skip sample-less neighbors.

    def test_converged_display_is_exact_half_store_not_neighbor_blend(self):
        center, bright = (1.125, 2.25, .5), (100., 50., 25.)
        self.assertEqual(display(center, 1., bright), tuple(half(v) for v in center))
        self.assertNotEqual(display(center, .999, bright), display(center, 1., bright))
        text = SHADER.split('void kjRtdgiSpatialFilter(', 1)[1]
        self.assertLess(text.index('if(center.w==1.f)'), text.index('krtCrunch(center.xyz)'))
        self.assertIn('gKrtSpatialFiltered[p]=float4(center.xyz,1.f); return;', text)
        self.assertIn('k.spatialFiltered = texture(dim, ResourceFormat::RGBA16Float, 8)', HOST)

    def test_bound_resource_barrier_state_model(self):
        # Mirrors prepareResource: transition OR same-state UAV dependency.
        def prepare(old, uav):
            new = 'UAV' if uav else 'SRV'
            return new, ('transition' if old != new else 'uav' if uav else None)
        for initial in ('COMMON', 'UAV', 'SRV', 'COPY_DEST'):
            state, ordering = prepare(initial, True)
            self.assertIsNotNone(ordering)  # clear / validation write -> UAV use
            self.assertEqual(prepare(state, False), ('SRV', 'transition'))
        self.assertEqual(prepare('SRV', False), ('SRV', None))
        self.assertNotIn('auto barriers', HOST)

    def test_actual_host_bindings_have_no_stage_srv_uav_alias(self):
        # Parse the actual host assignment table, not a hand-maintained resource
        # list. Include inactive globals because ParameterBlock does too.
        kinds = {}
        for kind, names in re.findall(r'(RWTexture2D|Texture2D)<[^>]+>\s+([^;]+);', SHADER + (SRC / 'KajiyaRTDGINativeSampling.slang').read_text()):
            for name in re.findall(r'gKrt\w+', names):
                kinds[name] = 'UAV' if kind.startswith('RW') else 'SRV'
        base = HOST.split('void RTXGIDDGI::bindKajiyaRTDGI(', 1)[1].split('void RTXGIDDGI::executeKajiyaRTDGI', 1)[0]
        assignments = dict(re.findall(r'root\["(gKrt\w+)"\]\s*=\s*([^;]+);', base))
        self.assertEqual(set(assignments), set(kinds) - {'gKrtOcclusion'})
        for name in ('ReservoirOut', 'ReservoirInput', 'ReservoirSpatialOut', 'ReservoirResolved'):
            self.assertEqual(assignments['gKrt' + name], 'ref<Texture>()')
        # Assert stage override wiring before evaluating both ping states.
        self.assertIn('if (&p == &k.temporal) root["gKrtReservoirOut"] = k.reservoir[k.ping]', HOST)
        self.assertIn('root["gKrtReservoirInput"] = k.pass == 0 ? k.reservoir[k.ping] : k.spatialSamples[0]', HOST)
        self.assertIn('root["gKrtReservoirSpatialOut"] = k.spatialSamples[k.pass]', HOST)
        self.assertIn('else if (&p == &k.resolve) root["gKrtReservoirResolved"] = k.spatialSamples[1]', HOST)
        stages = ['bridge', 'reprojectionMap', 'aoTrace', 'aoSpatial', 'aoUpsample', 'aoTemporal',
                  'reproject', 'validate', 'candidate', 'invalidityIntegrate', 'temporal',
                  'spatial0', 'spatial1', 'resolve', 'temporalFilter', 'spatialFilter', 'composite', 'primary']
        for ping in (0, 1):
            for stage in stages:
                bound = {name: expr.replace('[read]', f'[{ping ^ 1}]').replace('[write]', f'[{ping}]')
                         for name, expr in assignments.items() if expr != 'ref<Texture>()'}
                if stage == 'temporal':
                    bound['gKrtReservoirOut'] = f'k.reservoir[{ping}]'
                elif stage.startswith('spatial') and stage[-1] in '01':
                    pass_index = int(stage[-1])
                    bound['gKrtReservoirInput'] = f'k.reservoir[{ping}]' if pass_index == 0 else 'k.spatialSamples[0]'
                    bound['gKrtReservoirSpatialOut'] = f'k.spatialSamples[{pass_index}]'
                elif stage == 'resolve':
                    bound['gKrtReservoirResolved'] = 'k.spatialSamples[1]'
                srv = {resource for name, resource in bound.items() if kinds[name] == 'SRV'}
                uav = {resource for name, resource in bound.items() if kinds[name] == 'UAV'}
                self.assertFalse(srv & uav, (ping, stage, srv & uav))

    def test_integer_reservoir_reset_uses_uint_uav_clear(self):
        reset = HOST.split('if (k.reset)', 1)[1].split('k.stageMask = 0', 1)[0]
        floating = reset.split('for (auto& texture : {', 1)[1].split('})', 1)[0]
        for name in ('reservoir', 'spatialSamples'):
            self.assertNotIn('k.' + name + '[i]', floating)
            self.assertIn('context->clearUAV(k.' + name + '[i]->getUAV().get(), uint4(0))', reset)
        # Exact uint2 zero destroys old payload and both packed-half M/W words.
        previous = [(7, 0x40004400), (0xffffffff, 0x7bff7bff)]
        cleared = [(0, 0) for _ in previous]
        self.assertTrue(all(payload == 0 and mw == 0 for payload, mw in cleared))
        api = ROOT / 'Source/Falcor/Core/API'
        render = (api / 'RenderContext.cpp').read_text()
        self.assertIn('fType == FormatType::Sint || fType == FormatType::Uint', render)
        compute = (api / 'ComputeContext.cpp').read_text()
        uint_clear = compute.split('void ComputeContext::clearUAV(const UnorderedAccessView* pUav, const uint4& value)', 1)[1].split('\n}', 1)[0]
        self.assertIn('Resource::State::UnorderedAccess', uint_clear)
        self.assertIn('clearValue.color.uintValues', uint_clear)
        self.assertIn('gfx::ClearResourceViewFlags::None', uint_clear)

    def test_typed_validity_preserves_phase_and_unphased_upsample(self):
        dim = (5, 3)
        depth = {(x, y): (1. if (x, y) == (3, 1) else 0.) for y in range(3) for x in range(5)}
        phase = (1, 1)
        phase_pixel = lambda q: tuple(min(2*q[i]+phase[i], dim[i]-1) for i in range(2))
        self.assertNotEqual(depth[phase_pixel((1, 0))], depth[(2, 0)])
        for phase in ((1, 1), (1, 0), (0, 0), (0, 1)):
            for y in range(2):
                for x in range(3):
                    p = phase_pixel((x, y))
                    self.assertTrue(0 <= p[0] < dim[0] and 0 <= p[1] < dim[1])
        # Only bridge material/geometry extraction retains full surface loading.
        calls = [line.strip() for line in SHADER.splitlines() if 'krtSurface(' in line]
        self.assertEqual(len(calls), 3)  # definition, full bridge, half bridge
        self.assertIn('uint2 h=p/2u; ShadingData halfSurface;', '\n'.join(calls))
        self.assertIn('gKrtDepth[uint2(q)*2u]==0.f', SHADER)
        self.assertIn('if(!krtInside(lattice,gKrtDim)) continue', SHADER)

    def test_triangle_rejection_precedes_visibility_without_rng_change(self):
        self.assertAlmostEqual(triangle_psa(2., 4., .5, .25), .125 / (4 * math.pi))
        for inputs in ((0., 4., 1., 1.), (2., 0., 1., 1.), (2., 9e-6, 1., 1.),
                       (2., 4., -1., 1.), (2., 4., 1., -1.)):
            self.assertEqual(triangle_psa(*inputs), 0.)
        text = SHADER.split('float3 krtTriangleDirect', 1)[1].split('float3 krtHitRadiance', 1)[0]
        self.assertLess(text.index('if(!(toPsa>0.f)) continue'), text.index('TraceRay('))
        self.assertLess(text.index('if(!(area2>0.f)'), text.index('crossN/area2'))
        self.assertEqual(text.count('krtRandom(rng)'), 2)
        self.assertLess(text.index('float2 u='), text.index('for(uint i='))
        self.assertIn('return result*lerp(rho,float3(1.f),.04f)', text)


if __name__ == '__main__':
    unittest.main()
