// Kajiya RTDGI native image topology. See KajiyaRTDGI.slang for MIT notice.
#include "RTXGIDDGI.h"

void RTXGIDDGI::prepareKajiyaRTDGI(RenderContext* context, uint2 dim)
{
    auto& k = mKajiyaRTDGI;
    const auto flags = ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess;
    if (!k.blueNoise) k.blueNoise = Texture::createFromFile(mpDevice, getRuntimeDirectory()/"data/kajiya/LDR_RGBA_0.png", false, false);
    if (any(k.dim != dim) || !k.radiance[0])
    {
        k.dim = dim;
        const uint2 half = (dim + uint2(1)) / 2u;
        k.allocatedTextureBytes = 0;
        auto texture = [&](uint2 size, ResourceFormat format, uint32_t bytes)
        {
            k.allocatedTextureBytes += uint64_t(size.x) * size.y * bytes;
            return mpDevice->createTexture2D(size.x, size.y, format, 1, 1, nullptr, flags);
        };
        for (uint32_t i = 0; i < 2; ++i)
        {
            k.radiance[i] = texture(half, ResourceFormat::RGBA16Float, 8);
            k.rayOrigin[i] = texture(half, ResourceFormat::RGBA32Float, 16);
            k.ray[i] = texture(half, ResourceFormat::RGBA16Float, 8);
            k.reservoir[i] = texture(half, ResourceFormat::RG32Uint, 8);
            k.candidateMeta[i] = texture(half, ResourceFormat::RGBA16Float, 8);
            // temporal_tex_desc discards the apparent UNORM format in native rtdgi.rs:206.
            k.hitNormal[i] = texture(half, ResourceFormat::RGBA16Float, 8);
            k.invalidity[i] = texture(half, ResourceFormat::RG16Float, 4);
            k.feedback[i] = texture(dim, ResourceFormat::RGBA16Float, 8);
            k.moments[i] = texture(dim, ResourceFormat::RG16Float, 4);
            k.aoHistory[i] = texture(dim, ResourceFormat::R16Float, 2);
            k.spatialSamples[i] = texture(half, ResourceFormat::RG32Uint, 8);
            // Native default never reads/writes these color-bounce images.
            k.bouncedRadiance[i] = texture(half, ResourceFormat::R11G11B10Float, 4);
        }
        k.candidateRadiance = texture(half, ResourceFormat::RGBA16Float, 8);
        k.candidateNormal = texture(half, ResourceFormat::RGBA8Snorm, 4);
        k.candidateHit = texture(half, ResourceFormat::RGBA16Float, 8);
        k.packedTemporal = texture(half, ResourceFormat::RGBA32Uint, 16);
        k.validationPre = texture(half, ResourceFormat::R8Unorm, 1);
        k.validationCurrent = texture(half, ResourceFormat::R8Unorm, 1);
        k.halfSSAO = texture(half, ResourceFormat::R8Snorm, 1);
        k.reprojected = texture(dim, ResourceFormat::RGBA16Float, 8);
        k.resolved = texture(dim, ResourceFormat::RGBA16Float, 8);
        k.filtered = texture(dim, ResourceFormat::RGBA16Float, 8);
        k.spatialFiltered = texture(dim, ResourceFormat::RGBA16Float, 8);
        k.aoRaw = texture(half, ResourceFormat::R16Float, 2);
        k.aoFiltered = texture(half, ResourceFormat::R16Float, 2);
        k.aoFull = texture(dim, ResourceFormat::R16Float, 2);
        k.aoFinal = texture(dim, ResourceFormat::R8Unorm, 1);
        k.reprojection = texture(dim, ResourceFormat::RGBA16Snorm, 8);
        k.depth[0] = texture(dim, ResourceFormat::R32Float, 4);
        k.depth[1] = texture(dim, ResourceFormat::R32Float, 4);
        k.halfDepth = texture(half, ResourceFormat::R32Float, 4);
        k.halfNormal = texture(half, ResourceFormat::RGBA8Snorm, 4);
        k.packedNormal = texture(dim, ResourceFormat::RGBA32Float, 16); // Native float4 image holds bit-packed words.
        k.geometricNormal = texture(dim, ResourceFormat::RGB10A2Unorm, 4);
        k.velocity = texture(dim, ResourceFormat::RGBA16Float, 8);
        k.reset = true;
    }
    // Allocate only the extra AO images. RTDGI never needs a probe atlas or probe lighting history.
    if (mOptions.kajiyaRTDGIAO && mOptions.kajiyaRTDGILumenAO &&
        (!k.lumenFullAO || k.lumenFullAO->getWidth() != dim.x || k.lumenFullAO->getHeight() != dim.y))
    {
        if (!k.lumenNoise)
            k.lumenNoise = Texture::createFromFile(mpDevice, getRuntimeDirectory()/"data/worldcache/ue_vec2_128x128x64.png", false, false);
        FALCOR_CHECK(k.lumenNoise && k.lumenNoise->getWidth() == 128 && k.lumenNoise->getHeight() == 8192,
            "Lumen short-range AO requires 128x128x64 Vec2 blue noise.");
        const uint2 half = (dim + uint2(1)) / 2u;
        k.lumenDepth = mpDevice->createTexture2D(half.x, half.y, ResourceFormat::R32Float, 1, 1, nullptr, flags);
        k.lumenShortAO = mpDevice->createTexture2D(half.x, half.y, ResourceFormat::RGBA16Float, 1, 1, nullptr, flags);
        k.lumenFullAO = mpDevice->createTexture2D(dim.x, dim.y, ResourceFormat::RGBA16Float, 1, 1, nullptr, flags);
        for (auto& history : k.lumenAOHistory)
            history = mpDevice->createTexture2D(dim.x, dim.y, ResourceFormat::RG16Float, 1, 1, nullptr, flags);
        k.lumenAOBytes = uint64_t(half.x) * half.y * 12u + uint64_t(dim.x) * dim.y * 16u;
        k.reset = true;
    }
    if (k.reset)
    {
        k.valid = false; k.frame = 0; k.ping = 0; ++k.resets; k.reset = false;
        context->clearTexture(k.depth[0].get()); context->clearTexture(k.depth[1].get());
        k.previousViewProj = mpScene->getCamera()->getViewProjMatrix();
        k.previousView = mpScene->getCamera()->getViewMatrix();
        for (uint32_t i = 0; i < 2; ++i)
        {
            for (auto& texture : {k.radiance[i], k.rayOrigin[i], k.ray[i], k.candidateMeta[i], k.hitNormal[i],
                k.feedback[i], k.moments[i], k.aoHistory[i], k.invalidity[i]})
                context->clearTexture(texture.get());
            // clearTexture rejects integer formats. Native packed reservoirs
            // require exact zero payload/MW on allocation and every reset.
            context->clearUAV(k.reservoir[i]->getUAV().get(), uint4(0));
            context->clearUAV(k.spatialSamples[i]->getUAV().get(), uint4(0));
        }
    }
    k.stageMask = 0;
}

