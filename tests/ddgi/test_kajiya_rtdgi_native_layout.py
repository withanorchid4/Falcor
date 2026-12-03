"""Native RTDGI storage/packing contracts. These do not validate runtime shaders/images."""
import math
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'Source/RenderPasses/RTXGIDDGI'
HOST = (SRC / 'KajiyaRTDGI.cpp').read_text()
SHADER = (SRC / 'KajiyaRTDGI.slang').read_text()
PACK = (SRC / 'KajiyaRTDGINativePacking.slang').read_text()


def half(v):
    return struct.unpack('<e', struct.pack('<e', v))[0]


class NativeLayout(unittest.TestCase):
    def test_no_persistent_aos(self):
        self.assertNotIn('createStructuredBuffer', HOST)
        self.assertNotIn('StructuredBuffer<KrtSample>', SHADER)
        for token in ('RGBA16Float', 'RGBA32Float', 'RG32Uint', 'RGBA8Snorm',
                      'RGBA32Uint', 'RG16Float', 'R8Unorm', 'R8Snorm', 'R16Float', 'RGBA16Snorm'):
            self.assertIn('ResourceFormat::' + token, HOST)

    def test_native_temporal_hit_normal_actual_format(self):
        self.assertIn('k.hitNormal[i] = texture(half, ResourceFormat::RGBA16Float, 8)', HOST)
        self.assertIn('normal.xyz*2.f-1.f', PACK)
        self.assertIn('r.normalW.xyz*.5f+.5f', PACK)

    def test_payload_coordinates_and_half_mw(self):
        self.assertIn('krtPayloadPixel(raw.x)', PACK)
        self.assertIn('krtPackHalf2(float2(r.originM.w,max(0.f,r.normalW.w)))', PACK)
        for x, y in ((0, 0), (1919, 1079), (65535, 65535)):
            payload = x | (y << 16)
            self.assertEqual((payload & 65535, payload >> 16), (x, y))
        self.assertNotEqual(half(.333333333), .333333333)

    def test_saved_distance_and_dot(self):
        self.assertIn('r.spare=float4(source,ray.w,normal.w)', PACK)
        self.assertIn('spatial?length(a):r.spare.z', SHADER)
        self.assertIn('spatial?-dot(r.normalW.xyz,normalize(a)):r.spare.w', SHADER)

    def test_compute_native_order_and_waves(self):
        self.assertEqual(SHADER.count('[shader("raygeneration")]'), 2)
        self.assertGreaterEqual(SHADER.count('[numthreads(8,8,1)]'), 12)
        self.assertIn('WaveReadLaneAt(blurred,WaveGetLaneIndex()^16u)', SHADER)
        for before, after in (('validate', 'candidate'), ('candidate', 'invalidityIntegrate'),
                              ('invalidityIntegrate', 'temporal'), ('temporal', 'spatial')):
            self.assertLess(HOST.index('dispatch(k.' + before), HOST.index('dispatch(k.' + after))

    def test_zero_weight_native_stream(self):
        # Native w/sum >= dart: 0/0 is NaN, comparison false, but M still accumulates.
        self.assertIn('count += r.originM.w', SHADER)
        self.assertIn('if (w / sum >= noise)', SHADER)
        self.assertTrue(math.isnan(float('nan')))
        self.assertFalse(float('nan') >= 0)

    def test_pre_and_current_sky_are_distinct_native_writes(self):
        # Native diffuse_validate.rgen:52-54 versus trace_diffuse.rgen:57-61.
        self.assertIn('gKrtValidationPre[c]=1.f; return;', SHADER)
        self.assertIn('r.primary.w>0.f?krtCurrentInvalidity(c):0.f', SHADER)
        self.assertIn('gKrtFrame % 3u == 0u', SHADER)
        self.assertNotIn('gKrtValid && gKrtFrame % 3u', SHADER)

    def test_object_previous_position_data_and_no_motion_reset(self):
        self.assertIn('gScene.getPrevPosW(hit.getTriangleHit())', SHADER)
        self.assertIn('nowView+gKrtVelocity[p].xyz', SHADER)
        self.assertIn('k.velocity = texture(dim, ResourceFormat::RGBA16Float, 8)', HOST)
        self.assertIn('k.geometricNormal = texture(dim, ResourceFormat::RGB10A2Unorm, 4)', HOST)
        host=(SRC/'RTXGIDDGI.cpp').read_text()
        reset=host[host.index('const auto rtdgiHardChanges'):host.index('if (is_set(flags, rtdgiHardChanges))')]
        self.assertNotIn('GeometryMoved', reset)
        self.assertIn('MeshesChanged', reset)

    def test_world_normal_packing_precedes_view_conversion(self):
        self.assertIn('float3 normal=valid?krtNormal(sd)', SHADER)
        self.assertIn('krtUnpackNormal(krtPackNormal(krtNormal(halfSurface)))', SHADER)
        self.assertIn('gKrtHalfNormal[h]=float4(normalize(mul(gScene.camera.data.viewMat', SHADER)

    def test_native_receiver_roles_and_candidate_meta(self):
        self.assertIn('r.hit.xyz=r.surface.xyz+gKrtCandidateHit[q].xyz', SHADER)
        self.assertIn('float3 offset=r.hit.xyz-krtBiasedDepthPosition(r.surface.xyz)', PACK)
        self.assertNotIn('gKrtCandidateMetaOut', PACK)
        self.assertIn('selected={}; selected.hit.xyz=1.f; selected.normalW.xyz=1.f', SHADER)
        self.assertIn('gKrtCandidateMetaOut[c]=float4(sqrt(hitDistance)', SHADER)
        self.assertIn('abs(rcp(gKrtDepth[p])/krtDepth(b.posW)-1.f)', SHADER)

    def test_final_native_half_output_precedes_composite(self):
        self.assertIn('k.spatialFiltered = texture(dim, ResourceFormat::RGBA16Float, 8)', HOST)
        self.assertIn('float3 gi=gKrtSpatialFiltered[p].xyz', SHADER)
        self.assertLess(HOST.index('dispatch(k.spatialFilter'), HOST.index('dispatch(k.composite'))

    def test_exact_native_lut_present(self):
        native = ROOT / 'build/kajiya-reference-9fdec0f/assets/images/bluenoise/256_256/LDR_RGBA_0.png'
        self.assertTrue(native.is_file())
        self.assertEqual(native.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
        sampling = (SRC / 'KajiyaRTDGINativeSampling.slang').read_text()
        self.assertIn('gKrtBlueNoise[(p+offset)%256u]', sampling)
        self.assertIn('(255.f/256.f)+(.5f/256.f)', sampling)


if __name__ == '__main__':
    unittest.main()
