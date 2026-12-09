#include "DDGIReconstruct.h"

DDGIReconstruct::DDGIReconstruct(ref<Device> device, const Properties& props) : RenderPass(device)
{
    for (const auto& [key, value] : props)
    {
        if (key == "prepare") mPrepare = value;
        else if (key == "completedColorKey") mColorModeKey = value.operator std::string();
        else FALCOR_THROW("Unknown DDGIReconstruct property '{}'.", key);
    }
    mpPass = ComputePass::create(mpDevice, "RenderPasses/RTXGIDDGI/DDGIReconstruct.cs.slang", mPrepare ? "prepare" : "resolve");
}
Properties DDGIReconstruct::getProperties() const { Properties p; p["prepare"] = mPrepare; p["completedColorKey"] = mColorModeKey; return p; }
RenderPassReflection DDGIReconstruct::reflect(const CompileData& data)
{
    RenderPassReflection r;
    r.addInput("depth", "Full-resolution linear depth");
    if (mPrepare)
    {
        r.addInput("normalRoughness", "Full-resolution NRD normal roughness material ID");
        r.addInput("motion", "Full-resolution world motion");
        const uint2 size = max(data.defaultTexDims / uint2(2), uint2(1));
        r.addOutput("halfDepth", "Decimated depth").format(ResourceFormat::RG32Float).texture2D(size.x,size.y);
        r.addOutput("halfNormalRoughness", "Decimated NRD guide").format(ResourceFormat::RGBA16Float).texture2D(size.x,size.y);
        r.addOutput("halfMotion", "Decimated world motion").format(ResourceFormat::RGBA32Float).texture2D(size.x,size.y);
    }
    else
    {
        for (const char* name : {"normal", "diffuse", "specular", "diffuseReflectance", "specularReflectance", "direct"}) r.addInput(name,name);
        if (!mColorModeKey.empty()) r.addInput("completedColor", "Already resolved full-resolution GI color");
        r.addOutput("color", "Full-resolution reconstructed lighting").format(ResourceFormat::RGBA32Float);
    }
    return r;
}
void DDGIReconstruct::execute(RenderContext* context, const RenderData& data)
{
    if (!mPrepare && !mColorModeKey.empty() && data.getDictionary().getValue(mColorModeKey, false))
    {
        const auto source = data.getTexture("completedColor");
        const auto output = data.getTexture("color");
        FALCOR_CHECK(source->getWidth() == output->getWidth() && source->getHeight() == output->getHeight(), "Completed GI color must be full resolution.");
        context->blit(source->getSRV(0, 1, 0, 1), output->getRTV(0, 0, 1));
        return;
    }
    auto root=mpPass->getRootVar();
    root["GatherPhase"]["gGatherOffset"] = data.getDictionary().getValue("RTXGIDDGI.gatherOffset", uint2(0));
    auto bind=[&](const char* name) { root[name]=data.getTexture(name); };
    bind("depth");
    if (mPrepare)
    {
        for (const char* name : {"normalRoughness", "motion", "halfDepth", "halfNormalRoughness", "halfMotion"}) bind(name);
        auto output=data.getTexture("halfDepth");
        mpPass->execute(context,output->getWidth(),output->getHeight());
    }
    else
    {
        for (const char* name : {"normal", "diffuse", "specular", "diffuseReflectance", "specularReflectance", "direct", "color"}) bind(name);
        auto output=data.getTexture("color");
        mpPass->execute(context,output->getWidth(),output->getHeight());
    }
}
