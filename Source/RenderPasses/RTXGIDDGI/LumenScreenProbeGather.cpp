// UE 5.9 Lumen Screen Probe Gather orchestration adapted to Falcor.
// See docs/LumenScreenProbeGather.md for source provenance and comparison seams.
#include "RTXGIDDGI.h"

void RTXGIDDGI::prepareLumenScreenProbe(RenderContext* context, uint2 dim)
{
    auto& l = mLumenScreenProbe;
    // UE UpdateGlobalLightingState: track the first active directional light
    // and sky independently; only a >4x change invalidates SCREEN history.
    // Directional importance history and the jitter sequence remain intact.
    auto peak = [](float3 color) { return std::max(color.x, std::max(color.y, color.z)); };
    float sun = 0.f, sky = 0.f;
    if (mpScene->useAnalyticLights())
    {
        for (uint32_t i = 0; i < mpScene->getLightCount(); ++i)
        {
            const auto& light = mpScene->getLight(i);
            if (light->isActive() && light->getType() == LightType::Directional)
            { sun = peak(light->getIntensity()); break; }
        }
    }
    if (mpScene->useEnvLight())
    {
        const auto& env = mpScene->getEnvMap();
        sky = peak(env->getIntensity() * env->getTint());
    }
    auto largeChange = [](float previous, float current)
    {
        const float ratio = std::max(previous, .00001f) / std::max(current, .00001f);
        return ratio > 4.f || ratio < .25f;
    };
    const bool lightingChanged = l.globalLightingValid &&
        (largeChange(l.previousSunIntensity, sun) || largeChange(l.previousSkyIntensity, sky));
    l.previousSunIntensity = sun; l.previousSkyIntensity = sky; l.globalLightingValid = true;
    const auto flags = ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess;
    if (!l.blueNoise)
    {
        l.blueNoise = Texture::createFromFile(mpDevice, getRuntimeDirectory()/"data/worldcache/ue_vec2_128x128x64.png", false, false);
        FALCOR_CHECK(l.blueNoise && l.blueNoise->getWidth() == 128 && l.blueNoise->getHeight() == 8192,
            "Lumen Screen Probe requires the native 128x128x64 Vec2 blue noise.");
    }
    if (any(l.dim != dim) || !l.probes[0])
    {
        l.dim = dim;
        // A two-probe minimum keeps four-corner interpolation defined at tiny sizes.
        l.grid = max((dim + uint2(15))/16u, uint2(2));
        const uint32_t uniform = l.grid.x*l.grid.y;
        l.adaptiveCapacity = uniform/2u;
        l.capacity = uniform + l.adaptiveCapacity;
        l.allocatedBytes = 0;
        auto buffer = [&](uint32_t stride, uint32_t count)
        {
            l.allocatedBytes += uint64_t(stride)*count;
            return mpDevice->createStructuredBuffer(stride, count, flags);
        };
        auto texture = [&](ResourceFormat format, uint32_t bytes)
        {
            l.allocatedBytes += uint64_t(dim.x)*dim.y*bytes;
            return mpDevice->createTexture2D(dim.x, dim.y, format, 1, 1, nullptr, flags);
        };
        for (uint32_t i=0; i<2; ++i)
        {
            l.probes[i] = buffer(48, l.capacity);
            l.radiance[i] = buffer(16, l.capacity*64u);
            l.lighting[i] = texture(ResourceFormat::RGBA32Float, 16);
            l.geometry[i] = texture(ResourceFormat::RGBA32Float, 16);
            l.aoHistory[i] = texture(ResourceFormat::RGBA16Float, 8);
        }
        l.historyRadiance = buffer(16, l.capacity*64u);
        l.masks = buffer(4, uniform); l.headers = buffer(4, uniform);
        l.indices = buffer(4, uniform*8u); l.counters = buffer(4, 4);
        l.brdf = buffer(16, l.capacity*9u); l.harmonics = buffer(16, l.capacity*9u);
        l.rayInfo = buffer(4, l.capacity*64u); l.traces = buffer(16, l.capacity*64u);
        l.dispatchArgs = mpDevice->createStructuredBuffer(16, 1, flags | ResourceBindFlags::IndirectArg);
        l.allocatedBytes += 16;
        l.disocclusion = buffer(4, l.capacity); l.traceMoving = buffer(4, l.capacity*64u);
        l.moving = buffer(4, l.capacity);
        const uint32_t atlasWidth=l.grid.x*8u, atlasHeight=((l.capacity+l.grid.x-1u)/l.grid.x)*8u;
        l.irradianceAtlas=mpDevice->createTexture2D(atlasWidth,atlasHeight,ResourceFormat::R11G11B10Float,1,1,nullptr,flags);
        l.allocatedBytes+=uint64_t(atlasWidth)*atlasHeight*4u;
        const uint2 half=(dim+uint2(1))/2u;
        l.shortAOTexture=mpDevice->createTexture2D(half.x,half.y,ResourceFormat::RGBA16Float,1,1,nullptr,flags);
        l.aoDepthTexture=mpDevice->createTexture2D(half.x,half.y,ResourceFormat::R32Float,1,1,nullptr,flags);
        l.allocatedBytes+=uint64_t(half.x)*half.y*4u;
        l.allocatedBytes+=uint64_t(half.x)*half.y*8u;
        l.fullAOTexture = texture(ResourceFormat::RGBA16Float, 8);
        l.resolved = texture(ResourceFormat::RGBA32Float, 16);
        l.reset = true;
    }
    if (l.reset || mResetPending)
    {
        l.valid = false; l.frame = 0; l.ping = 0; l.reset = false;
        l.previousViewProj = mpScene->getCamera()->getViewProjMatrix();
        l.previousView = mpScene->getCamera()->getViewMatrix();
        for (uint32_t i=0; i<2; ++i)
        {
            context->clearTexture(l.lighting[i].get());
            context->clearTexture(l.geometry[i].get());
            context->clearTexture(l.aoHistory[i].get());
            context->clearUAV(l.probes[i]->getUAV().get(), uint4(0));
        }
        context->clearUAV(l.historyRadiance->getUAV().get(), uint4(0));
    }
    context->clearUAV(l.counters->getUAV().get(), uint4(0));
    l.screenHistoryValid = l.valid && !lightingChanged;
    l.stageMask = 0;
}