void RTXGIDDGI::bindKajiyaRTDGI(const ShaderVar& root, const RayProgram& program)
{
    auto& k = mKajiyaRTDGI;
    auto cb = root["KajiyaRTDGICB"];
    cb["gKrtDim"] = k.dim; cb["gKrtHalfDim"] = (k.dim + uint2(1)) / 2u;
    const bool lumenAO = mOptions.kajiyaRTDGIAO && mOptions.kajiyaRTDGILumenAO;
    const bool nativeAO = mOptions.kajiyaRTDGIAO && !lumenAO;
    cb["gKrtAOEnabled"] = nativeAO;
    cb["gKrtLumenAO"] = lumenAO;
    cb["gKrtTemporalPermutations"] = mOptions.kajiyaRTDGITemporalPermutations;
    cb["gKrtFrame"] = k.frame; cb["gKrtValid"] = k.valid; cb["gKrtPass"] = k.pass;
    cb["gKrtViewProj"] = mpScene->getCamera()->getViewProjMatrix();
    cb["gKrtPreviousViewProj"] = k.previousViewProj;
    cb["gKrtPreviousView"] = k.previousView;
    const uint32_t read = k.ping ^ 1u, write = k.ping;
    root["gKrtRadianceHistory"] = k.radiance[read]; root["gKrtRadianceOut"] = k.radiance[write];
    root["gKrtOriginHistory"] = k.rayOrigin[read]; root["gKrtOriginOut"] = k.rayOrigin[write];
    root["gKrtRayHistory"] = k.ray[read]; root["gKrtRayOut"] = k.ray[write];
    root["gKrtReservoirHistory"] = k.reservoir[read]; root["gKrtReservoirOut"] = ref<Texture>();
    root["gKrtCandidateMetaHistory"] = k.candidateMeta[read]; root["gKrtCandidateMetaOut"] = k.candidateMeta[write];
    root["gKrtHitNormalHistory"] = k.hitNormal[read]; root["gKrtHitNormalOut"] = k.hitNormal[write];
    root["gKrtCandidateRadiance"] = k.candidateRadiance; root["gKrtCandidateNormal"] = k.candidateNormal;
    root["gKrtCandidateHit"] = k.candidateHit; root["gKrtPackedTemporal"] = k.packedTemporal;
    // These ownership-changing views are bound only by their consuming stage.
    // ParameterBlock prepares every set view, including inactive entrypoint globals.
    root["gKrtReservoirInput"] = ref<Texture>();
    root["gKrtReservoirSpatialOut"] = ref<Texture>();
    root["gKrtReservoirResolved"] = ref<Texture>();
    root["gKrtValidationPre"] = k.validationPre; root["gKrtValidationCurrent"] = k.validationCurrent;
    root["gKrtHalfSSAO"] = k.halfSSAO;
    root["gKrtBlueNoise"] = k.blueNoise;
    root["gKrtDepth"] = k.depth[write]; root["gKrtPreviousDepth"] = k.depth[read];
    root["gKrtHalfDepth"] = k.halfDepth; root["gKrtHalfNormal"] = k.halfNormal;
    root["gKrtPackedNormal"] = k.packedNormal; root["gKrtGeometricNormal"] = k.geometricNormal;
    root["gKrtVelocity"] = k.velocity;
    root["gKrtFeedback"] = k.feedback[read]; root["gKrtFeedbackOut"] = k.feedback[write];
    root["gKrtMoments"] = k.moments[read]; root["gKrtMomentsOut"] = k.moments[write];
    root["gKrtReprojected"] = k.reprojected; root["gKrtResolved"] = k.resolved; root["gKrtFiltered"] = k.filtered;
    root["gKrtSpatialFiltered"] = k.spatialFiltered;
    root["gKrtAORaw"] = nativeAO ? k.aoRaw : ref<Texture>();
    root["gKrtAOFiltered"] = nativeAO ? k.aoFiltered : ref<Texture>();
    root["gKrtAOFull"] = nativeAO ? k.aoFull : ref<Texture>();
    root["gKrtAOFinal"] = mOptions.kajiyaRTDGIAO ? k.aoFinal : ref<Texture>();
    root["gKrtAOHistory"] = nativeAO ? k.aoHistory[read] : ref<Texture>();
    root["gKrtAOHistoryOut"] = nativeAO ? k.aoHistory[write] : ref<Texture>();
    // Falcor prepares even unused bound UAVs. Keep AO intermediates out of
    // the reservoir and GI passes, which only need the final visibility.
    if (&program == &k.lumenAODepth || &program == &k.lumenAOTrace)
        root["gLspAODepth"] = k.lumenDepth;
    if (&program == &k.lumenAOTrace || &program == &k.lumenAOUpsample)
        root["gLspShortAO"] = k.lumenShortAO;
    if (&program == &k.lumenAOTrace)
        root["gLspBlueNoise"] = k.lumenNoise;
    if (&program == &k.lumenAOUpsample || &program == &k.lumenAOTemporal)
        root["gLspAOFull"] = k.lumenFullAO;
    if (&program == &k.lumenAOTemporal)
    {
        root["gKrtLumenAOHistory"] = k.lumenAOHistory[read];
        root["gKrtLumenAOOut"] = k.lumenAOHistory[write];
    }
    root["gKrtReprojection"] = k.reprojection;
    root["gKrtInvalidityHistory"] = k.invalidity[read]; root["gKrtInvalidityOut"] = k.invalidity[write];
}

