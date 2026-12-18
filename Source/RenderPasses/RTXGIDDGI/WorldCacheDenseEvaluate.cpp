#include "RTXGIDDGI.h"
#include <cmath>
#include <iomanip>
#include <sstream>

ref<Texture> RTXGIDDGI::evaluateWorldCache(uint32_t samples, uint32_t width, uint32_t height, uint32_t sequence, const std::string& outputPath)
{
    FALCOR_CHECK(mOptions.worldCache && !mOptions.sharc && !mOptions.kajiya, "evaluateWorldCache requires the WorldCache backend; use evaluateCache for SHaRC/Kajiya.");
    return evaluateCache(samples, width, height, sequence, outputPath);
}

ref<Texture> RTXGIDDGI::evaluateCache(uint32_t samples, uint32_t width, uint32_t height, uint32_t sequence, const std::string& outputPath)
{
    FALCOR_CHECK(!mOptions.worldCacheSplitView, "Dense evaluation only supports single-view keys.");
    FALCOR_CHECK(mpScene && (mOptions.worldCache || mOptions.kajiya || mOptions.sharc), "evaluateCache requires WC, SHaRC or Kajiya and a scene.");
    const uint32_t backend = mOptions.kajiya ? 2u : (mOptions.sharc ? 1u : 0u);
    if (backend == 1u) FALCOR_CHECK(mpSharcHash && mpSharcResolved && mWorldCacheFrames > 0 && !mWorldCacheReset, "Train a normal SHaRC frame before evaluating.");
    if (backend == 2u) FALCOR_CHECK(mpKjGrid[mKjGridIndex] && mpKjSH && mKjFrames > 0 && !mKjReset, "Train a normal Kajiya frame before evaluating.");
    if (backend == 0u) FALCOR_CHECK(mpWCKeys && mpWCLighting && mWorldCacheFrames > 0 && !mWorldCacheReset, "Train a normal WorldCache frame before evaluating.");
    FALCOR_CHECK(!mpScene->hasProceduralGeometry(), "Dense WorldCache prototype supports triangle meshes only.");
    FALCOR_CHECK(!mOptions.commonScaleEnabled, "Dense WorldCache prototype requires native WorldCache scale (commonScaleEnabled=false).");
    if (mpScene->useAnalyticLights())
        for (uint32_t i = 0; i < mpScene->getLightCount(); ++i)
            FALCOR_CHECK(mpScene->getLight(i)->getType() == LightType::Point || mpScene->getLight(i)->getType() == LightType::Directional,
                "Dense WorldCache exact analytic fallback supports only point and directional lights.");
    FALCOR_CHECK(samples > 0 && samples <= 65536 && width > 0 && height > 0 && width <= 16384 && height <= 16384, "Invalid dense evaluation dimensions or sample count.");
    // No execute(), prepareWorldCache(), updateWorldCache(), reset, temporal history or training allocations here.
    // Reuse the program across per-frame measurements. Scene changes invalidate it.
    auto defines = mpScene->getSceneDefines();
    defines.add("USE_ANALYTIC_LIGHTS", mpScene->useAnalyticLights() ? "1" : "0");
    defines.add("WC_ADAPTIVE", useAdaptiveLOD(mOptions) ? "1" : "0");
    defines.add("DENSE_CACHE", std::to_string(backend));
    defines.add("DENSE_SHARC_COMPACT", mOptions.sharcCompact ? "1" : "0");
    if (!mpDenseCacheEvaluation || mpDenseCacheEvaluation->getProgram()->getDefines() != defines)
    {
        ProgramDesc desc;
        desc.addShaderModules(mpScene->getShaderModules());
        desc.addShaderLibrary("RenderPasses/RTXGIDDGI/WorldCacheDenseEvaluate.cs.slang").csEntry("main");
        desc.addTypeConformances(mpScene->getTypeConformances());
        mpDenseCacheEvaluation = ComputePass::create(mpDevice, desc, defines, true);
    }
    auto pass = mpDenseCacheEvaluation;
    logInfo("WorldCacheDenseEvaluate: bind scene and read-only cache");
    auto context = mpDevice->getRenderContext();
    auto root = pass->getRootVar();
    mpScene->bindShaderDataForRaytracing(context, root["gScene"], 0);
    if (backend == 0u) { root["gKeys"] = mpWCKeys; root["gLighting"] = mpWCLighting; }
    else if (backend == 1u) { root["gSharcHashRead"] = mpSharcHash; root["gSharcResolvedRead"] = mpSharcResolved; }
    else
    {
        root["gKjGridRead"] = mpKjGrid[mKjGridIndex]; root["gKjReadyRead"] = mpKjReady; root["gKjSHRead"] = mpKjSH;
    }
    auto output = mpDevice->createTexture2D(width, height, ResourceFormat::RGBA32Float, 1, 1, nullptr,
        ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
    auto fallbackOutput = mpDevice->createTexture2D(width, height, ResourceFormat::RGBA32Float, 1, 1, nullptr,
        ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
    auto coverage = mpDevice->createTexture2D(width, height, ResourceFormat::R32Float, 1, 1, nullptr,
        ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
    root["gOutput"] = output;
    root["gFallbackOutput"] = fallbackOutput;
    root["gCoverage"] = coverage;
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
    auto cb = root["EvaluateCB"];
    cb["gDim"] = uint2(width, height); cb["gSamples"] = samples; cb["gSequence"] = sequence;
    cb["gCamera"] = backend == 0u ? mWCCacheOrigin : camera; cb["gDistanceScaleSq"] = 4.f / (first * first);
    cb["gSharcScale"] = mOptions.sharcSceneScale;
    cb["gSharcLevelBias"] = 1.f - std::log2(.025f * mOptions.sharcSceneScale);
    cb["gKjLinearSH"] = uint32_t(mOptions.kajiyaLinearSH);
    for (uint32_t c = 0; c < 12; ++c) cb["gKjOrigin"][c] = int4(mKjOrigin[c], 0);
    cb["gSnappedCamera"] = snapped; cb["gMinCell"] = cell; cb["gSnappedCell"] = coord;
    cb["gSize"] = backend == 1u ? uint32_t(mpSharcHash->getElementCount()) : uint32_t(1u << 20);
    cb["gTraceDistance"] = mOptions.worldCacheTraceDistance;
    logInfo("WorldCacheDenseEvaluate: dispatch {}x{} samples={} sequence={}", width, height, samples, sequence);
    pass->execute(context, uint3(width, height, 1));
    pass->setVars(nullptr); // Release bound cache and output resources between measurements.
    context->uavBarrier(output.get());
    if (!outputPath.empty())
    {
        const std::filesystem::path path(outputPath);
        const auto sidecar = [&](const char* suffix) { return path.parent_path() / (path.stem().string() + suffix + ".exr"); };
        output->captureToFile(0, 0, path, Bitmap::FileFormat::ExrFile, Bitmap::ExportFlags::ExportAlpha, false);
        fallbackOutput->captureToFile(0, 0, sidecar("-fallback"), Bitmap::FileFormat::ExrFile, Bitmap::ExportFlags::ExportAlpha, false);
        coverage->captureToFile(0, 0, sidecar("-coverage"), Bitmap::FileFormat::ExrFile, Bitmap::ExportFlags::None, false);
    }
    logInfo("WorldCacheDenseEvaluate: completed output={}", outputPath);
    return output;
}

Properties RTXGIDDGI::getWorldCacheFingerprint() const
{
    // Explicit opt-in CPU readback. No cache UAV binding, clearing or diagnostic dispatch.
    Properties result;
    result["frame"] = mFrame;
    result["worldCacheFrames"] = mWorldCacheFrames;
    result["updatedFrames"] = mUpdatedFrames;
    result["maxIntensity"] = mOptions.worldCacheMaxIntensity;
    result["kajiyaFrames"] = mKjFrames; result["kajiyaGridIndex"] = mKjGridIndex;
    result["worldCacheReset"] = mWorldCacheReset; result["kajiyaReset"] = mKjReset;
    result["resetPending"] = mResetPending;
    for (uint32_t axis = 0; axis < 3; ++axis)
    {
        result["sharcPreviousCamera" + std::to_string(axis)] = mSharcPreviousCamera[axis];
        for (uint32_t c = 0; c < 12; ++c)
        {
            const auto suffix = std::to_string(c) + "_" + std::to_string(axis);
            result["kajiyaOrigin" + suffix] = mKjOrigin[c][axis];
            result["kajiyaScroll" + suffix] = mKjScroll[c][axis];
        }
    }
    auto hash = [&](const char* name, const ref<Buffer>& buffer)
    {
        if (!buffer) { result[name] = std::string("absent"); return; }
        logInfo("WorldCacheFingerprint: read {} bytes={}", name, buffer->getSize());
        std::vector<uint8_t> bytes(buffer->getSize());
        buffer->getBlob(bytes.data(), 0, bytes.size());
        logInfo("WorldCacheFingerprint: read completed {}", name);
        uint64_t value = 14695981039346656037ull;
        for (uint8_t byte : bytes) { value ^= byte; value *= 1099511628211ull; }
        std::ostringstream text;
        text << std::hex << std::setfill('0') << std::setw(16) << value;
        result[name] = text.str();
    };
    if (mpWCAdaptiveHistory) hash("adaptiveHistory", mpWCAdaptiveHistory);
    hash("keys", mpWCKeys); hash("state", mpWCState); hash("lighting", mpWCLighting);
    hash("accumulation", mpWCAccumulation); hash("stats", mpWCStats);
    hash("diagnostics", mpDiagnostics); hash("commonScaleStats", mpCommonScaleStats);
    hash("lightGridCount", mpWCLightGridCount); hash("lightGridIndices", mpWCLightGridIndices);
    hash("sharcHash", mpSharcHash); hash("sharcAccum", mpSharcAccum);
    hash("sharcResolved", mpSharcResolved); hash("sharcStats", mpSharcStats);
    hash("kajiyaMeta", mpKjMeta); hash("kajiyaGrid0", mpKjGrid[0]); hash("kajiyaGrid1", mpKjGrid[1]);
    hash("kajiyaCell", mpKjCell); hash("kajiyaLife", mpKjLife); hash("kajiyaPool", mpKjPool);
    hash("kajiyaVotes", mpKjVotes); hash("kajiyaActive", mpKjActive); hash("kajiyaReady", mpKjReady);
    hash("kajiyaSpatial", mpKjSpatial); hash("kajiyaProposal", mpKjProposal); hash("kajiyaSH", mpKjSH);
    hash("kajiyaAux", mpKjAux); hash("kajiyaStats", mpKjStats);
    hash("kajiyaOccupancy", mpKjOccupancy); hash("kajiyaBlockSums", mpKjBlockSums);
    return result;
}