void RTXGIDDGI::bindLumenScreenProbe(const ShaderVar& root, const RayProgram& program)
{
    auto& l = mLumenScreenProbe;
    const uint32_t w=l.ping, r=w^1u;
    auto cb = root["LumenScreenProbeCB"];
    cb["gLspGrid"] = l.grid; cb["gLspCapacity"] = l.capacity;
    cb["gLspAdaptiveCapacity"] = l.adaptiveCapacity; cb["gLspFrame"] = l.frame;
    cb["gLspAOEnabled"] = mOptions.lumenScreenProbeAO;
    cb["gLspStochasticInterpolation"] = mOptions.lumenScreenProbeStochasticInterpolation;
    cb["gLspReconstructionJitter"] = mOptions.lumenScreenProbeReconstructionJitter;
    cb["gLspTemporalMaxFrames"] = float(mOptions.lumenScreenProbeTemporalMaxFrames);
    cb["gLspValid"] = uint32_t(l.valid); cb["gLspSpatialPass"] = l.spatialPass;
    cb["gLspScreenHistoryValid"] = l.screenHistoryValid;
    cb["gLspPreviousViewProj"] = l.previousViewProj; cb["gLspPreviousView"] = l.previousView;
    root["gLspDispatchArgs"] = &program == &l.args ? l.dispatchArgs : ref<Buffer>();
    root["gLspDisocclusion"] = l.disocclusion; root["gLspTraceMoving"] = l.traceMoving; root["gLspMoving"] = l.moving;
    root["gLspIrradiance"] = &program == &l.integrate ? l.irradianceAtlas : ref<Texture>();
    root["gLspIrradianceOut"] = &program == &l.irradiance ? l.irradianceAtlas : ref<Texture>();
    root["gLspProbes"] = l.probes[w]; root["gLspPreviousProbes"] = l.probes[r];
    root["gLspMasks"] = l.masks; root["gLspHeaders"] = l.headers;
    root["gLspIndices"] = l.indices; root["gLspCounters"] = l.counters;
    root["gLspBRDF"] = l.brdf; root["gLspRayInfo"] = l.rayInfo; root["gLspTraces"] = l.traces;
    root["gLspAODepth"] = mOptions.lumenScreenProbeAO ? l.aoDepthTexture : ref<Texture>();
    root["gLspShortAO"] = mOptions.lumenScreenProbeAO ? l.shortAOTexture : ref<Texture>(); root["gLspAOFull"] = mOptions.lumenScreenProbeAO ? l.fullAOTexture : ref<Texture>(); root["gLspAOHistory"] = mOptions.lumenScreenProbeAO ? l.aoHistory[r] : ref<Texture>(); root["gLspAOOut"] = mOptions.lumenScreenProbeAO ? l.aoHistory[w] : ref<Texture>();
    root["gLspSH"] = l.harmonics; root["gLspBlueNoise"] = l.blueNoise;
    root["gLspHistoryRadiance"] = l.historyRadiance;
    // Never bind the same buffer simultaneously as SRV and UAV. Null inactive
    // ownership-changing views: ParameterBlock prepares even unused set globals.
    root["gLspRadiance"] = ref<Buffer>(); root["gLspRadianceOut"] = ref<Buffer>();
    if (&program == &l.scatter) root["gLspRadianceOut"] = l.radiance[0];
    else if (&program == &l.spatial)
    {
        root["gLspRadiance"] = l.radiance[l.spatialPass&1u];
        root["gLspRadianceOut"] = l.radiance[(l.spatialPass&1u)^1u];
    }
    else if (&program == &l.sh) root["gLspRadiance"] = l.radiance[1]; // Three passes.
    root["gLspResolved"] = l.resolved;
    root["gLspLightingHistory"] = l.lighting[r]; root["gLspLightingOut"] = l.lighting[w];
    root["gLspGeometryHistory"] = l.geometry[r]; root["gLspGeometryOut"] = l.geometry[w];
}

