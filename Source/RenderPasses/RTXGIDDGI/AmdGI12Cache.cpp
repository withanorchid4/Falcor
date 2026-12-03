#include "RTXGIDDGI.h"
#include "RenderGraph/RenderPassStandardFlags.h"
#include <cmath>

// AMD GI-1.2 / Capsaicin v1.3 native resources and ordering.
// Shader source retains AMD's MIT notice in AmdGI12Shared.slangh.
namespace
{
const auto kAmdFlags = ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess;
std::string indexed(const char* name, uint32_t i) { return std::string(name) + std::to_string(i); }
}
ref<ComputePass> RTXGIDDGI::createAmdGI12Pass(const char* file, const char* entry, bool prepareGBuffer)
{
    ProgramDesc desc;
    desc.setShaderModel(ShaderModel::SM6_6);
    desc.addShaderModules(mpScene->getShaderModules());
    desc.addShaderLibrary(std::string("RenderPasses/RTXGIDDGI/") + file).csEntry(entry);
    desc.addTypeConformances(mpScene->getTypeConformances());
    auto defines = mpScene->getSceneDefines();
    defines.add(mpSampleGenerator->getDefines());
    defines.add("PAD_RANDOM_NUMBERS", "0");
    if (mOptions.amdGI12Multibounce) defines.add("USE_MULTI_BOUNCE", "1");
    defines.add("AMD_GI12_PREPARE_GBUFFER", prepareGBuffer ? "1" : "0");
    return ComputePass::create(mpDevice, desc, defines, false);
}
void RTXGIDDGI::prepareAmdGI12(RenderContext* context, const RenderData& data)
{
    auto& a = mAmdGI12;
    const uint2 dim = data.getDefaultTextureDims();
    // Native one-dimensional population kernels are legal through 4K UHD.
    // Reject larger unsupported budgets explicitly instead of truncating work.
    const uint64_t rays=uint64_t((dim.x+15)/16)*((dim.y+15)/16)*64;
    FALCOR_CHECK(all(dim>uint2(0)) && rays<=65535ull*32, "AMD GI12 supports at most 2097120 native probe rays (including UHD 4K); larger inputs require tiled discovery kernels.");
    FALCOR_CHECK(!mOptions.amdGI12Resampling, "AMD GI12 world-space resampling is not implemented; use amdGI12Resampling=false.");
    FALCOR_CHECK(!mOptions.amdGI12Feedback, "AMD GI12 temporal illumination feedback is unavailable; use amdGI12Feedback=false.");
    if (any(a.dimensions != dim) || a.bucketBits != mOptions.amdGI12BucketBits || a.tileBits != mOptions.amdGI12TilesPerBucketBits)
    {
        a = AmdGI12State{};
        a.dimensions = dim; a.bucketBits = mOptions.amdGI12BucketBits; a.tileBits = mOptions.amdGI12TilesPerBucketBits;
        a.probeCount = (dim + uint2(7)) / 8u; a.maxProbes = a.probeCount.x * a.probeCount.y;
        a.maxSpawn = ((dim.x + 15) / 16) * ((dim.y + 15) / 16); a.maxRays = a.maxSpawn * 64;
        a.tiles = 1u << (a.bucketBits + a.tileBits); a.cells = a.tiles * 85;
        a.mipCount = 1; for (uint32_t n = std::max(a.probeCount.x, a.probeCount.y); n > 1; n >>= 1) ++a.mipCount;
        a.scan = std::make_unique<PrefixSum>(mpDevice);
        auto buffer = [&](const std::string& name, uint32_t stride, uint32_t count)
        {
            auto b = mpDevice->createStructuredBuffer(stride, count, kAmdFlags);
            a.buffers[name] = b; a.allocatedBytes += uint64_t(stride) * count;
            context->clearUAV(b->getUAV().get(), uint4(0)); return b;
        };
        auto texture = [&](const std::string& name, uint2 size, ResourceFormat fmt, uint32_t mips = 1)
        {
            auto t = mpDevice->createTexture2D(size.x, size.y, fmt, 1, mips, nullptr, kAmdFlags);
            a.textures[name] = t;
            for(uint32_t mip=0;mip<mips;++mip) a.allocatedTextureBytes += uint64_t(std::max(size.x>>mip,1u))*std::max(size.y>>mip,1u)*getFormatBytesPerBlock(fmt);
            for (uint32_t mip = 0; mip < mips; ++mip) context->clearUAV(t->getUAV(mip).get(), uint4(0));
            return t;
        };
        const uint32_t vis = (mOptions.amdGI12Multibounce ? 2u : 1u) * a.maxRays;
        // All native arrays are structured, including the uint atomic scratch (4*C elements, NOT uint4 stride).
        const uint32_t counts[24] = {a.tiles,1,a.tiles,std::min(vis,a.cells),1,4*a.cells,mOptions.amdGI12Multibounce?4*a.cells:1u,1,1,vis,vis,vis,1,1,mOptions.amdGI12Multibounce?a.maxRays:1u,1,1,a.tiles,a.tiles,1,1,1,1,1};
        for (uint32_t i = 0; i < 24; ++i) a.hashUint[i] = buffer(indexed("hashUint",i),4,counts[i]);
        a.hashUint2[0] = buffer("hashDirect",8,a.cells); a.hashUint2[1] = buffer("hashIndirect",8,mOptions.amdGI12Multibounce?a.cells:1u);
        a.hashUint2[2] = buffer("hashMultibounce",8,mOptions.amdGI12Multibounce?a.maxRays:1u);
        a.hashFloat4[0] = buffer("hashVisibility",16,vis); a.hashFloat4[1] = buffer("hashDebug",16,1);
        a.hashFloat = buffer("hashStats",4,1);
        for (uint32_t i = 0; i < 2; ++i)
        {
            texture(indexed("probe",i),a.probeCount*8u,ResourceFormat::RGBA16Float);
            auto mask = texture(indexed("mask",i),a.probeCount,ResourceFormat::R32Uint,a.mipCount);
            for (uint32_t mip = 0; mip < a.mipCount; ++mip) context->clearUAV(mask->getUAV(mip).get(),uint4(~0u));
            buffer(indexed("sh",i),8,9*a.maxProbes); buffer(indexed("spawn",i),4,a.maxSpawn); buffer(indexed("lru",i),4,a.maxProbes);
            texture(indexed("depth",i),dim,ResourceFormat::R32Float);
            texture(indexed("geometry",i),dim,ResourceFormat::RGBA16Float);
            texture(indexed("shading",i),dim,ResourceFormat::RGBA16Float);
        }
        texture("velocity",dim,ResourceFormat::RG32Float);
        texture("nativeIrradiance",dim,ResourceFormat::RGBA16Float);
        texture("details",dim,ResourceFormat::RGBA16Float); texture("illumination",dim,ResourceFormat::RGBA16Float);
        texture("cached",a.probeCount*8u,ResourceFormat::RGBA16Float); texture("cachedIndex",a.probeCount,ResourceFormat::RGBA32Float);
        const std::pair<const char*,uint32_t> probeBuffers[] = {
            {"ProbeSpawnScanBuffer",a.maxSpawn},{"ProbeSpawnIndexBuffer",a.maxSpawn},{"EmptyTileBuffer",a.maxProbes},{"EmptyTileCountBuffer",1},
            {"OverrideTileBuffer",a.maxSpawn},{"OverrideTileCountBuffer",1},{"ProbeCachedTileLRUFlagBuffer",a.maxProbes+1},{"ProbeCachedTileLRUCountBuffer",1},
            {"ProbeCachedTileLRUIndexBuffer",a.maxProbes+1},{"ProbeCachedTileMRUBuffer",a.maxProbes},{"ProbeCachedTileMRUCountBuffer",1},
            {"ProbeCachedTileListBuffer",a.maxProbes},{"ProbeCachedTileListCountBuffer",a.maxProbes},{"ProbeCachedTileListIndexBuffer",a.maxProbes},{"ProbeCachedTileListElementCountBuffer",1}};
        for (auto [name,count] : probeBuffers) buffer(std::string("g_ScreenProbes_")+name,4,count);
        buffer("g_ScreenProbes_ProbeSpawnProbeBuffer",8,a.maxSpawn);
        buffer("g_ScreenProbes_ProbeSpawnSampleBuffer",8,a.maxRays); buffer("g_ScreenProbes_ProbeSpawnRadianceBuffer",8,a.maxRays);
        buffer("g_ScreenProbes_ProbeCachedTileListElementBuffer",16,a.maxProbes);
        buffer("g_LightSampler_Configuration",64,1);
        buffer("g_LightSampler_CellsIndex",4,16*16*16*64);
        buffer("g_LightSampler_CellsReservoirs",8,16*16*16*64);
        buffer("g_LightSampler_BoundsLength",4,1);
        buffer("g_LightSampler_MinBounds",12,(vis+15)/16+2);
        buffer("g_LightSampler_MaxBounds",12,(vis+15)/16+2);
        buffer("g_LightSampler_PartialMinBounds",12,(((vis+15)/16+2)+255)/256);
        buffer("g_LightSampler_PartialMaxBounds",12,(((vis+15)/16+2)+255)/256);
        buffer("g_AmdGI12Diagnostics",4,8);
        buffer("g_AmdGI12VisibilityFlags",4,vis);
        buffer("g_Reservoir_IndirectSampleBuffer",16,vis);
        buffer("g_Reservoir_IndirectSampleMaterialBuffer",8,vis);
        buffer("g_Reservoir_IndirectSampleReservoirBuffer",16,vis);
        // Native compute indirect records have 16-byte structured stride. No indirect RT records are fabricated.
        a.buffers["g_DispatchCommandBuffer"] = mpDevice->createStructuredBuffer(16,1,kAmdFlags|ResourceBindFlags::IndirectArg);
        std::vector<uint32_t> seeds(256); for (auto& seed : seeds) seed = mRandom();
        a.buffers["g_RandomSeedBuffer"] = mpDevice->createStructuredBuffer(4,uint32_t(seeds.size()),kAmdFlags,MemoryType::DeviceLocal,seeds.data());
        a.allocatedBytes += 16+uint64_t(seeds.size())*4;
    }
    // Every declared updater stage must compile before the backend is considered initialized.
    // No missing-stage substitution or native full-resolution interpolation/reflection/denoiser.
    if (a.passes.empty())
    {
        auto add = [&](const char* file,const char* entry) { a.passes[entry] = createAmdGI12Pass(file,entry); };
        a.passes["PrepareGBuffer"] = createAmdGI12Pass("AmdGI12Scene.slang","amdGI12PrepareGBuffer",true);
        for (auto entry : {"ClearScreenProbeLists","InitCachedTileLRU","ReprojectScreenProbes","CountScreenProbes","ScatterScreenProbes","SpawnScreenProbes","CompactScreenProbes","PatchScreenProbes","SampleScreenProbes","BlendScreenProbes","ReorderScreenProbes","FilterProbeMask","FilterScreenProbes","ProjectScreenProbes"}) add("AmdGI12Probe.cs.slang",entry);
        for (auto entry : {"PurgeTiles","GenerateUpdateTilesDispatch","UpdateTiles","ResolveCells"}) add("AmdGI12Hash.cs.slang",entry);
        add("AmdGI12Gather.cs.slang","InterpolateScreenProbes");
        add("AmdGI12Light.cs.slang","GenerateQueueDispatch");
        if (mOptions.amdGI12Multibounce) { add("AmdGI12Hash.cs.slang","UpdateMultibounceCellsMain"); add("AmdGI12Hash.cs.slang","CountMultibounceSamples"); }
        for (auto entry : {"ReduceBounds","FinalizeBounds","CalculateBounds","Build"}) add("AmdGI12Light.cs.slang",entry);
        for (auto entry : {"PopulateScreenProbesMain","PopulateCellsMain","GenerateReservoirs"}) add("AmdGI12Light.cs.slang",entry);
        if (mOptions.amdGI12Multibounce) for (auto entry : {"PopulateMultibounceCellsMain","GenerateMultibounceReservoirs"}) add("AmdGI12Light.cs.slang",entry);
    }
    mReallocate = false;
}

