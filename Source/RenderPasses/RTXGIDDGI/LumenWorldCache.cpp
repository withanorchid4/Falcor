#include "RTXGIDDGI.h"
#include <cmath>
namespace
{
constexpr uint32_t kEntries = 1u << 20;
const auto kFlags = ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess;
}
ref<ComputePass> RTXGIDDGI::createWorldCacheScenePass(const char* entry)
{
    ProgramDesc desc;
    if (mOptions.worldCacheSplitView) desc.setShaderModel(ShaderModel::SM6_6);
    desc.addShaderModules(mpScene->getShaderModules());
    desc.addShaderLibrary("RenderPasses/RTXGIDDGI/LumenWorldCacheScene.cs.slang").csEntry(entry);
    desc.addTypeConformances(mpScene->getTypeConformances());
    auto defines=mpScene->getSceneDefines();
    defines.add(mpSampleGenerator->getDefines());
    defines.add("PAD_RANDOM_NUMBERS","0");
    if (mOptions.worldCacheSplitView) defines.add("WC_SPLIT_VIEW","1");
    defines.add("CACHE_INDIRECT_ONLY",mOptions.cacheIndirectOnly?"1":"0");
    return ComputePass::create(mpDevice,desc,defines,false);
}
void RTXGIDDGI::bindWorldCacheScenePass(RenderContext* context,const ref<ComputePass>& pass,const RenderData& data)
{
    auto program=pass->getProgram();
    bool changed=program->addDefine("USE_ANALYTIC_LIGHTS",mpScene->useAnalyticLights()?"1":"0");
    changed|=program->addDefine("USE_ENV_LIGHT",mpScene->useEnvLight()?"1":"0");
    changed|=program->addDefine("USE_ENV_BACKGROUND",mpScene->useEnvBackground()?"1":"0");
    changed|=program->addDefine("USE_EMISSIVE_LIGHTS",mpScene->useEmissiveLights()?"1":"0");
    changed|=program->addDefine("is_valid_gViewW",data.getTexture("viewW")?"1":"0");
    if(changed || !pass->hasVars()) pass->setVars(ProgramVars::create(mpDevice,program.get()));
    auto root=pass->getRootVar();
    mpScene->bindShaderDataForRaytracing(context,root["gScene"],0);
    mpSampleGenerator->bindShaderData(root);
    uint32_t stage=pass==mpWorldCacheGenerate?1u:pass==mpWorldCacheLast?3u:pass==mpWorldCacheDirect?4u:7u;
    bindWorldCache(root,stage);
    root["gVBuffer"]=data.getTexture("vbuffer"); root["gViewW"]=data.getTexture("viewW");
    root["gProbeSampler"]=mpSampler; root["gDiagnostics"]=mpDiagnostics;
    if(mpEnvMapSampler && mpScene->useEnvLight()) mpEnvMapSampler->bindShaderData(root["gEnvMapSampler"]);
    if(mpEnvMapSampler) root["gSafeEnvironment"]=mpEnvMapSampler->getEnvMap()->getEnvMap();
    auto cb=root["PerFrameCB"];
    cb["gFrameCount"]=mFrame; cb["gFrameDim"]=data.getDefaultTextureDims(); cb["gAdjustPrimaryShadingNormals"]=false;
}
void RTXGIDDGI::prepareWorldCache(RenderContext* context)
{
    if (!mpWCBlueNoise)
    {
        mpWCBlueNoise=Texture::createFromFile(mpDevice,getRuntimeDirectory()/"data/worldcache/ue_vec2_128x128x64.png",false,false);
        FALCOR_CHECK(mpWCBlueNoise && mpWCBlueNoise->getWidth()==128u && mpWCBlueNoise->getHeight()==8192u,"Official WorldCache Vec2 blue-noise asset is missing or invalid.");
    }
    if (!mpWCKeys)
    {
        mpVolume = nullptr; mpRayData = nullptr;
        mpIrradiance = mpDistance = mpProbeData = mpVariability = nullptr;
        if (!mpWCKeys)
        {
            mpWCKeys = mpDevice->createStructuredBuffer(mOptions.worldCacheSplitView ? 8 : 4,kEntries,kFlags);
            mpWCState = mpDevice->createTypedBuffer(ResourceFormat::R16Uint,kEntries,kFlags);
            mpWCLighting = mpDevice->createTypedBuffer(ResourceFormat::R11G11B10Float,kEntries,kFlags);
            mpWCAccumulation = mpDevice->createStructuredBuffer(16,kEntries,kFlags);
            mpWCStats = mpDevice->createStructuredBuffer(4,4,kFlags);
        }
        if (!mpDiagnostics) mpDiagnostics = mpDevice->createStructuredBuffer(4,4,kFlags);
        mReallocate = false;
        mWorldCacheReset = true;
    }
    const char* shader="RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang";
    if (!mpWCLightGridCount)
    {
        mpWCLightGridCount=mpDevice->createStructuredBuffer(4,16u*16u*16u*8u,kFlags);
        mpWCLightGridIndices=mpDevice->createStructuredBuffer(4,16u*16u*16u*8u*128u,kFlags);
    }
    if (!mpWorldCacheLightGrid) mpWorldCacheLightGrid=createWorldCacheScenePass("buildWorldCacheLightGrid");
    if (!mpWorldCacheGenerate) mpWorldCacheGenerate=createWorldCacheScenePass("generateWorldCachePaths");
    if (!mWorldCacheTrace.program) buildRayProgram(mWorldCacheTrace,shader,"updateWorldCache");
    if (!mpWorldCacheLast) mpWorldCacheLast=createWorldCacheScenePass("traceWorldCacheLastBounce");
    if (!mpWorldCacheDirect) mpWorldCacheDirect=createWorldCacheScenePass("directWorldCache");
    const bool nearHit = useNearHitLighting(mOptions);
    if (nearHit && !mpWCIndirectLighting)
    {
        mpWCIndirectLighting = mpDevice->createTypedBuffer(ResourceFormat::R11G11B10Float,kEntries,kFlags);
        mpWCIndirectSum = mpDevice->createStructuredBuffer(12,kEntries,kFlags);
        mWorldCacheReset = true;
    }
    if (!mpWorldCacheResolve)
    {
        DefineList defines;
        defines.add("WC_NEAR_HIT", nearHit ? "1" : "0");
        if (mOptions.worldCacheSplitView) defines.add("WC_SPLIT_VIEW","1");
        mpWorldCacheResolve=ComputePass::create(mpDevice,"RenderPasses/RTXGIDDGI/LumenWorldCache.cs.slang","resolve",defines);
    }
    if (!mpWorldCacheBackprop)
    {
        DefineList defines;
        defines.add("CACHE_INDIRECT_ONLY", mOptions.cacheIndirectOnly ? "1" : "0");
        defines.add("WC_NEAR_HIT", nearHit ? "1" : "0");
        mpWorldCacheBackprop=ComputePass::create(mpDevice,"RenderPasses/RTXGIDDGI/LumenWorldCache.cs.slang","backprop",defines);
    }
    // Only the explicit WC invalidation channel owns persistent history.
    // Shared DDGI/WRC option changes must not clear this backend.
    mReallocate = false;
    if (mWorldCacheReset)
    {
        for (auto b:{mpWCKeys,mpWCState,mpWCLighting,mpWCAccumulation,mpWCStats,mpDiagnostics}) context->clearUAV(b->getUAV().get(),uint4(0));
        if (nearHit)
            for (auto b:{mpWCIndirectLighting,mpWCIndirectSum}) context->clearUAV(b->getUAV().get(),uint4(0));
        mUpdatedFrames=mWorldCacheFrames=0;
        mWorldCacheReset=mResetPending=false;
        mWCNeedsFill=true;
    }
    mResetPending = false;
    if (mOptions.update || mWCNeedsFill)
    {
        mWCCacheOrigin=mpScene->getCamera()->getPosition();
        mWCCacheOriginB=mOptions.worldCacheViewB;
    }
    if (mpEnvMapSampler && mpScene->useEnvLight())
    {
        auto source=mpEnvMapSampler->getEnvMap()->getEnvMap();
        if (source!=mpWCSkySource || !mpWCSkyCube)
        {
            mpWCSkySource=source;
            mpWCSkyCube=mpDevice->createTextureCube(6,6,ResourceFormat::RGBA32Float,1,1,nullptr,kFlags);
            mpWCSkyMipSource=mpDevice->createTexture2D(source->getWidth(),source->getHeight(),ResourceFormat::RGBA32Float,1,Texture::kMaxPossible,nullptr,kFlags|ResourceBindFlags::RenderTarget);
            auto copy=ComputePass::create(mpDevice,"RenderPasses/RTXGIDDGI/SanitizeEnvironment.cs.slang","main");
            copy->getRootVar()["gSource"]=source; copy->getRootVar()["gDestination"]=mpWCSkyMipSource;
            copy->execute(context,source->getWidth(),source->getHeight());
            mpWCSkyMipSource->generateMips(context);
            if(!mpWCSkySourceSampler)
            {
                Sampler::Desc desc; desc.setFilterMode(TextureFilteringMode::Linear,TextureFilteringMode::Linear,TextureFilteringMode::Linear);
                desc.setAddressingMode(TextureAddressingMode::Wrap,TextureAddressingMode::Clamp,TextureAddressingMode::Clamp);
                mpWCSkySourceSampler=mpDevice->createSampler(desc);
            }
            if(!mpWCSkyPrefilter) mpWCSkyPrefilter=ComputePass::create(mpDevice,"RenderPasses/RTXGIDDGI/WorldCacheSky.cs.slang","main");
            auto sky=mpWCSkyPrefilter->getRootVar();
            sky["gSource"]=mpWCSkyMipSource; sky["gSampler"]=mpWCSkySourceSampler;
            sky["gCube"].setUav(mpWCSkyCube->getUAV(0,0,6));
            mpWCSkyPrefilter->execute(context,uint3(6,6,6));
            context->uavBarrier(mpWCSkyCube.get());
        }
    }
}
void RTXGIDDGI::bindWorldCache(const ShaderVar& root,uint32_t stage)
{
    if(stage==1u) root["gWCBlueNoise"]=mpWCBlueNoise;
    if(stage==2u || stage==3u) {root["gWCSkyCube"]=mpWCSkyCube; root["gWCSkySampler"]=mpSampler;}
    if(stage==4u || stage==7u || (stage==3u && mOptions.cacheIndirectOnly))
    {
        root["gWCLightGridCount"]=mpWCLightGridCount; root["gWCLightGridIndices"]=mpWCLightGridIndices;
        root["WorldCacheLightGridCB"]["gWCLightGridOrigin"]=mpScene->getCamera()->getPosition();
    }
    if(stage==0u || stage==2u || stage==3u || stage==6u) root["gWCKeys"]=mpWCKeys;
    if(stage==6u) root["gWCState"]=mpWCState;
    if(stage==0u || stage==3u || stage==5u || stage==6u) root["gWCLighting"]=mpWCLighting;
    if(stage==5u || stage==6u) root["gWCAccumulation"]=mpWCAccumulation;
    if (useNearHitLighting(mOptions))
    {
        if (stage==5u || stage==6u) root["gWCIndirectSum"]=mpWCIndirectSum;
        if (stage==0u || stage==6u) root["gWCIndirectLighting"]=mpWCIndirectLighting;
    }
#if 0 // Official non-debug path has no per-lookup/per-entry diagnostic atomics.
    root["gWCStats"]=mpWCStats;
#endif
    if(stage>=1u && stage<=5u) root["gWCSortKey"]=mpWCSortKey;
    if(stage>=1u && stage<=4u) root["gWCHitRay"]=mpWCHitRay;
    if(stage==2u || stage==4u) {root["gWCHitT"]=mpWCHitT;root["gWCNormal"]=mpWCNormal;root["gWCEmissive"]=mpWCEmissive;}
    if(stage==2u || stage==3u || stage==5u) root["gWCContinuation"]=mpWCContinuation;
    if(stage==2u || stage==4u || stage==5u) {root["gWCEntry"]=mpWCEntry;root["gWCAlbedo"]=mpWCAlbedo;}
    if(stage==4u || stage==5u) root["gWCDirect"]=mpWCDirect;
    if(stage>=1u && stage<=3u) {root["gWCLastRay"]=mpWCLastRay;root["gWCLastVertex"]=mpWCLastVertex;}
    float cell=mOptions.commonScaleEnabled ? mOptions.commonMinCell : 2.f*mOptions.worldCacheFirstRadius/float(mOptions.worldCacheResolution);
    const float first=mOptions.commonScaleEnabled ? mOptions.commonFirstRadius : mOptions.worldCacheFirstRadius;
    float3 camera=mpScene->getCamera()->getPosition(), snapped;
    int3 coord;
    for (uint32_t axis=0;axis<3;++axis)
    {
        double c=std::floor(double(camera[axis])/double(cell));
        coord[axis]=int32_t(uint32_t(int64_t(c)));
        snapped[axis]=float(c*double(cell));
    }
    bindCommonScaleDiagnostics(root);
    auto cb=root["WorldCacheCB"];
    cb["gWCSize"]=kEntries; cb["gWCDownsample"]=mWCDownsample;
    cb["gWCBounces"]=mOptions.worldCacheBounces; cb["gWCHistory"]=mOptions.worldCacheHistory;
    cb["gWCMaxAge"]=64u; cb["gWCFilter"]=mOptions.worldCacheFilter?1u:0u;
    cb["gWCMinCell"]=cell; cb["gWCMaxIntensity"]=mOptions.worldCacheMaxIntensity;
    cb["gWCCamera"]=mWCCacheOrigin;
    if (mOptions.worldCacheSplitView && stage != 5u)
    {
        cb["gWCCameraB"]=mWCCacheOriginB;
        cb["gWCViewB"]=mOptions.worldCacheViewB;
        cb["gWCForwardB"]=normalize(mOptions.worldCacheTargetB-mOptions.worldCacheViewB);
        if (stage==6u) root["gWCStats"]=mpWCStats;
    }
    cb["gWCDistanceScaleSq"]=4.f/(first*first);
    cb["gWCSnappedCamera"]=snapped; cb["gWCSnappedCell"]=coord;
    cb["gWCFrame"]=mWorldCacheFrames;
    cb["gWCMaxCellOffset"]=mOptions.worldCacheResolution/2u+1u+8u;
    cb["gWCPathDim"]=mWCPathDim; cb["gWCMaxVertices"]=mWCMaxVertices;
    cb["gWCContinueProbability"]=mOptions.worldCacheContinueProbability;
    cb["gWCViewPreExposure"]=1.f; cb["gWCCachePreExposure"]=1.f/16.f;
    cb["gWCTraceDistance"]=mOptions.worldCacheTraceDistance; // UE post-process default 20000 cm.
    if (stage==0u && useNearHitLighting(mOptions)) cb["gWCNearHitDistance"]=cell*mOptions.worldCacheNearHitCells;
}
void RTXGIDDGI::updateWorldCache(RenderContext* context,const RenderData& data)
{
    FALCOR_PROFILE(context,"WorldCacheUpdate");
    uint32_t vertices=std::max(mOptions.worldCacheBounces-1u,1u);
    const uint2 frameDim=data.getDefaultTextureDims();
    const uint32_t maxPathHeight=16384u/vertices;
    uint32_t effectiveDownsample=std::max(mOptions.worldCacheDownsample,std::max((frameDim.x+8191u)/8192u,(frameDim.y+maxPathHeight-1u)/maxPathHeight));
    mWCDownsample=effectiveDownsample;
    uint2 dim=(frameDim+uint2(effectiveDownsample-1u))/effectiveDownsample;
    if (any(dim!=mWCPathDim) || vertices!=mWCMaxVertices || !mpWCHitT)
    {
        mWCPathDim=dim; mWCMaxVertices=vertices;
        auto tex=[&](ResourceFormat format,bool perPath=false){return mpDevice->createTexture2D(dim.x,dim.y*(perPath?1u:vertices),format,1,1,nullptr,kFlags);};
        mpWCHitT=tex(ResourceFormat::R32Float); mpWCSortKey=tex(ResourceFormat::R16Uint);
        mpWCHitRay=tex(ResourceFormat::RGBA32Uint); mpWCContinuation=tex(ResourceFormat::R11G11B10Float);
        mpWCEntry=tex(ResourceFormat::R32Uint); mpWCAlbedo=tex(ResourceFormat::R11G11B10Float);
        mpWCNormal=tex(ResourceFormat::R32Uint); mpWCEmissive=tex(ResourceFormat::R11G11B10Float);
        mpWCDirect=tex(ResourceFormat::R11G11B10Float); mpWCLastRay=tex(ResourceFormat::RGBA32Uint,true);
        mpWCLastVertex=tex(ResourceFormat::R32Uint,true);
    }
    context->clearUAV(mpWCStats->getUAV().get(),uint4(0));
    // Falcor prepares barriers for resources actually bound by each next stage.
    // Do not add a blanket barrier over every unrelated path/cache resource.
    auto barrier=[](){};
    auto trace=[&](RayProgram& p,uint2 extent){bindRayProgram(p,data);mpScene->raytrace(context,p.program.get(),p.vars,uint3(extent,1));};
    auto compute=[&](const ref<ComputePass>& p,uint2 extent){bindWorldCacheScenePass(context,p,data);p->execute(context,uint3(extent,1));};
    {FALCOR_PROFILE(context,"WorldLightGrid");bindWorldCacheScenePass(context,mpWorldCacheLightGrid,data);mpWorldCacheLightGrid->execute(context,uint3(16u*16u*16u*8u,1,1));}
    context->uavBarrier(mpWCLightGridCount.get()); context->uavBarrier(mpWCLightGridIndices.get());
    {FALCOR_PROFILE(context,"GeneratePaths");compute(mpWorldCacheGenerate,dim);} barrier();
    {FALCOR_PROFILE(context,"MaterialTrace");trace(mWorldCacheTrace,dim);} barrier();
    if(mOptions.worldCacheBounces>vertices) {FALCOR_PROFILE(context,"LastBounce");compute(mpWorldCacheLast,dim);} barrier();
    {FALCOR_PROFILE(context,"DirectLighting");compute(mpWorldCacheDirect,uint2(dim.x,dim.y*vertices));} barrier();
    {FALCOR_PROFILE(context,"Backprop");bindWorldCache(mpWorldCacheBackprop->getRootVar(),5u);mpWorldCacheBackprop->execute(context,uint3(dim,1));} barrier();
    {FALCOR_PROFILE(context,"CacheUpdate");bindWorldCache(mpWorldCacheResolve->getRootVar(),6u);mpWorldCacheResolve->execute(context,uint3(kEntries,1,1));} barrier();
    ++mWorldCacheFrames; mWCNeedsFill=false;
}
void RTXGIDDGI::renderWorldCacheUI(Gui::Widgets& widgets)
{
    widgets.text(mOptions.sharc?"SHaRC | NVIDIA SDK 1.8.3":"WorldCache | UE diffuse port f914da43");
    widgets.text("Independent surface radiance cache; no DDGI probes.");
    widgets.text("Cache updates: "+std::to_string(mWorldCacheFrames));
    if (mOptions.worldCacheSplitView)
    {
        widgets.text("Split view | shared WorldCache | full Traditional FG");
        auto pos=mOptions.worldCacheViewB, target=mOptions.worldCacheTargetB;
        bool changed=widgets.var("B position",pos,-10000.f,10000.f,.05f);
        changed|=widgets.var("B target",target,-10000.f,10000.f,.05f);
        if (changed && length(target-pos)>1e-5f)
        {
            Properties p;
            p["worldCacheViewB"]=pos; p["worldCacheTargetB"]=target;
            setProperties(p);
        }
        if (widgets.button("Reset cache")) reset();
        return;
    }
    if (!mOptions.sharc && !mOptions.kajiya && !mOptions.amdGI12)
        widgets.text("surfaceCache output: primary-surface cache radiance, black = miss/zero.");
    auto o=mOptions; Properties p;
    if(widgets.checkbox("Update cache",o.update)) p["updateEnabled"]=o.update;
    if(widgets.button("Reset cache")) reset();
    if (!o.amdGI12 && !fixedDepthGather())
    {
        if (widgets.checkbox("Cache indirect only", o.cacheIndirectOnly)) p["cacheIndirectOnly"] = o.cacheIndirectOnly;
        widgets.tooltip("Evaluate direct lighting and emission at the final gather hit. Switching clears the cache and GI history.");
        if (!o.sharc && o.commonCacheGather && !o.cacheIndirectOnly)
        {
            if (widgets.var("Near hit lighting (cells)",o.worldCacheNearHitCells,0.f,256.f,.25f))
                p["worldCacheNearHitCells"]=o.worldCacheNearHitCells;
            widgets.tooltip("Shade short FG segments locally. Distance is measured in finest cell widths. Zero reuses full radiance at all distances.");
        }
    }
    renderHashCacheDebugUI(widgets);
    if(o.sharc)
    {
        if(widgets.var("Cell density",o.sharcSceneScale,1.f,63.f)) p["sharcSceneScale"]=o.sharcSceneScale;
        widgets.text("Official defaults: downscale 5, max vertices 8, history 20.");
    }
    else
    {
        if(widgets.var("First clipmap radius (m)",o.worldCacheFirstRadius,.32f,81.92f)) p["worldCacheFirstRadius"]=o.worldCacheFirstRadius;
        if(widgets.var("Clipmap resolution",o.worldCacheResolution,2u,228u)) p["worldCacheResolution"]=o.worldCacheResolution;
        if(widgets.var("Continue probability",o.worldCacheContinueProbability,0.f,1.f)) p["worldCacheContinueProbability"]=o.worldCacheContinueProbability;
        if(widgets.var("Path downsample",o.worldCacheDownsample,1u,32u)) p["worldCacheDownsample"]=o.worldCacheDownsample;
        if(widgets.var("Max bounces (includes terminal)",o.worldCacheBounces,1u,8u)) p["worldCacheBounces"]=o.worldCacheBounces;
        if(widgets.var("Cache history",o.worldCacheHistory,1u,255u)) p["worldCacheHistory"]=o.worldCacheHistory;
        if(widgets.var("Ray intensity clamp (0 = black)",o.worldCacheMaxIntensity,0.f,10000.f)) p["worldCacheMaxIntensity"]=o.worldCacheMaxIntensity;
    }
    if(auto gather=widgets.group("Final gather",true))
    {
        if (renderFinalGatherModeUI(gather, p))
        {
        uint32_t resolution=o.halfResolutionGather?0u:1u;
        if(gather.dropdown("Resolution",{{0,"Half"},{1,"Full"}},resolution)) p["halfResolutionGather"]=resolution==0;
        if(gather.checkbox("Jitter sample position",o.jitterHalfGather)) p["jitterHalfGather"]=o.jitterHalfGather;
        gather.text("Same FG and reconstruction as DDGI. ReSTIR disabled.");
        }
    }
    if(!p.empty()) setProperties(p);
}

