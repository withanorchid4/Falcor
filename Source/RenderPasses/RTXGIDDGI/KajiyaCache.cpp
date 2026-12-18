#include "RTXGIDDGI.h"
#include <cmath>

// Embark kajiya ircache.rs, pinned 9fdec0f074f9f822d395f9cfd041b58749e32303.
// Copyright (c) 2019 Embark Studios. MIT notice in external/kajiya/LICENSE-MIT.
namespace { constexpr uint32_t kEntries=65536, kCells=32*32*32*12; }
void RTXGIDDGI::bindKajiya(const ShaderVar& root)
{
    root["gKjMeta"]=mpKjMeta;root["gKjGrid"]=mpKjGrid[mKjGridIndex];
    root["gKjCell"]=mpKjCell;root["gKjLife"]=mpKjLife;root["gKjPool"]=mpKjPool;
    root["gKjVotes"]=mpKjVotes;root["gKjActive"]=mpKjActive;root["gKjReady"]=mpKjReady;
    root["gKjSpatial"]=mpKjSpatial;root["gKjProposal"]=mpKjProposal;root["gKjSH"]=mpKjSH;
    root["gKjAux"]=mpKjAux;root["gKjStats"]=mpKjStats;
    bindCommonScaleDiagnostics(root);
    auto cb=root["KajiyaCB"];cb["gKjCenter"]=mpScene->getCamera()->getPosition();cb["gKjFrame"]=mKjFrames;cb["gKjLinearSH"]=uint32_t(mOptions.kajiyaLinearSH);cb["gKjMutationEnabled"]=uint32_t(mOptions.update);
    cb["gKjCommonScale"]=uint32_t(mOptions.commonScaleEnabled);
    cb["gKjMinCell"]=mOptions.commonScaleEnabled ? mOptions.commonMinCell : .02f;
    cb["gKjFirstRadius"]=mOptions.commonFirstRadius;
    cb["gKjUpdateStride"]=mOptions.kajiyaUpdateStride;
    cb["gKjFreshSamples"]=mOptions.kajiyaSamplesPerFrame;
    cb["gKjValidationSamples"]=mOptions.kajiyaValidationSamplesPerFrame;
    for(uint32_t c=0;c<12;++c) { cb["gKjOrigin"][c]=int4(mKjOrigin[c],0);cb["gKjScroll"][c]=int4(mKjScroll[c],0); }
}
void RTXGIDDGI::prepareKajiya(RenderContext* context)
{
    auto flags=ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess;
    if(!mpKjMeta)
    {
        // RWByteAddressBuffer requires raw views (zero structured stride).
        mpKjMeta=mpDevice->createBuffer(32,flags,MemoryType::DeviceLocal);
        for(auto& grid:mpKjGrid)grid=mpDevice->createBuffer(size_t(kCells)*8,flags,MemoryType::DeviceLocal);
        auto u=[&](){return mpDevice->createStructuredBuffer(4,kEntries,flags);};
        auto v=[&](uint32_t count){return mpDevice->createStructuredBuffer(16,count,flags);};
        mpKjCell=u();mpKjLife=u();mpKjPool=u();mpKjVotes=u();mpKjActive=u();mpKjReady=u();mpKjOccupancy=u();
        mpKjSpatial=v(kEntries);mpKjProposal=v(kEntries);mpKjSH=v(kEntries*3);mpKjAux=v(kEntries*64);
        mpKjBlockSums=mpDevice->createStructuredBuffer(4,256,flags);mpKjStats=mpDevice->createStructuredBuffer(4,9,flags);
        mKjReset=true;
    }
    if(!mpDiagnostics)mpDiagnostics=mpDevice->createStructuredBuffer(4,4,flags);
    mReallocate=false;
    if(!mpKjLifecycle[0])
    {
        const char* names[]={"initialize","scroll","age","scanBlocks","scanSums","compact","resetEntries","sumIrradiance"};
        DefineList defines = {{"KAJIYA_DIAGNOSTICS", mOptions.kajiyaDiagnostics ? "1" : "0"}};
        for(uint32_t i=0;i<8;++i)mpKjLifecycle[i]=ComputePass::create(mpDevice,"RenderPasses/RTXGIDDGI/KajiyaCache.cs.slang",names[i],defines);
        buildRayProgram(mKjAccessibility,"RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang","kajiyaAccessibility");
        buildRayProgram(mKjValidate,"RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang","kajiyaValidate");
        buildRayProgram(mKjTrace,"RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang","kajiyaTraceFresh");
    }
    // Match every lifecycle variant to the shared RT programs, including paused frames.
    for (auto& pass : mpKjLifecycle)
        if (pass->getProgram()->addDefine("KAJIYA_DIAGNOSTICS", mOptions.kajiyaDiagnostics ? "1" : "0"))
            pass->setVars(nullptr);
    if (mOptions.kajiyaDiagnostics && !mKjDiagnosticsEnabled)
        context->clearUAV(mpKjStats->getUAV().get(),uint4(0));
    mKjDiagnosticsEnabled = mOptions.kajiyaDiagnostics;
    const bool reset=mKjReset||mResetPending;
    if(reset)
    {
        for(auto b:{mpKjMeta,mpKjGrid[0],mpKjGrid[1],mpKjCell,mpKjLife,mpKjPool,mpKjVotes,mpKjActive,mpKjReady,mpKjSpatial,mpKjProposal,mpKjSH,mpKjAux,mpDiagnostics})
            context->clearUAV(b->getUAV().get(),uint4(0));
        if (mOptions.kajiyaDiagnostics) context->clearUAV(mpKjStats->getUAV().get(),uint4(0));
        mKjGridIndex=0;mKjFrames=0;mUpdatedFrames=0;
        auto root=mpKjLifecycle[0]->getRootVar();bindKajiya(root);mpKjLifecycle[0]->execute(context,uint3(kEntries,1,1));
        mKjReset=mResetPending=false;
    }
    float3 eye=mpScene->getCamera()->getPosition();
    for(uint32_t c=0;c<12;++c)
    {
        float d=(mOptions.commonScaleEnabled ? mOptions.commonMinCell : .02f)*float(1u<<c);
        int3 origin=int3(std::floor(eye.x/d),std::floor(eye.y/d),std::floor(eye.z/d))-int3(16);
        mKjScroll[c]=reset?int3(0):origin-mKjOrigin[c];mKjOrigin[c]=origin;
    }
    // Scroll is required even when lighting updates are paused; never invalidate for ordinary camera motion.
    if(!reset)
    {
        auto pass=mpKjLifecycle[1];bindKajiya(pass->getRootVar());pass->getRootVar()["gKjGridNext"]=mpKjGrid[mKjGridIndex^1u];
        pass->execute(context,uint3(32,32,32*12));mKjGridIndex^=1u;
    }
}
void RTXGIDDGI::updateKajiya(RenderContext* context,const RenderData& data)
{
    FALCOR_PROFILE(context,"KajiyaUpdate");
    if (mOptions.kajiyaDiagnostics) context->clearUAV(mpKjStats->getUAV().get(),uint4(0));
    auto run=[&](uint32_t stage,uint32_t threads)
    {
        auto pass=mpKjLifecycle[stage];auto root=pass->getRootVar();bindKajiya(root);
        root["gKjOccupancy"]=mpKjOccupancy;root["gKjBlockSums"]=mpKjBlockSums;
        pass->execute(context,uint3(threads,1,1));
    };
    run(2,kEntries);run(3,kEntries);run(4,256);run(5,kEntries);run(6,kEntries);
    // Keep stages sequential: ParameterBlock::prepareResource() inserts per-resource
    // UAV ordering at every Compute/RT dispatch. No blanket barriers or write_no_sync.
    // Intra-dispatch precise feedback still reads live aux UAVs.
    // Known platform difference: Falcor has no indirect RT API here, so dispatch
    // fixed capacity and reject inactive lanes in-shader; never read active count to CPU.
    auto trace=[&](RayProgram& ray,uint32_t samples)
    {
        bindRayProgram(ray,data);mpScene->raytrace(context,ray.program.get(),ray.vars,uint3(kEntries*samples,1,1));
    };
    trace(mKjAccessibility,16);
    trace(mKjValidate,mOptions.kajiyaValidationSamplesPerFrame);
    trace(mKjTrace,mOptions.kajiyaSamplesPerFrame);
    run(7,kEntries);
    ++mKjFrames;++mUpdatedFrames;
}