void RTXGIDDGI::executeLumenScreenProbe(RenderContext* context, const RenderData& data)
{
    auto& l=mLumenScreenProbe;
    auto dispatch = [&](RayProgram& p, uint2 dim, uint32_t bit)
    {
        bindRayProgram(p, data);
        if (p.compute)
        {
            mpScene->bindShaderData(p.compute->getRootVar()["gScene"]);
            const bool indirect=&p==&l.screenData || &p==&l.importance || &p==&l.scatter || &p==&l.spatial || &p==&l.sh || &p==&l.irradiance;
            if(indirect) p.compute->executeIndirect(context,l.dispatchArgs.get());
            else p.compute->execute(context, uint3(dim,1));
        }
        else mpScene->raytrace(context,p.program.get(),p.vars,uint3(dim,1));
        l.stageMask |= 1u<<bit;
    };
    { FALCOR_PROFILE(context,"LumenScreenProbePlacement");
      dispatch(l.place,l.grid,0);
      dispatch(l.mark,uint2(l.grid.x*l.grid.y*8u,1),1); dispatch(l.spawn,uint2(l.grid.x*l.grid.y*8u,1),2);
      dispatch(l.args,uint2(1),13); }
    { FALCOR_PROFILE(context,"LumenScreenProbeImportance");
      dispatch(l.screenData,uint2(l.capacity*64u,1),3); dispatch(l.importance,uint2(l.capacity*64u,1),4); }
    if (mOptions.lumenScreenProbeAO)
    {
        { FALCOR_PROFILE(context,"LumenShortRangeAODepth"); dispatch(l.aoDepth,(l.dim+uint2(1))/2u,15); }
        { FALCOR_PROFILE(context,"LumenShortRangeAO"); dispatch(l.shortAO,(l.dim+uint2(1))/2u,15); }
        { FALCOR_PROFILE(context,"LumenShortRangeAOUpsample"); dispatch(l.aoUpsample,l.dim,16); }
    }
    { FALCOR_PROFILE(context,"LumenScreenProbeTrace"); dispatch(l.trace,uint2(l.capacity,64),5); }
    { FALCOR_PROFILE(context,"LumenScreenProbeScatter"); dispatch(l.scatter,uint2(l.capacity*64u,1),6); }
    for(l.spatialPass=0;l.spatialPass<3;++l.spatialPass)
    { FALCOR_PROFILE(context,"LumenScreenProbeSpatial"); dispatch(l.spatial,uint2(l.capacity*64u,1),7+l.spatialPass); }
    // ImportanceSamplingHistory is extracted after spatial filtering in UE.
    context->copyResource(l.historyRadiance.get(),l.radiance[1].get());
    { FALCOR_PROFILE(context,"LumenScreenProbeSH"); dispatch(l.sh,uint2(l.capacity*64u,1),10); }
    { FALCOR_PROFILE(context,"LumenScreenProbeIrradiance"); dispatch(l.irradiance,uint2(1),14); }
    { FALCOR_PROFILE(context,"LumenScreenProbeIntegrate"); dispatch(l.integrate,l.dim,11); }
    { FALCOR_PROFILE(context,"LumenScreenProbeTemporal"); dispatch(l.temporal,l.dim,12); }
    l.previousViewProj=mpScene->getCamera()->getViewProjMatrix();
    l.previousView=mpScene->getCamera()->getViewMatrix();
    l.ping^=1u; l.valid=true; ++l.frame;
}