void RTXGIDDGI::drawWorldCacheSurface(RenderContext* context, const RenderData& data)
{
    auto output = data.getTexture("surfaceCache");
    if (!output) return;
    if (mOptions.worldCacheSplitView || !mOptions.worldCache || mOptions.sharc || mOptions.kajiya || mOptions.amdGI12 || !mpWCKeys || !mpWCLighting)
    {
        context->clearUAV(output->getUAV().get(), float4(1.f, 0.f, 1.f, 1.f));
        return;
    }
    FALCOR_PROFILE(context, "WorldCacheSurfaceView");
    if (!mpWorldCacheSurface)
    {
        ProgramDesc desc;
        desc.addShaderModules(mpScene->getShaderModules());
        desc.addShaderLibrary("RenderPasses/RTXGIDDGI/WorldCacheDenseEvaluate.cs.slang").csEntry("surfaceMain");
        desc.addTypeConformances(mpScene->getTypeConformances());
        auto defines = mpScene->getSceneDefines();
        defines.add("DENSE_CACHE", "0");
        defines.add("USE_ANALYTIC_LIGHTS", "0");
        mpWorldCacheSurface = ComputePass::create(mpDevice, desc, defines, true);
    }
    auto root = mpWorldCacheSurface->getRootVar();
    bindSurfaceCacheRead(context, root, data.getTexture("vbuffer"));
    root["gOutput"] = output;
    mpWorldCacheSurface->execute(context, uint3(output->getWidth(), output->getHeight(), 1));
}

