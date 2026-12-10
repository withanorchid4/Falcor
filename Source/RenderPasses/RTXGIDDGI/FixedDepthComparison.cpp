// Identical primary-light temporal treatment for the two mature FG comparisons.
#include "RTXGIDDGI.h"

void RTXGIDDGI::prepareComparisonDirect(RenderContext* context, uint2 dim)
{
    auto& d=mComparisonDirectState;
    if(any(d.dim!=dim) || !d.lighting[0])
    {
        d.dim=dim; d.reset=true;
        const auto flags=ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess;
        for(uint32_t i=0;i<2;++i)
        {
            d.lighting[i]=mpDevice->createTexture2D(dim.x,dim.y,ResourceFormat::RGBA32Float,1,1,nullptr,flags);
            d.geometry[i]=mpDevice->createTexture2D(dim.x,dim.y,ResourceFormat::RGBA32Float,1,1,nullptr,flags);
            d.signature[i]=mpDevice->createTexture2D(dim.x,dim.y,ResourceFormat::RG32Uint,1,1,nullptr,flags);
        }
    }
    if(d.reset || d.epoch!=mGatherMethodEpoch)
    {
        d.valid=false; d.reset=false; d.epoch=mGatherMethodEpoch; d.ping=0;
        d.previousViewProj=mpScene->getCamera()->getViewProjMatrix();
        d.previousView=mpScene->getCamera()->getViewMatrix();
        for(uint32_t i=0;i<2;++i) { context->clearTexture(d.lighting[i].get()); context->clearTexture(d.geometry[i].get()); context->clearUAV(d.signature[i]->getUAV().get(),uint4(0)); }
    }
}
void RTXGIDDGI::bindComparisonDirect(const ShaderVar& root)
{
    auto& d=mComparisonDirectState;
    auto cb=root["ComparisonDirectCB"];
    cb["gDirectValid"]=d.valid;
    cb["gDirectStationary"]=d.previousViewProj==mpScene->getCamera()->getViewProjMatrix();
    cb["gDirectPreviousViewProj"]=d.previousViewProj; cb["gDirectPreviousView"]=d.previousView;
    root["gDirectHistory"]=d.lighting[d.ping^1u]; root["gDirectHistoryOut"]=d.lighting[d.ping];
    root["gDirectSignature"]=d.signature[d.ping^1u]; root["gDirectSignatureOut"]=d.signature[d.ping];
    root["gDirectGeometry"]=d.geometry[d.ping^1u]; root["gDirectGeometryOut"]=d.geometry[d.ping];
}
void RTXGIDDGI::executeComparisonDirect(RenderContext* context,const RenderData& data)
{
    FALCOR_PROFILE(context,"ComparisonDirectTemporal");
    bindRayProgram(mComparisonDirect,data);
    mpScene->bindShaderData(mComparisonDirect.compute->getRootVar()["gScene"]);
    mComparisonDirect.compute->execute(context,uint3(data.getDefaultTextureDims(),1));
    auto& d=mComparisonDirectState;
    d.previousViewProj=mpScene->getCamera()->getViewProjMatrix(); d.previousView=mpScene->getCamera()->getViewMatrix();
    d.ping^=1u; d.valid=true;
}
