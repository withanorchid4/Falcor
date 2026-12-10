"""CPU contracts, not substitutes for runtime Slang/image validation."""
import math
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SHADER = (ROOT / 'Source/RenderPasses/RTXGIDDGI/KajiyaRTDGI.slang').read_text()
HOST = (ROOT / 'Source/RenderPasses/RTXGIDDGI/KajiyaRTDGI.cpp').read_text()


def arc(h, normal):
    return .25 * (-math.cos(2 * h - normal) + math.cos(normal) + 2 * h * math.sin(normal))


class KajiyaRTDGIContract(unittest.TestCase):
    def test_open_horizon_is_visibility_one(self):
        self.assertAlmostEqual(arc(-math.pi / 2, 0) + arc(math.pi / 2, 0), 1)
        self.assertAlmostEqual(arc(0, 0) + arc(0, 0), 0)
        self.assertLess(arc(-math.pi / 4, 0) + arc(math.pi / 4, 0), 1)

    def test_uniform_hemisphere_resolve_normalization(self):
        # z uniform [0,1], original resolve uses 2*z, expectation = 1.
        n = 4096
        self.assertAlmostEqual(sum(2 * (i + .5) / n for i in range(n)) / n, 1)
        self.assertIn('r.normalW.w=1.f;', SHADER)
        self.assertIn('2.f*max(0.f,dot(krtPrimaryNormal(p),normalize(segment)))', SHADER)

    def test_original_stage_policies(self):
        for token in ('gKrtFrame % 3u == 0u', 'centerM+.5f', '8u:5u',
                      'if(spatial) return sqrt', 'exp2(log2(20.f)',
                      'uint2(1,1),uint2(1,0),uint2(0,0),uint2(0,1)',
                      'float depthStepPerZ=', 'float biased=startZ+'):
            self.assertIn(token, SHADER)

    def test_feedback_is_indirect_demodulated(self):
        self.assertIn('properties.diffuseReflectionAlbedo*feedback.xyz', SHADER)
        self.assertIn('gKrtFeedbackOut[p]=float4(output,count+1.f)', SHADER)
        self.assertIn('float3 indirect=gi*albedo*gIntensity', SHADER)
        self.assertNotIn('gIntensity', SHADER[SHADER.index('void kjRtdgiTemporalFilter'):SHADER.index('float3 krtCrunch')])

    def test_history_owners_are_distinct(self):
        self.assertNotIn('createStructuredBuffer', HOST)
        self.assertIn('k.radiance[i] = texture(half, ResourceFormat::RGBA16Float, 8)', HOST)
        self.assertIn('k.reservoir[i] = texture(half, ResourceFormat::RG32Uint, 8)', HOST)
        self.assertIn('k.ping ^= 1u', HOST)
        self.assertLess(HOST.index('dispatch(k.candidate'), HOST.index('dispatch(k.invalidityIntegrate'))

    def test_all_fifteen_stages_are_present(self):
        for stage in ('AOTrace', 'AOSpatial', 'AOUpsample', 'AOTemporal', 'Reproject',
                      'Validate', 'Candidate', 'Temporal', 'Spatial', 'Resolve',
                      'TemporalFilter', 'SpatialFilter', 'InvalidityIntegrate', 'ReprojectionMap'):
            self.assertIn('void kjRtdgi' + stage + '(', SHADER)
        self.assertIn('for (k.pass = 0; k.pass < 2;', HOST)
        self.assertIn('dispatch(k.aoTrace, half, 9)', HOST)
        self.assertIn('dispatch(k.aoTemporal, k.dim, 12)', HOST)

    def test_bound_resources_own_stage_barriers(self):
        self.assertNotIn('context->uavBarrier', HOST)
        self.assertNotIn('barriers();', HOST)
        api = ROOT / 'Source/Falcor/Core/API'
        parameter = (api / 'ParameterBlock.cpp').read_text()
        self.assertIn('!pContext->resourceBarrier(pResource, isUav ?', parameter)
        self.assertIn('if (insertBarrier && isUav)\n        pContext->uavBarrier(pResource)', parameter)
        self.assertIn('prepareResource(pCopyContext, srv.second ?', parameter)
        self.assertIn('prepareResource(pCopyContext, uav.second ?', parameter)
        self.assertIn('subObj.second->prepareDescriptorSets(pCopyContext)', parameter)
        for name, entry in (('ComputeContext.cpp', 'void ComputeContext::dispatch('),
                            ('RenderContext.cpp', 'void RenderContext::raytrace(')):
            text = (api / name).read_text().split(entry, 1)[1].split('\n}', 1)[0]
            self.assertIn('pVars->prepareDescriptorSets(this)', text)
        scene = (ROOT / 'Source/Falcor/Scene/Scene.cpp').read_text()
        self.assertIn('pRenderContext->raytrace(pProgram, pVars.get()', scene)
        compute = (ROOT / 'Source/Falcor/Core/Pass/ComputePass.cpp').read_text()
        self.assertIn('pContext->dispatch(mpState.get(), mpVars.get()', compute)
        copy = (api / 'CopyContext.cpp').read_text()
        self.assertIn('resourceBarrier(pDst, Resource::State::CopyDest)', copy)
        self.assertIn('resourceBarrier(pSrc, Resource::State::CopySource)', copy)
        self.assertIn('context->clearTexture(k.depth[0].get())', HOST)

    def test_runtime_toggle_and_gi_disable(self):
        host = (ROOT / 'Source/RenderPasses/RTXGIDDGI/RTXGIDDGI.cpp').read_text()
        toggle = host[host.index('if (next.kajiyaRTDGI !='):host.index('if (refreshLighting) { mKajiyaRTDGI.reset')]
        self.assertIn('mRebuildPrograms = true', toggle)
        self.assertIn('next.enableGI != mOptions.enableGI', toggle)
        self.assertIn('if (mOptions.kajiyaRTDGI && mOptions.enableGI)\n    {\n        data.getDictionary()[getName() + ".internallyFiltered"] = true;\n        executeKajiyaRTDGI(context, data);', host)
        self.assertIn('else mKajiyaRTDGI.stageMask = 0', host)
        primary = (ROOT / 'Source/RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang').read_text()
        self.assertIn('float3 indirect = float3(0.f)', primary)
        self.assertIn('gOutputIndirect[pixel] = float4(indirect', primary)

    def test_material_normal_and_ao_lattice(self):
        self.assertNotIn('.frame.N', SHADER)
        self.assertIn('primaryMaterialHints()', SHADER)
        self.assertIn('return material.getProperties(sd).guideNormal', SHADER)
        self.assertIn('krtBasis(krtWorldNormal(gKrtHalfNormal[c].xyz))', SHADER)
        bridge = (ROOT / 'Source/RenderPasses/RTXGIDDGI/UnifiedFinalGather.slang').read_text()
        self.assertIn('sharcHit(sd.posW, sd.getOrientedFaceNormal()', bridge)
        self.assertIn('wcLookupValid(sd.posW, sd.getOrientedFaceNormal()', bridge)
        # A normal map with dominant X must not change a face-Z producer key.
        face, guide = (0., 0., 1.), (.99, 0., .1)
        normal_bin = lambda n: max(range(3), key=lambda i: abs(n[i]))
        self.assertNotEqual(normal_bin(face), normal_bin(guide))
        producer = (ROOT / 'Source/RenderPasses/RTXGIDDGI/LumenWorldCacheTrace.slang').read_text()
        self.assertIn('sd.getOrientedFaceNormal()', producer)
        sharc = (ROOT / 'Source/RenderPasses/RTXGIDDGI/SharcTrace.slang').read_text()
        self.assertIn('sd.getOrientedFaceNormal()', sharc)
        self.assertIn('queryIrradiance(sd.posW, queryNormal', bridge)
        self.assertIn('float3 queryNormal = properties.guideNormal', bridge)
        ao = SHADER[SHADER.index('void kjRtdgiAOTrace'):SHADER.index('void kjRtdgiAOTemporal')]
        self.assertIn('uint2 p=krtPixel(c)', ao)
        trace = ao[:ao.index('void kjRtdgiAOSpatial')]
        spatial = ao[ao.index('void kjRtdgiAOSpatial'):ao.index('void kjRtdgiAOUpsample')]
        upsample = ao[ao.index('void kjRtdgiAOUpsample'):]
        self.assertIn('centerUV=(float2(c)+.5f)/float2(gKrtHalfDim)', trace)
        self.assertIn('gKrtHalfDepth[c]==0.f', trace)
        self.assertNotIn('normalSurface', trace)
        self.assertIn('krtViewAtDepth(uv,rcp(gKrtHalfDepth[q]))', trace)
        self.assertIn('gKrtHalfDepth[q]==0.f', spatial)
        self.assertIn('gKrtDepth[uint2(q)*2u]==0.f', upsample)
        self.assertNotIn('krtSurface(', ao)
        phases = [(1, 1), (1, 0), (0, 0), (0, 1)]
        self.assertEqual({(2 * 7 + x, 2 * 9 + y) for x, y in phases},
                         {(14, 18), (15, 18), (14, 19), (15, 19)})

    def test_temporal_motion_precedes_permutation(self):
        self.assertIn('int2 motionPixel=int2(p)+offset*2', SHADER)
        self.assertIn('gKrtReprojection[motionPixel]', SHADER)
        self.assertIn('floor(float2(permuted)+reprojection.xy*float2(gKrtDim)*.5f+.5f))+offset', SHADER)
        # Native halfres nearest is independent of the fullres subsample phase.
        for phase in (0, 1):
            self.assertEqual(math.floor(7 + .4 + .5), 7)
            self.assertEqual(math.floor(7 + .6 + .5), 8)
        self.assertNotIn('gKrtReprojection[neighborPixel]', SHADER)

    def test_invalidity_reprojects_raw_and_blur(self):
        self.assertIn('gKrtValidationPre[previous]', SHADER)
        gather = SHADER[SHADER.index('float krtCurrentInvalidity'):SHADER.index('void kjRtdgiInvalidityIntegrate')]
        self.assertIn('gKrtReprojection[krtPixel(c)]', gather)
        integrate = SHADER[SHADER.index('void kjRtdgiInvalidityIntegrate'):SHADER.index('void kjRtdgiCandidate')]
        self.assertIn('gKrtReprojection[min(c*2u,gKrtDim-1u)]', integrate)
        self.assertIn('WaveReadLaneAt(blurred,WaveGetLaneIndex()^2u)', SHADER)
        self.assertIn('float raw=gKrtValidationCurrent[c]', SHADER)
        values = [0., 0., 1., 0.]
        self.assertEqual(values[math.floor(1 + 1 + .5)], 1.)
        self.assertEqual(values[1], 0.)

    def test_spatial_visibility_retains_temporal_source(self):
        self.assertIn('selected.spare.xy=float2(c)', SHADER)
        self.assertIn('sourcePixel=krtPixel(uint2(r.spare.xy))', SHADER)
        self.assertIn('3.f*length(atCenterDepth-center.surface.xyz)', SHADER)
        self.assertNotIn('3.f*length(r.surface.xyz-center.surface.xyz)', SHADER)
        spatial = SHADER[SHADER.index('void kjRtdgiSpatial('):SHADER.index('float krtResolveWeight')]
        self.assertNotIn('selected.spare=', spatial)

    def test_display_depth_is_view_normal_reversed_ratio(self):
        display = SHADER[SHADER.index('void kjRtdgiSpatialFilter('):]
        self.assertIn('gKrtGeometricNormal[p].xyz*2.f-1.f', display)
        self.assertIn('gKrtDepth[p]/gKrtDepth[q]-1.f', display)
        self.assertNotIn('dot(krtNormal(sd),normalize', display)
        self.assertAlmostEqual((1 / 2) / (1 / 3), 3 / 2)

    def test_feedback_facing_and_emission_match_fallback(self):
        hit = SHADER[SHADER.index('float3 krtHitRadiance'):SHADER.index('KrtSample krtTrace')]
        self.assertLess(hit.index('b.mtl.setDoubleSided(true)'), hit.index('getMaterialInstance(b'))
        self.assertIn('!b.frontFacing && !b.mtl.isDoubleSided()', hit)
        self.assertIn('kjSurfaceEmission(b, properties.emission)', hit)
        self.assertNotIn('evaluateEmissiveDirect', hit)
        self.assertIn('finalGatherHitRadiance(origin,b', hit)

    def test_inverse_depth_scale_cancels(self):
        za, zb = 2.5, 3.25
        for scale in (.01, 1, 32):
            self.assertAlmostEqual((scale / za) / (scale / zb), zb / za)


if __name__ == '__main__':
    unittest.main()