void RTXGIDDGI::bindSurfaceCacheRead(RenderContext* context, const ShaderVar& root, const ref<Texture>& vbuffer)
{
    mpScene->bindShaderDataForRaytracing(context, root["gScene"], 0);
    root["gSurfaceVBuffer"] = vbuffer;
    auto cb = root["EvaluateCB"];
    cb["gDim"] = uint2(vbuffer->getWidth(), vbuffer->getHeight());
    if (mOptions.sharc)
    {
        root["gSharcHashRead"] = mpSharcHash;
        root["gSharcResolvedRead"] = mpSharcResolved;
        cb["gSize"] = uint32_t(mpSharcHash->getElementCount());
        cb["gCamera"] = mpScene->getCamera()->getPosition();
        cb["gSharcScale"] = mOptions.commonScaleEnabled ? mOptions.commonFirstRadius / (2.f * mOptions.commonMinCell) : mOptions.sharcSceneScale;
        cb["gSharcLevelBias"] = mOptions.commonScaleEnabled ? 2.f - std::log2(mOptions.commonFirstRadius) : 1.f - std::log2(.025f * mOptions.sharcSceneScale);
        return;
    }
    root["gKeys"] = mpWCKeys;
    root["gLighting"] = mpWCLighting;
    const float cell = mOptions.commonScaleEnabled ? mOptions.commonMinCell : 2.f * mOptions.worldCacheFirstRadius / float(mOptions.worldCacheResolution);
    const float first = mOptions.commonScaleEnabled ? mOptions.commonFirstRadius : mOptions.worldCacheFirstRadius;
    float3 camera = mpScene->getCamera()->getPosition(), snapped;
    int3 coord;
    for (uint32_t axis = 0; axis < 3; ++axis)
    {
        double c = std::floor(double(camera[axis]) / double(cell));
        coord[axis] = int32_t(uint32_t(int64_t(c)));
        snapped[axis] = float(c * double(cell));
    }
    cb["gCamera"] = mWCCacheOrigin;
    cb["gDistanceScaleSq"] = 4.f / (first * first);
    cb["gSnappedCamera"] = snapped;
    cb["gMinCell"] = cell;
    cb["gSnappedCell"] = coord;
    cb["gSize"] = kEntries;
}
