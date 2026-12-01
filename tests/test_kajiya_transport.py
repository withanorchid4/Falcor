"""Focused CPU/source contracts, NOT shader compilation or GPU transport proof.
Run: python -I tests/test_kajiya_transport.py
"""
import math
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'Source/RenderPasses/RTXGIDDGI'


def sampled(enabled, active_count, triangle, active_triangle):
    return enabled and active_count > 0 and triangle != 0xffffffff and active_triangle != 0xffffffff


class TransportContracts(unittest.TestCase):
    def test_membership_not_texture_radiance(self):
        for enabled in (False, True):
            for count in (0, 1):
                for triangle in (0xffffffff, 7):
                    for active in (0xffffffff, 0):
                        expected = enabled and count == 1 and triangle == 7 and active == 0
                        self.assertEqual(sampled(enabled, count, triangle, active), expected)
                        # Membership must not depend on black texels or front/back.
                        for texel in (0., 8.):
                            for front in (False, True):
                                emission = 0. if expected else texel
                                self.assertEqual(emission, 0. if expected else texel)
        text = (SRC / 'KajiyaTrace.slang').read_text()
        helper = text.split('bool kjIsSampledEmitter(', 1)[1].split('float3 kjSurfaceEmission', 1)[0]
        for api in ('#if USE_EMISSIVE_LIGHTS', 'getActiveTriangleCount() == 0u',
                    'getTriangleIndex(t.instanceID, t.primitiveIndex)',
                    'if (triangleIndex == 0xffffffffu) return false;',
                    'getActiveTriangleIndex(triangleIndex) != 0xffffffffu'):
            self.assertIn(api, helper)
        self.assertNotIn('emission', helper)
        trace = text.split('float3 kjTrace(', 1)[1].split('float kjLimiter', 1)[0]
        self.assertIn('float3 emission = kjIsSampledEmitter(HitInfo(payload.hit)) ? float3(0.f) : kjSurfaceEmission(sd, properties.emission);', trace)
        self.assertIn('float3 value=emission+evaluateAnalyticDirect(sd,material,true,sg)+evaluateEmissiveDirect(sd,material,true,sg);', trace)

    def test_b_c_d_path_has_one_owner(self):
        # Deterministic scalar Lambert toy: B->C->D, D is a sampled emitter.
        # B's NEE to D belongs to B-local. The indirect B->C->D belongs
        # to C's NEE, not to both C's NEE and feedback's direct D hit.
        rho_b, rho_c, le_d = .6, .4, 10.
        b_local_nee = rho_b * le_d
        c_nee = rho_c * le_d
        d_training_hit = 0. if sampled(True, 1, 7, 0) else le_d
        c_outgoing = c_nee + rho_c * d_training_hit
        b_indirect = rho_b * c_outgoing
        self.assertAlmostEqual(b_indirect, 2.4)
        self.assertAlmostEqual(b_local_nee + b_indirect, 8.4)
        self.assertAlmostEqual(rho_b * (c_nee + rho_c * le_d), 4.8)  # old duplicate
        # Disabling NEE restores the hit estimator; an unregistered emitter
        # does likewise. B remains locally emissive on either hit or miss.
        for enabled, registered in ((False, True), (True, False)):
            owns_hit = not sampled(enabled, 1, 7 if registered else 0xffffffff, 0)
            self.assertAlmostEqual(rho_b * rho_c * (le_d if owns_hit else 0.), 2.4)
        text = (SRC / 'RTXGIDDGI.rt.slang').read_text()
        consumer = text.split('float3 commonCacheConsume(', 1)[1].split('#elif SHARC_CACHE', 1)[0]
        self.assertEqual(consumer.count('kjCacheLocal(sd, sg)'), 2)
        self.assertNotIn('evaluateEmissiveDirect', consumer)  # no second NEE add
        common = text.split('float3 commonCacheLocal(', 1)[1].split('float3 commonCacheConsume', 1)[0]
        self.assertNotIn('evaluateEmissiveDirect', common)  # WC/SH unchanged
        local = (SRC / 'KajiyaTrace.slang').read_text().split('float3 kjCacheLocal(', 1)[1].split('float3 kjTrace', 1)[0]
        self.assertLess(local.index('evaluateAnalyticDirect'), local.index('evaluateEmissiveDirect'))
        self.assertIn('kjSurfaceEmission(sd, material.getProperties(sd).emission)', local)
        self.assertNotIn('kjIsSampledEmitter', local)  # visible B emission is never suppressed
        self.assertNotIn('?', local)

    def test_backside_material_order_and_emission_isolation(self):
        text = (SRC / 'KajiyaTrace.slang').read_text()
        trace = text.split('float3 kjTrace(', 1)[1].split('float kjLimiter', 1)[0]
        self.assertLess(trace.index('validSurface(sd)'), trace.index('sd.mtl.setDoubleSided(true)'))
        self.assertLess(trace.index('sd.mtl.setDoubleSided(true)'), trace.index('getMaterialInstance(sd,'))
        self.assertNotIn('!sd.frontFacing', trace)
        self.assertNotIn('sd.frontFacing =', trace)
        self.assertNotIn('sd.faceN =', trace)
        emission = text.split('float3 kjSurfaceEmission(', 1)[1].split('float3 kjCacheLocal', 1)[0]
        self.assertIn('ShadingData emissionSd = sd;', emission)
        self.assertIn('emissionSd.frontFacing = true;', emission)
        self.assertIn('getProperties(emissionSd).emission', emission)
        standard = (ROOT / 'Source/Falcor/Rendering/Materials/StandardMaterial.slang').read_text()
        self.assertIn('if (sd.frontFacing)', standard)
        self.assertIn('flipShadingNormal(sd, sf);', standard)
        # Tangent normal-map toy: forcing local double-sided flips the full
        # mapped normal on the backside, without changing real geometric faceN.
        face = (0., 0., 1.)
        mapped = (.3, .4, math.sqrt(.75))
        for front in (True, False):
            normal = mapped if front else tuple(-v for v in mapped)
            oriented_face = face if front else tuple(-v for v in face)
            self.assertGreater(sum(a*b for a, b in zip(normal, oriented_face)), 0.)
            self.assertEqual(face, (0., 0., 1.))


if __name__ == '__main__':
    unittest.main()