void RTXGIDDGI::updateAmdGI12(RenderContext* context, const RenderData& data)
{
    FALCOR_PROFILE(context,"AmdGI12Update");
    auto& a=mAmdGI12;
    auto run=[&](const char* entry,uint3 threads)
    {
        FALCOR_PROFILE(context,entry);
        auto pass=a.passes.at(entry); bindAmdGI12Scene(context,pass,data);
        const uint3 groupSize=pass->getThreadGroupSize();
        FALCOR_CHECK(all(groupSize>uint3(0)), "AMD GI12 {} has an invalid reflected group size.",entry);
        const uint3 groups=(threads+groupSize-uint3(1))/groupSize;
        FALCOR_CHECK(all(groups<=uint3(65535)), "AMD GI12 {} dispatch exceeds D3D group limits: {}.",entry,groups);
        if(a.frame==0) logInfo("AMD GI12 dispatch {} threads={} groupSize={} groups={}",entry,threads,groupSize,groups);
        pass->execute(context,threads);
    };
    auto indirect=[&](const char* entry,uint32_t queue)
    {
        FALCOR_PROFILE(context,entry);
        auto pass=a.passes.at(entry); bindAmdGI12Scene(context,pass,data);
        auto generator=a.passes.at("GenerateQueueDispatch"); bindAmdGI12Scene(context,generator,data);
        auto cb=generator->getRootVar()["AmdGI12DispatchCB"];
        cb["g_AmdGI12Queue"]=queue; cb["g_AmdGI12GroupSize"]=pass->getThreadGroupSize().x;
        generator->execute(context,uint3(1));
        pass->executeIndirect(context,a.buffers.at("g_DispatchCommandBuffer").get());
    };
    auto scan=[&](const char* source,const char* target,uint32_t count,bool sentinel=false)
    {
        auto src=a.buffers.at(std::string("g_ScreenProbes_")+source), dst=a.buffers.at(std::string("g_ScreenProbes_")+target);
        context->copyBufferRegion(dst.get(),0,src.get(),0,uint64_t(count)*4);
        a.scan->execute(context,dst,count,nullptr,sentinel?dst:nullptr,uint64_t(count)*4);
    };
    if (a.reset || mResetPending)
    {
        for (auto& [name,b]:a.buffers) if(name!="g_RandomSeedBuffer") context->clearUAV(b->getUAV().get(),uint4(0));
        a.frame=0; a.previousEye=mpScene->getCamera()->getPosition(); a.previousViewProjection=mpScene->getCamera()->getViewProjMatrix();
        for(uint32_t i=0;i<2;++i)
        {
            for(uint32_t mip=0;mip<a.mipCount;++mip) context->clearUAV(a.textures.at(indexed("mask",i))->getUAV(mip).get(),uint4(~0u));
            context->clearUAV(a.textures.at(indexed("probe",i))->getUAV().get(),uint4(0));
            a.ping=i; run("InitCachedTileLRU",uint3(a.maxProbes,1,1));
        }
        a.ping=0; a.reset=false; mResetPending=false;
    }
    {
    FALCOR_PROFILE(context,"PrepareGBuffer");
    auto prep=a.passes.at("PrepareGBuffer"); bindAmdGI12Scene(context,prep,data); auto root=prep->getRootVar();
    root["AmdGI12PrimaryCB"]["g_AmdGI12AdjustPrimaryNormals"]=mOptions.primaryShadingNormalCorrection && data.getDictionary().getValue(kRenderPassGBufferAdjustShadingNormals,false);
    root["g_AmdGI12DepthOut"]=a.textures.at(indexed("depth",a.ping));
    root["g_AmdGI12GeometryNormalOut"]=a.textures.at(indexed("geometry",a.ping));
    root["g_AmdGI12ShadingNormalOut"]=a.textures.at(indexed("shading",a.ping)); root["g_AmdGI12VelocityOut"]=a.textures.at("velocity");
    prep->execute(context,uint3(a.dimensions,1));
    }
    // Reset only frame queues; hash cells, direct history and indirect accumulation persist.
    for(uint32_t slot:{4u,7u,8u,12u,13u,15u+a.ping}) context->clearUAV(a.hashUint[slot]->getUAV().get(),uint4(0));
    context->clearUAV(a.buffers.at("g_LightSampler_BoundsLength")->getUAV().get(),uint4(0));
    context->clearUAV(a.buffers.at("g_AmdGI12VisibilityFlags")->getUAV().get(),uint4(0));
    if(mOptions.amdGI12Diagnostics) context->clearUAV(a.buffers.at("g_AmdGI12Diagnostics")->getUAV().get(),uint4(0));
    run("ClearScreenProbeLists",uint3(a.maxProbes,1,1)); indirect("PurgeTiles",5);
    run("ReprojectScreenProbes",uint3(a.probeCount*8u,1)); run("CountScreenProbes",uint3(a.maxProbes,1,1));
    scan("ProbeCachedTileListCountBuffer","ProbeCachedTileListIndexBuffer",a.maxProbes);
    indirect("ScatterScreenProbes",6); run("SpawnScreenProbes",uint3(a.maxSpawn,1,1));
    scan("ProbeSpawnScanBuffer","ProbeSpawnIndexBuffer",a.maxSpawn);
    run("CompactScreenProbes",uint3(a.maxSpawn,1,1)); indirect("PatchScreenProbes",7); run("SampleScreenProbes",uint3(a.maxRays,1,1));
    // Inline-ray-query compute uses GPU compact queue counts, never CPU readback.
    indirect("PopulateScreenProbesMain",0);
    if(mOptions.amdGI12Multibounce) indirect("PopulateMultibounceCellsMain",1);
    // Resource tracking inserts UAV ordering between partial/final bounds stages.
    run("ReduceBounds",uint3((2*a.maxRays+15)/16+2,1,1)); run("FinalizeBounds",uint3(256,1,1));
    run("CalculateBounds",uint3(1)); run("Build",uint3(16*64,16,16));
    indirect("GenerateReservoirs",1);
    if(mOptions.amdGI12Multibounce) indirect("GenerateMultibounceReservoirs",2);
    indirect("PopulateCellsMain",3);
    run("GenerateUpdateTilesDispatch",uint3(1));
    {
        FALCOR_PROFILE(context,"UpdateTiles");
        auto updateTiles=a.passes.at("UpdateTiles"); bindAmdGI12Scene(context,updateTiles,data);
        updateTiles->executeIndirect(context,a.buffers.at("g_DispatchCommandBuffer").get());
    }
    if(mOptions.amdGI12Multibounce)
    {
        // Count after UpdateTiles: denominator and H/p numerator share delayed
        // scratch lifetime and are consumed together when the tile next updates.
        indirect("CountMultibounceSamples",1);
        indirect("UpdateMultibounceCellsMain",2);
    }
    indirect("ResolveCells",mOptions.amdGI12Multibounce?4u:3u); run("BlendScreenProbes",uint3(a.maxRays,1,1));
    context->copyResource(a.textures.at(indexed("probe",a.ping^1u)).get(),a.textures.at(indexed("probe",a.ping)).get());
    scan("ProbeCachedTileLRUFlagBuffer","ProbeCachedTileLRUIndexBuffer",a.maxProbes,true);
    run("ReorderScreenProbes",uint3(a.maxProbes,1,1));
    for(uint32_t mip=1;mip<a.mipCount;++mip)
    {
        auto pass=a.passes.at("FilterProbeMask"); bindAmdGI12Scene(context,pass,data); auto r=pass->getRootVar();
        auto mask=a.textures.at(indexed("mask",a.ping));
        r["g_ScreenProbes_InProbeMaskBuffer"].setUav(mask->getUAV(mip-1)); r["g_ScreenProbes_OutProbeMaskBuffer"].setUav(mask->getUAV(mip));
        pass->execute(context,uint3(std::max(a.probeCount.x>>mip,1u),std::max(a.probeCount.y>>mip,1u),1));
    }
    for(uint32_t i=0;i<2;++i)
    {
        FALCOR_PROFILE(context,"FilterScreenProbes");
        auto pass=a.passes.at("FilterScreenProbes"); bindAmdGI12Scene(context,pass,data); auto r=pass->getRootVar();
        r["AmdGI12FrameCB"]["g_BlurDirection"]=i==0?int2(1,0):int2(0,1);
        r["g_ScreenProbes_ProbeBuffer"]=a.textures.at(indexed("probe",i==0?a.ping^1u:a.ping));
        r["g_ScreenProbes_PreviousProbeBuffer"]=a.textures.at(indexed("probe",i==0?a.ping:a.ping^1u));
        pass->execute(context,uint3(a.maxRays,1,1));
    }
    run("ProjectScreenProbes",uint3(a.maxRays,1,1));
    if(mOptions.amdGI12NativeGather) run("InterpolateScreenProbes",uint3(a.dimensions,1));
    a.previousEye=mpScene->getCamera()->getPosition(); a.previousViewProjection=mpScene->getCamera()->getViewProjMatrix();
    ++a.frame; ++mUpdatedFrames; a.ping^=1u;
}