void RTXGIDDGI::executeKajiyaRTDGI(RenderContext* context, const RenderData& data)
{
    auto& k = mKajiyaRTDGI;
    const uint2 half = (k.dim + uint2(1)) / 2u;
    // ComputeContext::dispatch and RenderContext::raytrace both prepare the
    // bound ParameterBlock resources: state transitions order UAV->SRV, and
    // prepareResource inserts a UAV barrier when a bound UAV stays UAV. This
    // includes validation's in-place history writes and clear->first-use sync.
    // Do not sweep unbound histories/outputs before every stage.
    auto dispatch = [&](RayProgram& p, uint2 size, uint32_t bit)
    {
        bindRayProgram(p, data);
        const auto root = p.compute ? p.compute->getRootVar() : p.vars->getRootVar();
        if (&p == &k.temporal) root["gKrtReservoirOut"] = k.reservoir[k.ping];
        else if (&p == &k.spatial)
        {
            root["gKrtReservoirInput"] = k.pass == 0 ? k.reservoir[k.ping] : k.spatialSamples[0];
            root["gKrtReservoirSpatialOut"] = k.spatialSamples[k.pass];
        }
        else if (&p == &k.resolve) root["gKrtReservoirResolved"] = k.spatialSamples[1];
        if (p.compute)
        {
            mpScene->bindShaderData(p.compute->getRootVar()["gScene"]);
            p.compute->execute(context, uint3(size, 1));
        }
        else mpScene->raytrace(context, p.program.get(), p.vars, uint3(size, 1));
        k.stageMask |= 1u << bit;
    };
    { FALCOR_PROFILE(context, "KajiyaRTDGIBridge"); dispatch(k.bridge, k.dim, 15); }
    { FALCOR_PROFILE(context, "KajiyaRTDGIReprojectionMap"); dispatch(k.reprojectionMap, k.dim, 13); }
    if (mOptions.kajiyaRTDGIAO)
    {
        if (mOptions.kajiyaRTDGILumenAO)
        {
            FALCOR_PROFILE(context, "KajiyaRTDGILumenAO");
            dispatch(k.lumenAODepth, half, 9); dispatch(k.lumenAOTrace, half, 10);
            dispatch(k.lumenAOUpsample, k.dim, 11); dispatch(k.lumenAOTemporal, k.dim, 12);
        }
        else
        {
            FALCOR_PROFILE(context, "KajiyaRTDGIAO");
            dispatch(k.aoTrace, half, 9); dispatch(k.aoSpatial, half, 10);
            dispatch(k.aoUpsample, k.dim, 11); dispatch(k.aoTemporal, k.dim, 12);
        }
    }
    { FALCOR_PROFILE(context, "KajiyaRTDGIReproject"); dispatch(k.reproject, k.dim, 0); }
    { FALCOR_PROFILE(context, "KajiyaRTDGIValidate"); dispatch(k.validate, half, 1); }
    { FALCOR_PROFILE(context, "KajiyaRTDGICandidate"); dispatch(k.candidate, half, 2); }
    { FALCOR_PROFILE(context, "KajiyaRTDGIInvalidity"); dispatch(k.invalidityIntegrate, half, 14); }
    { FALCOR_PROFILE(context, "KajiyaRTDGITemporal"); dispatch(k.temporal, half, 3); }
    for (k.pass = 0; k.pass < 2; ++k.pass)
    { FALCOR_PROFILE(context, "KajiyaRTDGISpatial"); dispatch(k.spatial, half, 4 + k.pass); }
    { FALCOR_PROFILE(context, "KajiyaRTDGIResolve"); dispatch(k.resolve, k.dim, 6); }
    { FALCOR_PROFILE(context, "KajiyaRTDGITemporalFilter"); dispatch(k.temporalFilter, k.dim, 7); }
    { FALCOR_PROFILE(context, "KajiyaRTDGISpatialFilter"); dispatch(k.spatialFilter, k.dim, 8); }
    { FALCOR_PROFILE(context, "KajiyaRTDGIComposite"); dispatch(k.composite, k.dim, 16); }
    k.previousViewProj = mpScene->getCamera()->getViewProjMatrix();
    k.previousView = mpScene->getCamera()->getViewMatrix();
    k.ping ^= 1u; k.valid = true; ++k.frame;
}