void RTXGIDDGI::bindAmdGI12(const ShaderVar& root)
{
    auto& a = mAmdGI12;
    const auto frame = root.findMember("AmdGI12FrameCB");
    auto set = [&](const char* name, const auto& value)
    {
        auto v = root.findMember(name);
        if (!v.isValid() && frame.isValid()) v = frame.findMember(name);
        if (v.isValid()) v = value;
    };
    // Entry-point specialization removes entire unused resource families. Probe
    // presence with findMember; operator[] deliberately throws on absent fields.
    auto uints = root.findMember("g_HashGridCache_BuffersUint");
    auto uint2s = root.findMember("g_HashGridCache_BuffersUint2");
    auto float4s = root.findMember("g_HashGridCache_BuffersFloat4");
    auto floats = root.findMember("g_HashGridCache_BuffersFloat");
    if (uints.isValid()) for (uint32_t i=0;i<24;++i) uints[i]=a.hashUint[i];
    if (uint2s.isValid()) for (uint32_t i=0;i<3;++i) uint2s[i]=a.hashUint2[i];
    if (float4s.isValid()) for (uint32_t i=0;i<2;++i) float4s[i]=a.hashFloat4[i];
    if (floats.isValid()) floats[0]=a.hashFloat;
    for (auto& [name,b] : a.buffers) if (name.rfind("g_",0) == 0) set(name.c_str(),b);
    auto p = [&](const char* name, const char* base, uint32_t index) { set(name,a.textures.at(indexed(base,index))); };
    p("g_ScreenProbes_ProbeBuffer","probe",a.ping); p("g_ScreenProbes_PreviousProbeBuffer","probe",a.ping^1u);
    p("g_ScreenProbes_ProbeMaskBuffer","mask",a.ping); p("g_ScreenProbes_PreviousProbeMaskBuffer","mask",a.ping^1u); p("g_ScreenProbes_ProbeMask","mask",a.ping);
    set("g_ScreenProbes_ProbeSHBuffer",a.buffers.at(indexed("sh",a.ping))); set("g_ScreenProbes_PreviousProbeSHBuffer",a.buffers.at(indexed("sh",a.ping^1u)));
    set("g_ScreenProbes_ProbeSpawnBuffer",a.buffers.at("spawn0")); set("g_ScreenProbes_PreviousProbeSpawnBuffer",a.buffers.at("spawn1"));
    set("g_ScreenProbes_ProbeCachedTileLRUBuffer",a.buffers.at(indexed("lru",a.ping))); set("g_ScreenProbes_PreviousProbeCachedTileLRUBuffer",a.buffers.at(indexed("lru",a.ping^1u)));
    set("g_ScreenProbes_ProbeCachedTileBuffer",a.textures.at("cached")); set("g_ScreenProbes_ProbeCachedTileIndexBuffer",a.textures.at("cachedIndex"));
    p("g_DepthBuffer","depth",a.ping); p("g_PreviousDepthBuffer","depth",a.ping^1u);
    p("g_GeometryNormalBuffer","geometry",a.ping); p("g_PreviousNormalBuffer","geometry",a.ping^1u); p("g_ShadingNormalBuffer","shading",a.ping);
    set("g_VelocityBuffer",a.textures.at("velocity")); set("g_PreviousDetailsBuffer",a.textures.at("details")); set("g_PrevCombinedIlluminationBuffer",a.textures.at("illumination"));
    set("g_AmdGI12NativeIrradiance",a.textures.at("nativeIrradiance"));
    set("g_NearestSampler",mpSampler); set("g_TextureSampler",mpSampler); set("g_RandomSeedBufferSize",256u);
    bindCommonScaleDiagnostics(root);
    auto experiment=root.findMember("AmdScaleExperimentCB");
    if(experiment.isValid())
    {
        experiment["gAmdCommonScale"]=uint32_t(mOptions.commonScaleEnabled);
        experiment["gAmdCommonMin"]=mOptions.commonMinCell;
        experiment["gAmdCommonFirst"]=mOptions.commonFirstRadius;
        experiment["gAmdUpdateStride"]=mOptions.amdGI12UpdateStride;
    }
    auto camera = mpScene->getCamera(); const auto vp = camera->getViewProjMatrix();
    set("g_Eye",camera->getPosition()); set("g_PreviousEye",a.previousEye); set("g_NearFar",float2(camera->getNearPlane(),camera->getFarPlane()));
    set("g_FrameIndex",a.frame); set("g_BufferDimensions",a.dimensions); set("g_UseDirectLighting",1u); set("g_UseTemporalFeedback",0u);
    set("g_ViewProjection",vp); set("g_ViewProjectionInverse",math::inverse(vp)); set("g_PreviousViewProjection",a.previousViewProjection);
    set("g_PreviousViewProjectionInverse",math::inverse(a.previousViewProjection)); set("g_Reprojection",math::mul(a.previousViewProjection,math::inverse(vp)));
    const float fov = 2.f * std::atan(1.f / camera->getProjMatrix()[1][1]);
    const float pixelScale = std::max(1.f/float(a.dimensions.y),float(a.dimensions.y)/(float(a.dimensions.x)*a.dimensions.x));
    auto s = root.findMember("g_ScreenProbesConstants");
    if (s.isValid()) { s["cell_size"] = std::tan(fov*8.f*pixelScale); s["probe_size"]=8u; s["probe_count"]=a.probeCount; s["probe_mask_mip_count"]=a.mipCount; s["probe_spawn_tile_size"]=16u; s["debug_mode"]=0u; }
    auto h = root.findMember("g_HashGridCacheConstants");
    if (h.isValid())
    {
        float cell = std::tan(fov*32.f*pixelScale);
        h["cell_size"]=cell; h["min_cell_size"]=.1f; h["tile_size"]=cell*8.f; h["tile_cell_ratio"]=8.f;
        h["num_buckets"]=1u<<a.bucketBits; h["num_tiles"]=a.tiles; h["num_cells"]=a.cells; h["num_tiles_per_bucket"]=1u<<a.tileBits;
        const uint32_t sizes[]={8,4,2,1}, cells[]={64,16,4,1}, offsets[]={0,64,80,84};
        for (uint32_t i=0;i<4;++i) { h[indexed("size_tile_mip",i)]=sizes[i]; h[indexed("num_cells_per_tile_mip",i)]=cells[i]; h[indexed("first_cell_offset_tile_mip",i)]=offsets[i]; }
        h["num_cells_per_tile"]=85u; h["buffer_ping_pong"]=a.ping; h["max_sample_count"]=16.f;
        h["discard_multibounce_ray_probability"]=.7f; h["max_multibounce_sample_count"]=16.f;
        h["debug_mip_level"]=0u; h["debug_propagate"]=0u; h["debug_max_cell_decay"]=50u;
        h["debug_bucket_occupancy_histogram_size"]=1u; h["debug_bucket_overflow_histogram_size"]=1u; h["debug_mode"]=0u;
    }
    set("g_AmdGI12HasEnvironment",uint32_t(mpScene->useEnvLight())); set("g_AmdGI12UseEmissiveLights",uint32_t(mpScene->useEmissiveLights()));
    auto lightConstants=root.findMember("g_LightSampler_Constants");
    if (lightConstants.isValid()) { lightConstants["maxCellsPerAxis"]=16u; lightConstants["maxNumLightsPerCell"]=64u; }
}
void RTXGIDDGI::bindAmdGI12Scene(RenderContext* context, const ref<ComputePass>& pass, const RenderData& data)
{
    if (!pass->hasVars()) pass->setVars(ProgramVars::create(mpDevice,pass->getProgram().get()));
    auto root=pass->getRootVar(); bindAmdGI12(root);
    auto scene=root.findMember("gScene");
    if (scene.isValid()) mpScene->bindShaderDataForRaytracing(context,scene,0);
    mpSampleGenerator->bindShaderData(root);
    auto vbuffer=root.findMember("gVBuffer");
    if (vbuffer.isValid()) vbuffer=data.getTexture("vbuffer");
}
