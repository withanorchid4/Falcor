#include "RTXGIDDGI.h"
#include "DDGIReconstruct.h"
#include "RenderGraph/RenderPassHelpers.h"
#include "RenderGraph/RenderPassStandardFlags.h"
#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable : 4515) // SDK headers intentionally include shared types inside namespace rtxgi.
#endif
#include <rtxgi/ddgi/DDGIVolume.h>
#ifdef _MSC_VER
#pragma warning(pop)
#endif
#include <cmath>
#include <cstring>
#include <limits>

namespace
{
const char kRayShader[] = "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang";
const char kWrcShader[] = "RenderPasses/RTXGIDDGI/WorldRadianceCache.rt.slang";
const char kWrcComputeShader[] = "RenderPasses/RTXGIDDGI/WorldRadianceCache.cs.slang";
const char kWrcDebugShader[] = "RenderPasses/RTXGIDDGI/WorldRadianceCacheDebug.slang";
const ChannelList kInputs = {
    {"vbuffer", "gVBuffer", "Camera surface visibility"},
    {"viewW", "gViewW", "Camera view direction", true},
    {"mvec", "gMotionVectors", "Screen-space motion vectors (optional)", true},
    {"mvecW", "gLspMotionW", "World-space motion for Screen Probe history validation", true},
    {"rtdgiOcclusion", "gKrtOcclusion", "RTDGI AO visibility: 1 open, 0 occluded (optional, default 1)", true},
    {"directLighting", "gDirectLighting", "External direct lighting including emission and background (RTXDI)", true},
};
const ChannelList kOutputs = {
    {"surfaceCache", "gSurfaceCache", "Read-only WorldCache radiance at the visible primary surface (miss = black)", true, ResourceFormat::RGBA32Float},
    {"restirDebug", "gRestirDebug", "Temporal M, spatial M, integration sample count", true, ResourceFormat::RGBA32Float},
    {"color", "gOutputColor", "Direct light, emission, and dynamic DDGI", false, ResourceFormat::RGBA32Float},
    {"indirect", "gOutputIndirect", "Probe diffuse or total final-gather contribution", true, ResourceFormat::RGBA32Float},
    {"gatherDiffuse", "gOutputGatherDiffuse", "Final-gather diffuse reflection", true, ResourceFormat::RGBA32Float},
    {"gatherSpecular", "gOutputGatherSpecular", "Final-gather specular reflection", true, ResourceFormat::RGBA32Float},
    {"diffuseRadianceHitDist", "gDiffuseRadianceHitDist", "Final gather NRD diffuseRadianceHitDist", true, ResourceFormat::RGBA32Float},
    {"specularRadianceHitDist", "gSpecularRadianceHitDist", "Final gather NRD specularRadianceHitDist", true, ResourceFormat::RGBA32Float},
    {"diffuseReflectance", "gDiffuseReflectance", "Final gather NRD diffuseReflectance", true, ResourceFormat::RGBA32Float},
    {"specularReflectance", "gSpecularReflectance", "Final gather NRD specularReflectance", true, ResourceFormat::RGBA32Float},
    {"unfilteredColor", "gUnfilteredColor", "Final gather NRD unfilteredColor", true, ResourceFormat::RGBA32Float},
};
const ResourceBindFlags kTextureFlags = ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess;

void registerBindings(pybind11::module& module)
{
    pybind11::class_<RTXGIDDGI, RenderPass, ref<RTXGIDDGI>> pass(module, "RTXGIDDGI");
    pass.def("reset", &RTXGIDDGI::reset);
    pass.def("evaluateWorldCache", &RTXGIDDGI::evaluateWorldCache, pybind11::arg("samples") = 64u, pybind11::arg("width") = 320u,
        pybind11::arg("height") = 180u, pybind11::arg("sequence") = 0u, pybind11::arg("outputPath") = "");
    pass.def("evaluateCache", &RTXGIDDGI::evaluateCache, pybind11::arg("samples") = 64u, pybind11::arg("width") = 320u,
        pybind11::arg("height") = 180u, pybind11::arg("sequence") = 0u, pybind11::arg("outputPath") = "");
    pass.def("benchmarkCacheQueries", [](RTXGIDDGI& self, uint32_t width, uint32_t height, uint32_t samples, uint32_t sequence,
        uint32_t warmups, uint32_t repetitions, uint32_t batch) {
        return self.benchmarkCacheQueries(width, height, samples, sequence, warmups, repetitions, batch).toPython();
    }, pybind11::arg("width") = 320u, pybind11::arg("height") = 180u, pybind11::arg("samples") = 64u,
        pybind11::arg("sequence") = 0u, pybind11::arg("warmups") = 8u, pybind11::arg("repetitions") = 21u, pybind11::arg("batch") = 8u);
    pass.def_property_readonly("cacheResourceStats", [](const RTXGIDDGI& self) { return self.getCacheResourceStats().toPython(); });
    pass.def_property_readonly("cacheFingerprint", [](const RTXGIDDGI& self) { return self.getWorldCacheFingerprint().toPython(); });
    pass.def_property_readonly("worldCacheFingerprint", [](const RTXGIDDGI& self) { return self.getWorldCacheFingerprint().toPython(); });
    pass.def_property_readonly("updatedFrames", &RTXGIDDGI::getUpdatedFrames);
    pass.def_property_readonly("status", &RTXGIDDGI::getStatus);
    pass.def_property_readonly("capture_pipeline_stats", [](const RTXGIDDGI& self) { return self.getProbePipelineStats().toPython(); });
    pass.def_property_readonly("capture_stats", [](const RTXGIDDGI& self) { return self.getProbeCaptureStats().toPython(); });
    pass.def_property_readonly("stats", [](const RTXGIDDGI& self) { return self.getStats().toPython(); });
    pass.def("get_gather_diagnostic_texture", &RTXGIDDGI::getGatherDiagnosticTexture,
        "Read an existing internal texture for offline gather diagnosis; does not enable or alter rendering stages.");
    pass.def("get_gather_diagnostic_buffer", &RTXGIDDGI::getGatherDiagnosticBuffer,
        "Read an existing internal buffer for offline gather diagnosis; does not alter rendering stages.");
}
}

extern "C" FALCOR_API_EXPORT void registerPlugin(Falcor::PluginRegistry& registry)
{
    registry.registerClass<RenderPass, RTXGIDDGI>();
    registry.registerClass<RenderPass, DDGIReconstruct>();
    ScriptBindings::registerBinding(registerBindings);
}

RTXGIDDGI::RTXGIDDGI(ref<Device> device, const Properties& properties) : RenderPass(device)
{
    mpDevice->requireD3D12();
    setProperties(properties);
    mpSampleGenerator = SampleGenerator::create(mpDevice, SAMPLE_GENERATOR_UNIFORM);
    Sampler::Desc sampler;
    sampler.setFilterMode(TextureFilteringMode::Linear, TextureFilteringMode::Linear, TextureFilteringMode::Point);
    sampler.setAddressingMode(TextureAddressingMode::Clamp, TextureAddressingMode::Clamp, TextureAddressingMode::Clamp);
    mpSampler = mpDevice->createSampler(sampler);
}

Properties RTXGIDDGI::getProperties() const
{
    Properties p;
    p["worldCache"] = mOptions.worldCache;
    p["hashCacheDebugView"] = mOptions.hashCacheDebugView;
    p["cacheIndirectOnly"] = mOptions.cacheIndirectOnly;
    p["worldCacheMixedVariance"] = mOptions.worldCacheMixedVariance;
    p["worldCacheAdaptiveLOD"] = mOptions.worldCacheAdaptiveLOD;
    p["worldCacheAdaptiveLevels"] = mOptions.worldCacheAdaptiveLevels;
    p["worldCacheAdaptiveMinCell"] = mOptions.worldCacheAdaptiveMinCell;
    p["worldCacheDirectVariance"] = mOptions.worldCacheDirectVariance;
    p["worldCacheNormalVariance"] = mOptions.worldCacheNormalVariance;
    p["diffuseHitLightingMode"] = std::string(diffuseHitLightingName(diffuseHitLighting(mOptions)));
    p["worldCacheNearHitCells"] = mOptions.worldCacheNearHitCells;
    p["sharc"] = mOptions.sharc;
    p["amdGI12"] = mOptions.amdGI12;
    p["amdGI12NativeGather"] = mOptions.amdGI12NativeGather;
    p["amdGI12Diagnostics"] = mOptions.amdGI12Diagnostics;
    p["amdGI12Resampling"] = mOptions.amdGI12Resampling; p["amdGI12Multibounce"] = mOptions.amdGI12Multibounce; p["amdGI12Feedback"] = mOptions.amdGI12Feedback;
    p["amdGI12BucketBits"] = mOptions.amdGI12BucketBits; p["amdGI12TilesPerBucketBits"] = mOptions.amdGI12TilesPerBucketBits;
    p["kajiya"] = mOptions.kajiya;
    p["kajiyaDiagnostics"] = mOptions.kajiyaDiagnostics;
    p["kajiyaLinearSH"] = mOptions.kajiyaLinearSH;
    p["sharcCompact"] = mOptions.sharcCompact;
    p["sharcLocalOnlyGather"] = mOptions.sharcLocalOnlyGather;
    p["commonCacheGather"] = mOptions.commonCacheGather;
    p["commonScaleDiagnostics"] = mOptions.commonScaleDiagnostics;
    p["commonScaleEnabled"] = mOptions.commonScaleEnabled;
    p["preserveLightHistory"] = mOptions.preserveLightHistory;
    p["commonMinCell"] = mOptions.commonMinCell;
    p["commonFirstRadius"] = mOptions.commonFirstRadius;
    p["sharcUpdateDownsample"] = mOptions.sharcUpdateDownsample;
    p["kajiyaUpdateStride"] = mOptions.kajiyaUpdateStride;
    p["kajiyaSamplesPerFrame"] = mOptions.kajiyaSamplesPerFrame;
    p["kajiyaValidationSamplesPerFrame"] = mOptions.kajiyaValidationSamplesPerFrame;
    p["amdGI12UpdateStride"] = mOptions.amdGI12UpdateStride;
    p["sharcSceneScale"] = mOptions.sharcSceneScale;
    p["hoistNormalOct"] = mOptions.hoistNormalOct;
    p["skipDirectionNormalize"] = mOptions.skipDirectionNormalize;
    p["tetrahedralInterpolation"] = mOptions.tetrahedralInterpolation;
    p["primaryShadingNormalCorrection"] = mOptions.primaryShadingNormalCorrection;
    p["worldCacheDownsample"] = mOptions.worldCacheDownsample;
    p["worldCacheBounces"] = mOptions.worldCacheBounces;
    p["worldCacheHistory"] = mOptions.worldCacheHistory;
    p["worldCacheDensity"] = mOptions.worldCacheDensity; // Legacy serialization only.
    p["worldCacheFirstRadius"] = mOptions.worldCacheFirstRadius;
    p["worldCacheResolution"] = mOptions.worldCacheResolution;
    p["worldCacheSplitView"] = mOptions.worldCacheSplitView;
    p["worldCacheViewB"] = mOptions.worldCacheViewB;
    p["worldCacheTargetB"] = mOptions.worldCacheTargetB;
    p["worldCacheContinueProbability"] = mOptions.worldCacheContinueProbability;
    p["worldCacheTraceDistance"] = mOptions.worldCacheTraceDistance;
    p["worldCacheMaxIntensity"] = mOptions.worldCacheMaxIntensity;
    p["worldCacheFilter"] = mOptions.worldCacheFilter;
    p["gridCounts"] = mOptions.counts;
    p["raysPerProbe"] = mOptions.rays;
    p["optimizedProbeCapture"] = mOptions.optimizedProbeCapture;
    p["precomputeProbePositions"] = mOptions.precomputeProbePositions;
    p["multiviewProbeCapture"] = mOptions.multiviewProbeCapture;
    p["multiviewAcrossProbes"] = mOptions.multiviewAcrossProbes;
    p["rasterProbeUpdate"] = mOptions.rasterProbeUpdate;
    p["probeCubemapSize"] = mOptions.probeCubemapSize;
    p["batchProbeUpdates"] = mOptions.batchProbeUpdates;
    p["wrapProbeBatches"] = mOptions.wrapProbeBatches;
    p["probesPerFrame"] = mOptions.probesPerFrame;
    p["hysteresis"] = mOptions.hysteresis;
    p["normalBias"] = mOptions.normalBias;
    p["viewBias"] = mOptions.viewBias;
    p["minFrontfaceDistance"] = mOptions.minFrontfaceDistance;
    p["intensity"] = mOptions.intensity;
    p["gridMin"] = mOptions.gridMin;
    p["gridMax"] = mOptions.gridMax;
    p["autoBounds"] = mOptions.autoBounds;
    p["enableRelocation"] = mOptions.relocation;
    p["enableClassification"] = mOptions.classification;
    p["updateEnabled"] = mOptions.update;
    p["finalGather"] = mOptions.finalGather;
    p["halfResolutionGather"] = mOptions.halfResolutionGather;
    p["jitterHalfGather"] = mOptions.jitterHalfGather;
    p["restirTemporal"] = mOptions.restirTemporal;
    p["restirSpatial"] = mOptions.restirSpatial;
    p["restirSpatialFeedback"] = mOptions.restirSpatialFeedback;
    p["restirTemporalCellMapping"] = mOptions.restirTemporalCellMapping;
    p["restirBiasCorrection"] = mOptions.restirBiasCorrection;
    p["restirSpatialSamples"] = mOptions.restirSpatialSamples;
    p["restirIntegrateSamples"] = mOptions.restirIntegrateSamples;
    p["restirSpatialRadius"] = mOptions.restirSpatialRadius;
    p["restirSpatialPasses"] = mOptions.restirSpatialPasses;
    p["restirIntegrateRadius"] = mOptions.restirIntegrateRadius;
    p["restirFullResolution"] = mOptions.restirFullResolution;
    p["kajiyaRTDGI"] = mOptions.kajiyaRTDGI;
    p["restirGather"] = mOptions.restirGather;
    p["restirHistoryLength"] = mOptions.restirHistoryLength;
    p["restirMaxAge"] = mOptions.restirMaxAge;
    p["gatherDiffuse"] = mOptions.gatherDiffuse;
    p["gatherSpecular"] = mOptions.gatherSpecular;
    p["worldCacheView"] = mOptions.worldCacheView == WorldCacheView::Reflections ? "Reflections" :
        mOptions.worldCacheView == WorldCacheView::DiffuseOnly ? "DiffuseOnly" : "Default";
    p["traditionalReflections"] = mOptions.traditionalReflections;
    p["reflectionHitLighting"] = reflectionHitLighting(mOptions);
    p["reflectionMaxRoughness"] = mOptions.reflectionMaxRoughness;
    p["enableGI"] = mOptions.enableGI;
    p["showProbes"] = mOptions.showProbes;
    p["indirectOnly"] = mOptions.indirectOnly;
    p["useRTXDI"] = mOptions.useRTXDI;
    p["useWRC"] = mOptions.useWRC;
    p["wrcScreenCache"] = mOptions.wrcScreenCache;
    p["wrcGroupByMaterial"] = mOptions.wrcGroupByMaterial;
    p["wrcStressMode"] = mOptions.wrcStressMode;
    p["wrcStressIterations"] = mOptions.wrcStressIterations;
    p["wrcStressStats"] = mOptions.wrcStressStats;
    p["wrcFastPath"] = mOptions.wrcFastPath;
    p["wrcCellSize"] = mOptions.wrcCellSize;
    p["wrcLodDistance"] = mOptions.wrcLodDistance;
    p["wrcMaxLod"] = mOptions.wrcMaxLod;
    p["wrcProbeLimit"] = mOptions.wrcProbeLimit;
    p["wrcTableSize"] = mOptions.wrcTableSize;
    p["wrcPersistentCache"] = mOptions.wrcPersistentCache;
    p["wrcPersistentMaxAge"] = mOptions.wrcPersistentMaxAge;
    p["wrcMaxAge"] = mOptions.wrcMaxAge;
    p["wrcShadeSamples"] = mOptions.wrcShadeSamples;
    p["wrcBypassSharing"] = mOptions.wrcBypassSharing;
    p["showWrcCells"] = mOptions.showWrcCells;
    p["wrcCellsXRay"] = mOptions.wrcCellsXRay;
    p["wrcCellsLod"] = mOptions.wrcCellsLod;
    p["wrcCellsOpacity"] = mOptions.wrcCellsOpacity;
    p["finalGatherMode"] = mOptions.lumenScreenProbeGather ? "LumenScreenProbeGather" : mOptions.screenProbeGather ? "ScreenProbeGather" : mOptions.kajiyaRTDGI ? "KajiyaRTDGI" : "Traditional";
    p["comparisonLighting"] = mOptions.comparisonLighting;
    p["gatherLightingMode"] = std::string(gatherLightingModeName());
    p["kajiyaRTDGIAO"] = mOptions.kajiyaRTDGIAO;
    p["kajiyaRTDGIAOMethod"] = std::string(mOptions.kajiyaRTDGILumenAO ? "Lumen" : "Kajiya");
    p["kajiyaRTDGITemporalPermutations"] = mOptions.kajiyaRTDGITemporalPermutations;
    p["lumenScreenProbeAO"] = mOptions.lumenScreenProbeAO;
    p["lumenScreenProbeStochasticInterpolation"] = mOptions.lumenScreenProbeStochasticInterpolation;
    p["lumenScreenProbeReconstructionJitter"] = mOptions.lumenScreenProbeReconstructionJitter;
    p["lumenScreenProbeTemporalMaxFrames"] = mOptions.lumenScreenProbeTemporalMaxFrames;
    p["gatherRayStats"] = mOptions.gatherRayStats;
    p["screenProbeAdaptiveAllocationFraction"] = mOptions.screenProbeAdaptiveAllocationFraction;
    if (mOptions.kajiyaRTDGI || mOptions.screenProbeGather || mOptions.lumenScreenProbeGather)
    {
        p["finalGather"] = mGatherPreferences.finalGather;
        p["halfResolutionGather"] = mGatherPreferences.halfResolutionGather;
        p["restirGather"] = mGatherPreferences.restirGather;
        p["useRTXDI"] = mGatherPreferences.useRTXDI;
        p["useWRC"] = mGatherPreferences.useWRC;
        p["commonCacheGather"] = mGatherPreferences.commonCacheGather;
        p["gatherDiffuse"] = mGatherPreferences.gatherDiffuse;
        p["gatherSpecular"] = mGatherPreferences.gatherSpecular;
    }
    return p;
}

void RTXGIDDGI::setProperties(const Properties& properties)
{
    Options next = mOptions;
    // Edit saved traditional preferences, never the forced RTDGI effective values.
    if (mOptions.kajiyaRTDGI || mOptions.screenProbeGather || mOptions.lumenScreenProbeGather) mGatherPreferences.restore(next);
    if (properties.has("finalGatherMode"))
    {
        const std::string mode = properties["finalGatherMode"];
        FALCOR_CHECK(mode == "Traditional" || mode == "KajiyaRTDGI" || mode == "ScreenProbeGather" || mode == "LumenScreenProbeGather", "Unknown finalGatherMode '{}'.", mode);
        next.kajiyaRTDGI = mode == "KajiyaRTDGI";
        next.screenProbeGather = mode == "ScreenProbeGather";
        next.lumenScreenProbeGather = mode == "LumenScreenProbeGather";
        if (properties.has("kajiyaRTDGI"))
            FALCOR_CHECK(bool(properties["kajiyaRTDGI"]) == next.kajiyaRTDGI, "Conflicting final gather modes.");
    }
    bool refreshLighting = false;
    for (const auto& [name, value] : properties)
    {
        if (name == "worldCacheView")
        {
            const std::string view = value;
            FALCOR_CHECK(view == "Default" || view == "DiffuseOnly" || view == "Reflections", "Invalid worldCacheView '{}'.", view);
            // Existing UE presets set both controls through worldCacheView alone.
            if (!properties.has("traditionalReflections") && view != "Default")
                next.traditionalReflections = view == "Reflections";
            next.worldCacheView = view == "Reflections" ? WorldCacheView::Reflections :
                view == "DiffuseOnly" ? WorldCacheView::DiffuseOnly : WorldCacheView::Default;
            continue;
        }
        if (name == "traditionalReflections") { next.traditionalReflections = value; continue; }
        if (name == "reflectionHitLighting") { next.reflectionHitLighting = bool(value); continue; }
        if (name == "reflectionMaxRoughness") { next.reflectionMaxRoughness = value; continue; }
        if (name == "gatherLightingMode") continue; // Parsed after algorithm selection; independent of dictionary order.
        if (name == "hashCacheDebugView") { next.hashCacheDebugView = value; continue; }
        if (name == "worldCacheSplitView") { next.worldCacheSplitView = value; continue; }
        if (name == "worldCacheViewB") { next.worldCacheViewB = value; continue; }
        if (name == "worldCacheTargetB") { next.worldCacheTargetB = value; continue; }
        if (name == "cacheIndirectOnly") { next.cacheIndirectOnly = value; continue; }
        if (name == "worldCacheMixedVariance") { next.worldCacheMixedVariance = value; continue; }
        if (name == "worldCacheAdaptiveLOD") { next.worldCacheAdaptiveLOD = value; continue; }
        if (name == "worldCacheAdaptiveLevels") { next.worldCacheAdaptiveLevels = value; continue; }
        if (name == "worldCacheAdaptiveMinCell") { next.worldCacheAdaptiveMinCell = value; continue; }
        if (name == "worldCacheDirectVariance") { next.worldCacheDirectVariance = value; continue; }
        if (name == "worldCacheNormalVariance") { next.worldCacheNormalVariance = value; continue; }
        if (name == "diffuseHitLightingMode")
        {
            const std::string mode = value;
            FALCOR_CHECK(mode == "CacheOnly" || mode == "NearHitLighting" || mode == "AlwaysHitLighting",
                "Unknown diffuseHitLightingMode '{}'.", mode);
            next.diffuseHitLightingMode = mode == "AlwaysHitLighting" ? DiffuseHitLightingMode::AlwaysHitLighting :
                mode == "NearHitLighting" ? DiffuseHitLightingMode::NearHitLighting : DiffuseHitLightingMode::CacheOnly;
            if (next.diffuseHitLightingMode == DiffuseHitLightingMode::NearHitLighting &&
                !properties.has("worldCacheNearHitCells") && next.worldCacheNearHitCells == 0.f)
                next.worldCacheNearHitCells = 1.f;
            continue;
        }
        if (name == "worldCacheNearHitCells") { next.worldCacheNearHitCells = value; continue; }
        if (name == "kajiyaSamplesPerFrame") { next.kajiyaSamplesPerFrame = value; continue; }
        if (name == "kajiyaValidationSamplesPerFrame") { next.kajiyaValidationSamplesPerFrame = value; continue; }
        // Keep the long legacy else-if chain below MSVC's nesting limit.
        if (name == "lumenScreenProbeStochasticInterpolation") { next.lumenScreenProbeStochasticInterpolation = value; continue; }
        if (name == "lumenScreenProbeReconstructionJitter") { next.lumenScreenProbeReconstructionJitter = value; continue; }
        if (name == "lumenScreenProbeTemporalMaxFrames") { next.lumenScreenProbeTemporalMaxFrames = value; continue; }
        if (name == "kajiyaRTDGIAOMethod")
        {
            const std::string method = value;
            FALCOR_CHECK(method == "Kajiya" || method == "Lumen", "Unknown kajiyaRTDGIAOMethod '{}'.", method);
            next.kajiyaRTDGILumenAO = method == "Lumen";
            continue;
        }
        refreshLighting |= name != "showWrcCells" && name != "wrcCellsXRay" &&
                           name != "wrcCellsLod" && name != "wrcCellsOpacity";
        if (name == "worldCache") next.worldCache = value;
        else if (name == "sharc") next.sharc = value;
        else if (name == "amdGI12") next.amdGI12 = value;
        else if (name == "amdGI12NativeGather") next.amdGI12NativeGather = value;
        else if (name == "amdGI12Diagnostics") next.amdGI12Diagnostics = value;
        else if (name == "amdGI12Resampling") next.amdGI12Resampling = value;
        else if (name == "amdGI12Multibounce") next.amdGI12Multibounce = value;
        else if (name == "amdGI12Feedback") next.amdGI12Feedback = value;
        else if (name == "amdGI12BucketBits") next.amdGI12BucketBits = value;
        else if (name == "amdGI12TilesPerBucketBits") next.amdGI12TilesPerBucketBits = value;
        else if (name == "kajiya") next.kajiya = value;
        else if (name == "kajiyaDiagnostics") next.kajiyaDiagnostics = value;
        else if (name == "kajiyaLinearSH") next.kajiyaLinearSH = value;
        else if (name == "sharcCompact") next.sharcCompact = value;
        else if (name == "sharcLocalOnlyGather") next.sharcLocalOnlyGather = value;
        else if (name == "commonCacheGather") next.commonCacheGather = value;
        else if (name == "commonScaleDiagnostics") next.commonScaleDiagnostics = value;
        else if (name == "commonScaleEnabled") next.commonScaleEnabled = value;
        else if (name == "preserveLightHistory") next.preserveLightHistory = value;
        else if (name == "commonMinCell") next.commonMinCell = value;
        else if (name == "commonFirstRadius") next.commonFirstRadius = value;
        else if (name == "sharcUpdateDownsample") next.sharcUpdateDownsample = value;
        else if (name == "kajiyaUpdateStride") next.kajiyaUpdateStride = value;
        else if (name == "amdGI12UpdateStride") next.amdGI12UpdateStride = value;
        else if (name == "sharcSceneScale") next.sharcSceneScale = value;
        else if (name == "hoistNormalOct") next.hoistNormalOct = value;
        else if (name == "skipDirectionNormalize") next.skipDirectionNormalize = value;
        else if (name == "tetrahedralInterpolation") next.tetrahedralInterpolation = value;
        else if (name == "primaryShadingNormalCorrection") next.primaryShadingNormalCorrection = value;
        else if (name == "worldCacheDownsample") next.worldCacheDownsample = value;
        else if (name == "worldCacheBounces") next.worldCacheBounces = value;
        else if (name == "worldCacheHistory") next.worldCacheHistory = value;
        else if (name == "worldCacheMaxIntensity") next.worldCacheMaxIntensity = value;
        else if (name == "worldCacheFilter") { next.worldCacheFilter = value; refreshLighting = true; }
        else if (name == "worldCacheDensity") next.worldCacheDensity = value;
        else if (name == "worldCacheFirstRadius") next.worldCacheFirstRadius = value;
        else if (name == "worldCacheResolution") next.worldCacheResolution = value;
        else if (name == "worldCacheContinueProbability") next.worldCacheContinueProbability = value;
        else if (name == "worldCacheTraceDistance") next.worldCacheTraceDistance = value;
        else if (name == "gridCounts") next.counts = value;
        else if (name == "raysPerProbe") next.rays = value;
        else if (name == "probeCaptureDiagnosticMode") next.probeCaptureDiagnosticMode = value;
        else if (name == "probeCaptureDiagnosticRestore") next.probeCaptureDiagnosticRestore = value;
        else if (name == "probeCaptureTriangleDivisor") next.probeCaptureTriangleDivisor = value;
        else if (name == "probeCapturePipelineStats") next.probeCapturePipelineStats = value;
        else if (name == "captureOnly") next.captureOnly = value;
        else if (name == "validateCapture") next.validateCapture = value;
        else if (name == "probeCaptureTestOffset") mProbeCursor = uint32_t(value);
        else if (name == "multiviewAcrossProbes") next.multiviewAcrossProbes = value;
        else if (name == "multiviewProbeCapture") next.multiviewProbeCapture = value;
        else if (name == "optimizedProbeCapture") next.optimizedProbeCapture = value;
        else if (name == "precomputeProbePositions") next.precomputeProbePositions = value;
        else if (name == "rasterProbeUpdate") next.rasterProbeUpdate = value;
        else if (name == "probeCubemapSize") next.probeCubemapSize = value;
        else if (name == "batchProbeUpdates") next.batchProbeUpdates = value;
        else if (name == "wrapProbeBatches") next.wrapProbeBatches = value;
        else if (name == "probesPerFrame") next.probesPerFrame = value;
        else if (name == "hysteresis") next.hysteresis = value;
        else if (name == "normalBias") next.normalBias = value;
        else if (name == "viewBias") next.viewBias = value;
        else if (name == "minFrontfaceDistance") next.minFrontfaceDistance = value;
        else if (name == "intensity") next.intensity = value;
        else if (name == "gridMin") next.gridMin = value;
        else if (name == "gridMax") next.gridMax = value;
        else if (name == "autoBounds") next.autoBounds = value;
        else if (name == "enableRelocation") next.relocation = value;
        else if (name == "enableClassification") next.classification = value;
        else if (name == "updateEnabled") next.update = value;
        else if (name == "finalGather") next.finalGather = value;
        else if (name == "halfResolutionGather") next.halfResolutionGather = value;
        else if (name == "jitterHalfGather") next.jitterHalfGather = value;
        else if (name == "restirTemporal") next.restirTemporal = value;
        else if (name == "restirSpatial") next.restirSpatial = value;
        else if (name == "restirSpatialFeedback") next.restirSpatialFeedback = value;
        else if (name == "restirTemporalCellMapping") next.restirTemporalCellMapping = value;
        else if (name == "restirBiasCorrection") next.restirBiasCorrection = value;
        else if (name == "restirSpatialSamples") next.restirSpatialSamples = value;
        else if (name == "restirIntegrateSamples") next.restirIntegrateSamples = value;
        else if (name == "restirSpatialRadius") next.restirSpatialRadius = value;
        else if (name == "restirSpatialPasses") next.restirSpatialPasses = value;
        else if (name == "restirIntegrateRadius") next.restirIntegrateRadius = value;
        else if (name == "restirFullResolution") next.restirFullResolution = value;
        else if (name == "kajiyaRTDGI") { next.kajiyaRTDGI = value; if (next.kajiyaRTDGI) { next.screenProbeGather = false; next.lumenScreenProbeGather = false; } }
        else if (name == "finalGatherMode") {} // Parsed before iteration; dictionary order is unspecified.
        else if (name == "kajiyaRTDGIAO") next.kajiyaRTDGIAO = value;
        else if (name == "kajiyaRTDGITemporalPermutations") next.kajiyaRTDGITemporalPermutations = value;
        else if (name == "lumenScreenProbeAO") next.lumenScreenProbeAO = value;
        else if (name == "comparisonLighting") next.comparisonLighting = value;
        else if (name == "gatherRayStats") next.gatherRayStats = value;
        else if (name == "screenProbeAdaptiveAllocationFraction") next.screenProbeAdaptiveAllocationFraction = value;
        else if (name == "restirGather") next.restirGather = value;
        else if (name == "restirHistoryLength") next.restirHistoryLength = value;
        else if (name == "restirMaxAge") next.restirMaxAge = value;
        else if (name == "gatherDiffuse") next.gatherDiffuse = value;
        else if (name == "gatherSpecular") next.gatherSpecular = value;
        else if (name == "enableGI") next.enableGI = value;
        else if (name == "showProbes") next.showProbes = value;
        else if (name == "indirectOnly") next.indirectOnly = value;
        else if (name == "useRTXDI") next.useRTXDI = value;
        else if (name == "useWRC") next.useWRC = value;
        else if (name == "wrcScreenCache") next.wrcScreenCache = value;
        else if (name == "wrcGroupByMaterial") next.wrcGroupByMaterial = value;
        else if (name == "wrcStressMode") next.wrcStressMode = value;
        else if (name == "wrcStressIterations") next.wrcStressIterations = value;
        else if (name == "wrcStressStats") next.wrcStressStats = value;
        else if (name == "wrcFastPath") next.wrcFastPath = value;
        else if (name == "wrcCellSize") next.wrcCellSize = value;
        else if (name == "wrcLodDistance") next.wrcLodDistance = value;
        else if (name == "wrcMaxLod") next.wrcMaxLod = value;
        else if (name == "wrcProbeLimit") next.wrcProbeLimit = value;
        else if (name == "wrcTableSize") next.wrcTableSize = value;
        else if (name == "wrcPersistentCache") next.wrcPersistentCache = value;
        else if (name == "wrcPersistentMaxAge") next.wrcPersistentMaxAge = value;
        else if (name == "wrcMaxAge") next.wrcMaxAge = value;
        else if (name == "wrcShadeSamples") next.wrcShadeSamples = value;
        else if (name == "wrcBypassSharing") next.wrcBypassSharing = value;
        else if (name == "showWrcCells") next.showWrcCells = value;
        else if (name == "wrcCellsXRay") next.wrcCellsXRay = value;
        else if (name == "wrcCellsLod") next.wrcCellsLod = value;
        else if (name == "wrcCellsOpacity") next.wrcCellsOpacity = value;
        else FALCOR_THROW("Unknown RTXGIDDGI property '{}'.", name);
    }
    if (properties.has("gatherLightingMode"))
    {
        const std::string lighting = properties["gatherLightingMode"];
        FALCOR_CHECK(lighting == "CommonCache" || lighting == "FixedDepth" || lighting == "KajiyaNative", "Unknown gatherLightingMode '{}'.", lighting);
        next.gatherLightingMode = lighting == "FixedDepth" ? GatherLightingMode::FixedDepth :
            lighting == "KajiyaNative" ? GatherLightingMode::KajiyaNative : GatherLightingMode::CommonCache;
        FALCOR_CHECK(next.kajiyaRTDGI || next.gatherLightingMode != GatherLightingMode::KajiyaNative, "KajiyaNative lighting requires KajiyaRTDGI.");
    }
    else if (properties.has("comparisonLighting"))
    {
        // Old true means the fixed-depth experiment; old RTDGI false restores
        // its original screen-feedback path. Explicit new mode takes precedence.
        next.gatherLightingMode = next.comparisonLighting ? GatherLightingMode::FixedDepth :
            next.kajiyaRTDGI ? GatherLightingMode::KajiyaNative : GatherLightingMode::CommonCache;
    }
    if (!next.kajiyaRTDGI && next.gatherLightingMode == GatherLightingMode::KajiyaNative)
        next.gatherLightingMode = GatherLightingMode::CommonCache;
    next.comparisonLighting = next.gatherLightingMode == GatherLightingMode::FixedDepth;
    GatherPreferences preferences;
    FALCOR_CHECK(std::isfinite(next.screenProbeAdaptiveAllocationFraction) && next.screenProbeAdaptiveAllocationFraction >= 0.f &&
        next.screenProbeAdaptiveAllocationFraction <= 8.f, "Adaptive screen-probe allocation fraction must be 0..8.");
    preferences.save(next);
    if (next.kajiyaRTDGI || next.screenProbeGather || next.lumenScreenProbeGather)
    {
        FALCOR_CHECK(!next.amdGI12 && !next.rasterProbeUpdate, "Dedicated screen gathers do not support AMD GI12 or raster probe update.");
        next.finalGather = true; next.halfResolutionGather = false; next.restirGather = false;
        next.useRTXDI = false; next.useWRC = false; next.commonCacheGather = true;
        next.gatherDiffuse = true; next.gatherSpecular = false;
    }
    if (next.finalGather && next.gatherLightingMode == GatherLightingMode::CommonCache)
        next.commonCacheGather = true;
    FALCOR_CHECK(all(next.counts >= uint3(2)) && all(next.counts <= uint3(32)), "DDGI gridCounts must be 2..32 per axis.");
    FALCOR_CHECK(next.probesPerFrame >= 1 && next.probesPerFrame <= 32768, "Probe budget must be 1..32768.");
    if (!next.captureOnly && (next.batchProbeUpdates != mOptions.batchProbeUpdates || next.probesPerFrame != mOptions.probesPerFrame || next.wrapProbeBatches != mOptions.wrapProbeBatches)) mResetPending = true;
    FALCOR_CHECK(next.rays >= 64 && next.rays <= 512, "DDGI raysPerProbe must be 64..512 (32 rays are reserved for probe placement).");
    FALCOR_CHECK(std::isfinite(next.hysteresis) && next.hysteresis >= 0.f && next.hysteresis < 1.f, "DDGI hysteresis must be in [0,1).");
    FALCOR_CHECK(std::isfinite(next.normalBias) && next.normalBias >= 0.f && next.normalBias <= 1.f, "DDGI normalBias must be in [0,1].");
    FALCOR_CHECK(std::isfinite(next.viewBias) && next.viewBias >= 0.f && next.viewBias <= 1.f, "DDGI viewBias must be in [0,1].");
    FALCOR_CHECK(std::isfinite(next.minFrontfaceDistance) && next.minFrontfaceDistance >= 0.f && next.minFrontfaceDistance <= 1.f,
        "DDGI minFrontfaceDistance must be in [0,1] times the minimum probe spacing.");
    FALCOR_CHECK(std::isfinite(next.intensity) && next.intensity >= 0.f, "DDGI intensity must be finite and nonnegative.");
    FALCOR_CHECK(all(isfinite(next.gridMin)) && all(isfinite(next.gridMax)) && all(next.gridMax > next.gridMin), "DDGI gridMax must exceed gridMin.");
    FALCOR_CHECK(std::isfinite(next.wrcCellSize) && next.wrcCellSize >= 0.01f && next.wrcCellSize <= 10.f,
        "WRC cell size must be 0.01..10 world units.");
    // Keys keep 8 bits of each cell coordinate (Lumen World Cache layout). A level
    // spans at most 4 * lodDistance / cellSize cells, which must stay below 256.
    FALCOR_CHECK(std::isfinite(next.wrcLodDistance) && next.wrcLodDistance > 0.f && next.wrcLodDistance < 64.f * next.wrcCellSize,
        "WRC LOD distance must be positive and below 64 cell sizes (8-bit wrapped cell keys).");
    FALCOR_CHECK(next.wrcMaxLod >= 1 && next.wrcMaxLod <= 64 && (next.wrcMaxLod & (next.wrcMaxLod - 1)) == 0,
        "WRC maximum LOD scale must be a power of two between 1 and 64.");
    FALCOR_CHECK(next.wrcProbeLimit >= 1 && next.wrcProbeLimit <= 64, "WRC linear probe limit must be 1..64.");
    FALCOR_CHECK(next.wrcTableSize >= 64 && next.wrcTableSize <= 1048576 && (next.wrcTableSize & (next.wrcTableSize - 1)) == 0,
        "WRC table size must be a power of two between 64 and 1048576.");
    FALCOR_CHECK(next.wrcPersistentMaxAge >= 1 && next.wrcPersistentMaxAge <= 255, "WRC persistent max age must be 1..255 probe updates.");
    FALCOR_CHECK(next.wrcMaxAge <= 8, "WRC max age must be 0..8 probe updates.");
    FALCOR_CHECK(next.wrcStressMode <= 2, "WRC stress mode must be 0 (off), 1 (common), or 2 (per type).");
    FALCOR_CHECK(next.wrcStressIterations <= 10000, "WRC stress iterations must be 0..10000.");
    FALCOR_CHECK(next.wrcShadeSamples >= 1 && next.wrcShadeSamples <= 8, "WRC shading samples must be 1..8.");
    FALCOR_CHECK(next.wrcCellsLod <= 64 && (next.wrcCellsLod == 0 || (next.wrcCellsLod & (next.wrcCellsLod - 1)) == 0),
        "WRC cell overlay LOD must be 0 or a power of two through 64.");
    FALCOR_CHECK(std::isfinite(next.wrcCellsOpacity) && next.wrcCellsOpacity >= 0.f && next.wrcCellsOpacity <= 1.f,
        "WRC cell overlay opacity must be in [0,1].");
    if (any(next.counts != mOptions.counts) || next.rays != mOptions.rays || next.autoBounds != mOptions.autoBounds ||
        any(next.gridMin != mOptions.gridMin) || any(next.gridMax != mOptions.gridMax)) mReallocate = true;
    FALCOR_CHECK(next.probeCubemapSize >= 8 && next.probeCubemapSize <= 128, "Cubemap face resolution must be 8..128.");
    if (!next.captureOnly && (next.rasterProbeUpdate != mOptions.rasterProbeUpdate || next.probeCubemapSize != mOptions.probeCubemapSize)) mResetPending = true;
    if (next.tetrahedralInterpolation != mOptions.tetrahedralInterpolation) mResetPending = true;
    if (next.relocation != mOptions.relocation || next.classification != mOptions.classification) mResetPending = true;
    if (next.minFrontfaceDistance != mOptions.minFrontfaceDistance) mResetPending = true;
    if (next.normalBias != mOptions.normalBias || next.viewBias != mOptions.viewBias) mWrcResetPending = true;
    // Invalidate the old active-list layout, including when probe updates are frozen.
    // Scheduling changes preserve the accumulated DDGI field.
    if (next.wrcGroupByMaterial != mOptions.wrcGroupByMaterial ||
        next.wrcPersistentCache != mOptions.wrcPersistentCache ||
        next.wrcPersistentMaxAge != mOptions.wrcPersistentMaxAge) mWrcResetPending = true;
    if (next.wrcStressMode != mOptions.wrcStressMode || next.wrcStressIterations != mOptions.wrcStressIterations)
        mWrcResetPending = true;
    if (next.wrcTableSize != mOptions.wrcTableSize) mWrcReallocate = true;
    // WRC (with its screen-space cache) is only available for DDGI + final gather.
    // ReSTIR gather and WorldCache use their own caches.
    if (!next.finalGather || next.restirGather || next.worldCache || next.rasterProbeUpdate) next.useWRC = false;
    if (next.useWRC != mOptions.useWRC || next.wrcCellSize != mOptions.wrcCellSize ||
        next.wrcLodDistance != mOptions.wrcLodDistance || next.wrcMaxLod != mOptions.wrcMaxLod ||
        next.wrcProbeLimit != mOptions.wrcProbeLimit ||
        next.wrcTableSize != mOptions.wrcTableSize || next.wrcMaxAge != mOptions.wrcMaxAge ||
        next.wrcShadeSamples != mOptions.wrcShadeSamples || next.wrcBypassSharing != mOptions.wrcBypassSharing)
        mResetPending = mWrcResetPending = true;
    FALCOR_CHECK(next.restirSpatialSamples <= 16 && next.restirIntegrateSamples >= 1 && next.restirIntegrateSamples <= 16, "ReSTIR sample counts must be within 0..16 (integration >=1).");
    FALCOR_CHECK(std::isfinite(next.restirSpatialRadius) && next.restirSpatialRadius >= 1.f && next.restirSpatialRadius <= 64.f, "ReSTIR spatial radius must be 1..64.");
    FALCOR_CHECK(next.restirHistoryLength >= 1 && next.restirHistoryLength <= 32, "ReSTIR history length must be 1..32 candidates.");
    FALCOR_CHECK(next.restirSpatialPasses >= 1 && next.restirSpatialPasses <= 4, "ReSTIR spatial passes must be 1..4.");
    FALCOR_CHECK(std::isfinite(next.restirIntegrateRadius) && next.restirIntegrateRadius >= 0.f && next.restirIntegrateRadius <= 8.f, "ReSTIR integration radius must be 0..8.");
    FALCOR_CHECK(next.worldCacheDownsample >= 1 && next.worldCacheDownsample <= 32 &&
        next.worldCacheBounces >= 1 && next.worldCacheBounces <= 8 &&
        next.worldCacheHistory >= 1 && next.worldCacheHistory <= 255 &&
        std::isfinite(next.worldCacheMaxIntensity) && next.worldCacheMaxIntensity >= 0.f &&
        std::isfinite(next.worldCacheDensity) && next.worldCacheDensity >= 1.f && next.worldCacheDensity <= 63.f,
        "Invalid WorldCache settings.");
    FALCOR_CHECK(std::isfinite(next.sharcSceneScale) && next.sharcSceneScale >= 1.f && next.sharcSceneScale <= 63.f, "Invalid SHaRC scale.");
    FALCOR_CHECK(uint32_t(next.amdGI12)+uint32_t(next.kajiya)+uint32_t(next.sharc)<=1, "AMD GI12, Kajiya and SHaRC are mutually exclusive.");
    FALCOR_CHECK(next.amdGI12BucketBits>=4 && next.amdGI12BucketBits<=16 && next.amdGI12TilesPerBucketBits<=5 && next.amdGI12BucketBits+next.amdGI12TilesPerBucketBits<=20, "Invalid explicit AMD GI12 capacity exponents.");
    if (next.amdGI12)
    {
        FALCOR_CHECK(next.gatherDiffuse && !next.gatherSpecular, "AMD GI12 supports diffuse-only interpolation/FG.");
        FALCOR_CHECK(next.amdGI12NativeGather || next.commonCacheGather, "AMD GI12 shared FG comparison requires commonCacheGather.");
        if (next.amdGI12NativeGather)
        {
            FALCOR_CHECK(next.update, "AMD GI12 native gather requires update=true: screen-probe history and camera reprojection cannot be frozen with world-cache training.");
            next.useRTXDI=false; // External full direct would double count probe sky/emission.
            // Native output is irradiance interpolation, never another FG ray.
            next.finalGather=false; next.halfResolutionGather=false; next.restirGather=false;
        }
        FALCOR_CHECK(!next.amdGI12Resampling && !next.amdGI12Feedback, "AMD GI12 resampling/temporal feedback are not yet supported; defaults false are required.");
        next.worldCache=true;
    }
    if(next.amdGI12 != mOptions.amdGI12 || next.amdGI12Multibounce != mOptions.amdGI12Multibounce) { mAmdGI12 = AmdGI12State{}; mRebuildPrograms=true; mResetPending=true; }
    if (next.kajiya)
    {
        FALCOR_CHECK(next.commonCacheGather && next.gatherDiffuse && !next.gatherSpecular,
            "Kajiya requires commonCacheGather and diffuse-only final gather.");
        next.worldCache = true;
    }
    FALCOR_CHECK(std::isfinite(next.commonMinCell) && next.commonMinCell >= .001f && next.commonMinCell <= 10.f &&
        std::isfinite(next.commonFirstRadius) && next.commonFirstRadius >= next.commonMinCell &&
        next.commonFirstRadius <= 14.f * next.commonMinCell,
        "Common scale requires min in [.001,10] and first/min in [1,14] for safe 32^3 Kajiya coverage.");
    FALCOR_CHECK(next.sharcUpdateDownsample >= 1u && next.sharcUpdateDownsample <= 32u &&
        next.kajiyaUpdateStride >= 1u && next.kajiyaUpdateStride <= 64u &&
        next.amdGI12UpdateStride >= 1u && next.amdGI12UpdateStride <= 64u, "Invalid cache update budget.");
    auto validKajiyaBudget = [](uint32_t n) { return n == 1 || n == 2 || n == 4; };
    FALCOR_CHECK(validKajiyaBudget(next.kajiyaSamplesPerFrame) && validKajiyaBudget(next.kajiyaValidationSamplesPerFrame),
        "Kajiya fresh and validation samples per frame must each be 1, 2 or 4.");
    if (next.kajiya && (next.kajiyaSamplesPerFrame != mOptions.kajiyaSamplesPerFrame ||
        next.kajiyaValidationSamplesPerFrame != mOptions.kajiyaValidationSamplesPerFrame))
    {
        mKjReset = true;
        ++mGatherMethodEpoch;
    }
    if (next.commonScaleEnabled != mOptions.commonScaleEnabled || next.commonMinCell != mOptions.commonMinCell ||
        next.commonFirstRadius != mOptions.commonFirstRadius)
    {
        mWorldCacheReset = mKjReset = mResetPending = true;
        mAmdGI12.reset = true;
    }
    if (next.sharc) next.worldCache = true;
    FALCOR_CHECK(std::isfinite(next.worldCacheNearHitCells) && next.worldCacheNearHitCells >= 0.f &&
        next.worldCacheNearHitCells <= 256.f, "World Cache near hit distance must be in [0, 256] finest cells.");
    const auto oldView = activeWorldCacheView(mOptions);
    const auto newView = activeWorldCacheView(next);
    if ((newView == WorldCacheView::Default) != (oldView == WorldCacheView::Default))
    {
        // The comparison stores incident light, legacy near-hit stores outgoing radiance.
        mpWorldCacheBackprop = nullptr;
        mWorldCacheReset = true;
    }
    if (newView != oldView || (newView == WorldCacheView::Reflections && next.reflectionMaxRoughness != mOptions.reflectionMaxRoughness))
    {
        // Only the first-ray proposal changes. Cached radiance is still valid,
        // but the screen history contains the previous reflection composite.
        refreshLighting = true;
        ++mGatherMethodEpoch;
    }
    if (needsWorldCacheAuxLighting(next) != needsWorldCacheAuxLighting(mOptions))
    {
        mWorldCacheReset = true;
        mpWorldCacheResolve = mpWorldCacheBackprop = nullptr;
        mpWCIndirectLighting = mpWCIndirectSum = nullptr;
        refreshLighting = true;
    }
    if (next.worldCache && !next.sharc && !next.kajiya && !next.amdGI12 &&
        (diffuseHitLighting(next) != diffuseHitLighting(mOptions) || useMixedHitCorrection(next) != useMixedHitCorrection(mOptions) ||
         (diffuseHitLighting(next) == DiffuseHitLightingMode::NearHitLighting && next.worldCacheNearHitCells != mOptions.worldCacheNearHitCells)))
    {
        ++mGatherMethodEpoch;
        refreshLighting = true;
    }
    if (next.cacheIndirectOnly != mOptions.cacheIndirectOnly && next.worldCache && !next.kajiya && !next.amdGI12)
    {
        // Never mix complete and indirect-only radiance, even with accumulation auto-reset off.
        mWorldCacheReset = true;
        refreshLighting = true;
        ++mGatherMethodEpoch;
        mpWorldCacheLast = mpWorldCacheDirect = mpWorldCacheBackprop = nullptr;
    }
    if (next.sharc && next.sharcSceneScale != mOptions.sharcSceneScale) mWorldCacheReset = true;
    if (next.worldCache) { next.finalGather = !(next.amdGI12 && next.amdGI12NativeGather); next.restirGather = false; next.showProbes = false; next.useWRC = false; next.showWrcCells = false; }
    if (next.worldCache != mOptions.worldCache || next.sharc != mOptions.sharc || next.kajiya != mOptions.kajiya ||
        (next.sharc && next.sharcCompact != mOptions.sharcCompact))
    {
        mReallocate = mResetPending = mRebuildPrograms = true;
        mWorldCacheReset = true;
        requestRecompile();
    }
    FALCOR_CHECK(std::isfinite(next.worldCacheFirstRadius) && next.worldCacheFirstRadius >= .32f && next.worldCacheFirstRadius <= 81.92f &&
        next.worldCacheResolution >= 2u && next.worldCacheResolution <= 228u &&
        std::isfinite(next.worldCacheTraceDistance) && next.worldCacheTraceDistance >= .0001f && next.worldCacheTraceDistance <= 10000.f &&
        std::isfinite(next.worldCacheContinueProbability) && next.worldCacheContinueProbability >= 0.f && next.worldCacheContinueProbability <= 1.f,
        "Invalid UE World Cache clipmap/continuation settings.");
    if (next.worldCacheSplitView)
    {
        FALCOR_CHECK(next.worldCache && !next.sharc && !next.kajiya && !next.amdGI12 && !next.halfResolutionGather &&
            !next.kajiyaRTDGI && !next.screenProbeGather && !next.lumenScreenProbeGather && !next.hashCacheDebugView &&
            next.gatherLightingMode == GatherLightingMode::CommonCache && !next.commonScaleEnabled,
            "WorldCache split view requires full-resolution Traditional FG with native WorldCache and hash debug off.");
        float len = length(next.worldCacheTargetB - next.worldCacheViewB);
        FALCOR_CHECK(std::isfinite(len) && len > 1e-5f, "Invalid WorldCache second camera.");
        refreshLighting |= any(next.worldCacheViewB != mOptions.worldCacheViewB) || any(next.worldCacheTargetB != mOptions.worldCacheTargetB);
    }
    if (next.worldCacheSplitView != mOptions.worldCacheSplitView)
    {
        mpWCKeys = nullptr; // Split views use wide keys. Recreate the matching shader programs.
        mRebuildPrograms = mWorldCacheReset = refreshLighting = true;
        ++mGatherMethodEpoch;
    }
    if (next.worldCacheFirstRadius != mOptions.worldCacheFirstRadius || next.worldCacheResolution != mOptions.worldCacheResolution)
        mWorldCacheReset = true;
    if (next.kajiyaRTDGI)
    {
        FALCOR_CHECK(!next.amdGI12 && !next.restirGather && !next.rasterProbeUpdate && !next.useRTXDI &&
            next.commonCacheGather && next.gatherDiffuse && !next.gatherSpecular,
            "Kajiya RTDGI supports opaque Lambertian triangle scenes, common diffuse caches, no RTXDI/ReSTIR/raster/AMD native pipeline.");
        next.finalGather = true;
        next.halfResolutionGather = false; // Dedicated half-res reservoirs resolve directly to full resolution.
        next.useWRC = false;
    }
    if (next.kajiyaRTDGI != mOptions.kajiyaRTDGI || next.screenProbeGather != mOptions.screenProbeGather || next.lumenScreenProbeGather != mOptions.lumenScreenProbeGather)
    {
        ++mGatherMethodEpoch;
        mpScreenProbeIrradiance = mpScreenProbeData = mpScreenProbeMap8 = mpScreenProbeMap4 = mpScreenProbeCounters = nullptr;
        mScreenProbeDim = uint2(0);
        mScreenProbeAdaptiveCapacity = 0;
        mScreenProbePlace = {}; mScreenProbeAdaptive8 = {}; mScreenProbeAdaptive4 = {};
        mScreenProbeTrace = {}; mScreenProbeResolve = {};
        // Release dedicated screen history on exit; no GI pass/scene reconstruction.
        mKajiyaRTDGI = {};
        mLumenScreenProbe = {};
        mComparisonDirectState = {};
        const bool wasFixed = fixedDepthGather();
        const bool willBeFixed = next.finalGather && next.gatherLightingMode == GatherLightingMode::FixedDepth;
        if (wasFixed && !willBeFixed) mResetPending = mReallocate = mWorldCacheReset = mKjReset = true;
        mRestirResetPending = true;
        mRebuildPrograms = true;
        requestRecompile();
    }
    if (next.gatherLightingMode != mOptions.gatherLightingMode)
    {
        ++mGatherMethodEpoch;
        mKajiyaRTDGI.reset = true;
        mLumenScreenProbe.reset = true;
        mComparisonDirectState.reset = true;
        const bool wasFixed = fixedDepthGather();
        const bool willBeFixed = next.finalGather && next.gatherLightingMode == GatherLightingMode::FixedDepth;
        if (wasFixed && !willBeFixed) mResetPending = mReallocate = mWorldCacheReset = mKjReset = true;
        mOptionsChanged = true; mRebuildPrograms = true;
    }
    // FixedDepth is dormant when Traditional's FG checkbox is off. Reactivate
    // the backend even if only that checkbox (rather than lighting mode) changed.
    if (fixedDepthGather() != (next.finalGather && next.gatherLightingMode == GatherLightingMode::FixedDepth))
    {
        ++mGatherMethodEpoch;
        mRebuildPrograms = mOptionsChanged = true;
        mComparisonDirectState.reset = true;
        if (fixedDepthGather()) mResetPending = mReallocate = mWorldCacheReset = mKjReset = true;
    }
    FALCOR_CHECK(std::isfinite(next.reflectionMaxRoughness) && next.reflectionMaxRoughness >= 0.f &&
        next.reflectionMaxRoughness <= 1.f, "reflectionMaxRoughness must be in [0, 1].");
    if (next.traditionalReflections != mOptions.traditionalReflections ||
        (hasWorldCacheReflections(next) && reflectionHitLighting(next) != reflectionHitLighting(mOptions)) ||
        (next.traditionalReflections && next.reflectionMaxRoughness != mOptions.reflectionMaxRoughness))
    {
        mComparisonDirectState.reset = true;
        ++mGatherMethodEpoch;
        mOptionsChanged = true;
        mScreenCacheValid = false;
    }
    const bool rtdgiAOChanged = next.kajiyaRTDGIAO != mOptions.kajiyaRTDGIAO ||
        (next.kajiyaRTDGIAO && next.kajiyaRTDGILumenAO != mOptions.kajiyaRTDGILumenAO);
    if (rtdgiAOChanged) mKajiyaRTDGI.reset = true;
    if (next.kajiyaRTDGITemporalPermutations != mOptions.kajiyaRTDGITemporalPermutations)
    {
        mKajiyaRTDGI.reset = true;
        if (next.kajiyaRTDGI) { ++mGatherMethodEpoch; mOptionsChanged = true; }
    }
    if (next.lumenScreenProbeAO != mOptions.lumenScreenProbeAO) mLumenScreenProbe.reset = true;
    FALCOR_CHECK(next.lumenScreenProbeTemporalMaxFrames >= 1u && next.lumenScreenProbeTemporalMaxFrames <= 64u,
        "Lumen Screen Probe temporal history must be between 1 and 64 frames.");
    if (next.lumenScreenProbeStochasticInterpolation != mOptions.lumenScreenProbeStochasticInterpolation ||
        next.lumenScreenProbeReconstructionJitter != mOptions.lumenScreenProbeReconstructionJitter ||
        next.lumenScreenProbeTemporalMaxFrames != mOptions.lumenScreenProbeTemporalMaxFrames)
    {
        mLumenScreenProbe.reset = true;
        if (next.lumenScreenProbeGather) { ++mGatherMethodEpoch; mOptionsChanged = true; }
    }
    if ((next.kajiyaRTDGI && rtdgiAOChanged) ||
        (next.lumenScreenProbeGather && next.lumenScreenProbeAO != mOptions.lumenScreenProbeAO))
    {
        ++mGatherMethodEpoch;
        mOptionsChanged = true;
    }
    FALCOR_CHECK(next.worldCacheAdaptiveLevels >= 1u && next.worldCacheAdaptiveLevels <= 6u &&
        std::isfinite(next.worldCacheAdaptiveMinCell) && next.worldCacheAdaptiveMinCell >= 0.f &&
        std::isfinite(next.worldCacheMixedVariance) && next.worldCacheMixedVariance >= 0.f &&
        std::isfinite(next.worldCacheDirectVariance) && next.worldCacheDirectVariance >= 0.f &&
        std::isfinite(next.worldCacheNormalVariance) && next.worldCacheNormalVariance >= 0.f,
        "Adaptive LOD expects 1-6 levels and finite, nonnegative variance thresholds.");
    if (useAdaptiveLOD(next) != useAdaptiveLOD(mOptions))
    {
        // Adaptive keys include a subcell address. No history or shader binding can cross this transition.
        mpWCKeys = mpWCAdaptiveHistory = mpWCAdaptiveMoments = nullptr;
        mpWCChildEntry = nullptr;
        mpWCIndirectLighting = mpWCIndirectSum = nullptr;
        mpWorldCacheSurface = mpDenseCacheEvaluation = nullptr;
        mRebuildPrograms = mWorldCacheReset = refreshLighting = true;
        ++mGatherMethodEpoch;
    }
    else if (useAdaptiveLOD(next) && (next.worldCacheAdaptiveLevels != mOptions.worldCacheAdaptiveLevels ||
        next.worldCacheAdaptiveMinCell != mOptions.worldCacheAdaptiveMinCell ||
        next.worldCacheMixedVariance != mOptions.worldCacheMixedVariance ||
        next.worldCacheDirectVariance != mOptions.worldCacheDirectVariance ||
        next.worldCacheNormalVariance != mOptions.worldCacheNormalVariance))
    {
        mWorldCacheReset = refreshLighting = true;
        ++mGatherMethodEpoch;
    }
    if (next.enableGI != mOptions.enableGI) { mKajiyaRTDGI.reset = true; mLumenScreenProbe.reset = true; mComparisonDirectState.reset = true; }
    if (next.screenProbeAdaptiveAllocationFraction != mOptions.screenProbeAdaptiveAllocationFraction)
    {
        // Also reset external accumulation when autoReset is off or capped.
        ++mGatherMethodEpoch;
        mOptionsChanged = true;
        mpScreenProbeIrradiance = nullptr;
    }
    if (refreshLighting) { mKajiyaRTDGI.reset = true; mLumenScreenProbe.reset = true; mComparisonDirectState.reset = true; }
    // Compare normalized options: native gather may force half/FG off above.
    if (next.halfResolutionGather != mOptions.halfResolutionGather || next.restirGather != mOptions.restirGather ||
        next.finalGather != mOptions.finalGather || next.enableGI != mOptions.enableGI ||
        next.restirFullResolution != mOptions.restirFullResolution || next.amdGI12NativeGather != mOptions.amdGI12NativeGather)
        requestRecompile();
    if (next.worldCache != mOptions.worldCache || next.sharc != mOptions.sharc ||
        next.kajiya != mOptions.kajiya || next.amdGI12 != mOptions.amdGI12 ||
        next.finalGather != mOptions.finalGather || next.restirGather != mOptions.restirGather ||
        next.halfResolutionGather != mOptions.halfResolutionGather || next.enableGI != mOptions.enableGI)
        ++mGatherMethodEpoch;
    mRestirResetPending |= refreshLighting;
    if (next.kajiyaDiagnostics != mOptions.kajiyaDiagnostics) mKjDiagnosticsEnabled = false;
    mGatherPreferences = preferences;
    if (next.hashCacheDebugView != mOptions.hashCacheDebugView || next.sharc != mOptions.sharc ||
        next.sharcCompact != mOptions.sharcCompact || mWorldCacheReset || next.gatherLightingMode != mOptions.gatherLightingMode)
        mHashDebug = {};
    mOptions = next;
    mOptionsChanged |= refreshLighting;
}

RenderPassReflection RTXGIDDGI::reflect(const CompileData& data)
{
    RenderPassReflection reflection;
    addRenderPassInputs(reflection, kInputs);
    addRenderPassOutputs(reflection, kOutputs);
    if (mOptions.halfResolutionGather && !(restirActive() && mOptions.restirFullResolution))
    {
        const uint2 size = restirActive() ? (data.defaultTexDims + uint2(1)) / uint2(2) : max(data.defaultTexDims / uint2(2), uint2(1));
        for (const char* name : {"diffuseRadianceHitDist", "specularRadianceHitDist"})
            reflection.getField(name)->texture2D(size.x, size.y);
    }
    reflection.getField("color")->bindFlags(kTextureFlags | ResourceBindFlags::RenderTarget);
    return reflection;
}

void RTXGIDDGI::setScene(RenderContext* context, const ref<Scene>& scene)
{
    for (uint32_t i = 0; i < 32; ++i) { mpProbeCapturePrograms[i] = nullptr; mpProbeCaptureVariables[i] = nullptr; }
    mpProbeCaptureProgram = nullptr; mpProbeCaptureVars = nullptr; mpProbeCaptureCull = nullptr; mpProbeMeshBounds = nullptr; mpProbeCaptureCompare = nullptr; mpProbeCaptureReference = nullptr; mpProbeCaptureDifference = nullptr;
    mpScene = scene;
    mpDenseCacheEvaluation = nullptr;
    mpWorldCacheSurface = nullptr;
    mHashDebug = {};
    mAmdGI12 = AmdGI12State{};
    mWorldCacheReset = true;
    mKjReset = true;
    mKajiyaRTDGI.reset = true;
    mKajiyaRTDGI.valid = false;
    mLumenScreenProbe = {};
        mComparisonDirectState = {};
    mpRestirInitial = mpRestirTemporal = mpRestirSpatial = mpRestirHistory = nullptr;
    mRestirHistoryValid = false;
    mRestirResetPending = true;
    mTrace = {};
    mRender = {};
    mHalfGather = {};
    mScreenProbeTrace = {}; mScreenProbeResolve = {};
    mScreenProbePlace = {}; mScreenProbeAdaptive8 = {}; mScreenProbeAdaptive4 = {};
    mpScreenProbeIrradiance = mpScreenProbeData = mpScreenProbeMap8 = mpScreenProbeMap4 = mpScreenProbeCounters = nullptr;
    mScreenProbeDim = uint2(0); mScreenProbeAdaptiveCapacity = 0;
    ++mGatherMethodEpoch;
    mWrcTrace = {};
    mpWrcBuild = mpWrcPrepare = mpWrcShade = mpWrcGather = mpWrcMaintain = nullptr;
    mWrcReallocate = mWrcResetPending = true;
    mScreenCacheValid = false;
    mpEnvMapSampler = nullptr;
    mpSamplerSource = nullptr;
    mReallocate = mRebuildPrograms = mResetPending = true;
    mFrame = mUpdatedFrames = 0;
    mSupported = true;
    mHasDirectLighting = false;
    mStatus = scene ? "Initializing dynamic DDGI." : "No scene.";
    if (scene && (scene->hasGeometryType(Scene::GeometryType::Custom) || scene->hasGeometryType(Scene::GeometryType::Curve) ||
                  scene->hasGeometryType(Scene::GeometryType::SDFGrid) || scene->hasGeometryType(Scene::GeometryType::DisplacedTriangleMesh)))
    {
        mSupported = false;
        mStatus = "DDGI currently supports triangle meshes (including alpha masks). This scene contains unsupported geometry.";
    }
}

void RTXGIDDGI::onSceneUpdates(RenderContext* context, IScene::UpdateFlags flags)
{
    using U = IScene::UpdateFlags;
    // Moving geometry and lighting changes are handled by the temporal DDGI update.
    // Rebuild pipelines only when the scene's shader/geometry layout changes.
    if (is_set(flags, U::RecompileNeeded | U::GeometryChanged))
    {
        mpDenseCacheEvaluation = nullptr;
        mHashDebug = {};
        mRebuildPrograms = true;
        mAmdGI12.passes.clear(); mAmdGI12.reset = true;
        mKjReset = true;
        if (!mOptions.worldCache || mOptions.sharc) mResetPending = true;
    }
    if (is_set(flags, U::EnvMapChanged)) mpEnvMapSampler = nullptr;
    // Reused surface radiance must not survive changes to its geometry, material, lights or occluders.
    // Camera-only changes do not invalidate this world-space cache.
    const auto cacheChanges = U::GeometryMoved | U::MeshesChanged | U::SceneGraphChanged | U::GeometryChanged |
        U::LightsMoved | U::LightIntensityChanged | U::LightPropertiesChanged | U::LightCountChanged | U::LightCollectionChanged |
        U::MaterialsChanged | U::EmissiveMaterialsChanged | U::EnvMapChanged | U::EnvMapPropertiesChanged |
        U::RenderSettingsChanged | U::RecompileNeeded;
    if (is_set(flags, cacheChanges))
    {
        if (is_set(flags, U::GeometryMoved | U::LightIntensityChanged | U::LightPropertiesChanged | U::LightsMoved | U::EnvMapPropertiesChanged)) mComparisonDirectState.reset = true;
        mWrcResetPending = true;
        const auto hardChanges = U::GeometryMoved | U::MeshesChanged | U::SceneGraphChanged | U::GeometryChanged |
            U::LightCountChanged | U::LightCollectionChanged | U::MaterialsChanged | U::EmissiveMaterialsChanged |
            U::EnvMapChanged | U::RenderSettingsChanged | U::RecompileNeeded;
        if (mOptions.sharc && (!mOptions.preserveLightHistory || is_set(flags, hardChanges))) mWorldCacheReset = true;
    }
    // UE World Cache adapts continuous lighting/material/geometry changes through
    // its persistent history. Keep hard invalidation for camera cuts/scene replacement.
    if (is_set(flags, U::CameraSwitched)) mWorldCacheReset = true;
    // RTDGI validates ordinary light changes periodically instead of discarding its screen history.
    const auto rtdgiHardChanges = U::MeshesChanged | U::SceneGraphChanged | U::GeometryChanged |
        U::LightCountChanged | U::LightCollectionChanged | U::MaterialsChanged | U::EmissiveMaterialsChanged |
        U::EnvMapChanged | U::RenderSettingsChanged | U::RecompileNeeded | U::CameraSwitched;
    if (is_set(flags, rtdgiHardChanges)) { mKajiyaRTDGI.reset = true; mLumenScreenProbe.reset = true; mComparisonDirectState.reset = true; }
    // Camera motion is reprojected. Invalidate cached radiance on lighting/geometry/material edits.
    if (is_set(flags, cacheChanges | U::CameraSwitched)) mRestirResetPending = true;
    // Camera::History is reported as CameraPropertiesChanged one frame after a
    // move. It must not invalidate the history that motion vectors reproject.
    if (is_set(flags, U::CameraPropertiesChanged) && mpScene &&
        is_set(mpScene->getCamera()->getChanges(), Camera::Changes::Frustum | Camera::Changes::Aperture | Camera::Changes::FocalDistance))
    {
        mRestirResetPending = true;
        mKajiyaRTDGI.reset = true;
    }
}

void RTXGIDDGI::buildRayProgram(RayProgram& ray, const char* shader, const char* entry)
{
    ProgramDesc desc;
    if (mOptions.sharc || mOptions.worldCacheSplitView || useAdaptiveLOD(mOptions)) desc.setShaderModel(ShaderModel::SM6_6);
    desc.addShaderModules(mpScene->getShaderModules());
    desc.addShaderLibrary(shader);
    desc.setMaxPayloadSize(32);
    desc.setMaxAttributeSize(mpScene->getRaytracingMaxAttributeSize());
    desc.setMaxTraceRecursionDepth(1);
    ray.table = RtBindingTable::create(2, 2, mpScene->getGeometryCount());
    ray.table->setRayGen(desc.addRayGen(entry));
    ray.table->setMiss(0, desc.addMiss("probeMiss"));
    ray.table->setMiss(1, desc.addMiss("shadowMiss"));
    if (mpScene->hasGeometryType(Scene::GeometryType::TriangleMesh))
    {
        const auto ids = mpScene->getGeometryIDs(Scene::GeometryType::TriangleMesh);
        ray.table->setHitGroup(0, ids, desc.addHitGroup("probeTriangleClosestHit", "probeTriangleAnyHit"));
        ray.table->setHitGroup(1, ids, desc.addHitGroup("", "shadowTriangleAnyHit"));
    }
    auto defines = mpScene->getSceneDefines();
    defines.add(mpSampleGenerator->getDefines());
    defines.add("PAD_RANDOM_NUMBERS", "0");
    defines.add("FG_FIXED_DEPTH", fixedDepthGather() ? "1" : "0");
    if (mOptions.worldCacheSplitView) defines.add("WC_SPLIT_VIEW", "1");
    defines.add("FG_COMMON_LIGHTING", mOptions.gatherLightingMode == GatherLightingMode::CommonCache ? "1" : "0");
    defines.add("FG_SHARED_PRIMARY", sharedPrimaryGather() ? "1" : "0");
    defines.add("LUMEN_SCREEN_PROBE_GATHER", mOptions.lumenScreenProbeGather ? "1" : "0");
    defines.add("SCREEN_PROBE_GATHER", mOptions.screenProbeGather ? "1" : "0");
    ray.program = Program::create(mpDevice, desc, defines);
    ray.program->setTypeConformances(mpScene->getTypeConformances());
    ray.vars = nullptr;
    ray.compute = nullptr;
    // Native RTDGI kernels are compute, not raygeneration emulations. The common
    // library keeps the scene/material bridge identical across the two pipelines.
    const std::string name(entry);
    if ((name.rfind("kjRtdgi", 0) == 0 && name != "kjRtdgiValidate" && name != "kjRtdgiCandidate") ||
        (name.rfind("lsp", 0) == 0 && name != "lspTrace") || name == "fgComparisonDirect")
    {
        ProgramDesc computeDesc;
        computeDesc.setShaderModel(ShaderModel::SM6_6);
        computeDesc.addShaderModules(mpScene->getShaderModules());
        computeDesc.addShaderLibrary(shader).csEntry(entry);
        computeDesc.addTypeConformances(mpScene->getTypeConformances());
        auto computeDefines = defines;
        computeDefines.add("KAJIYA_RTDGI", mOptions.kajiyaRTDGI ? "1" : "0");
        computeDefines.add("KAJIYA_CACHE", !fixedDepthGather() && mOptions.kajiya ? "1" : "0");
        computeDefines.add("LUMEN_WORLD_CACHE", !fixedDepthGather() && mOptions.worldCache && !mOptions.sharc && !mOptions.kajiya ? "1" : "0");
        computeDefines.add("SHARC_CACHE", !fixedDepthGather() && mOptions.sharc ? "1" : "0");
        computeDefines.add("COMMON_CACHE_GATHER", mOptions.commonCacheGather ? "1" : "0");
        ray.compute = ComputePass::create(mpDevice, computeDesc, computeDefines, false);
        ray.compute->getProgram()->setTypeConformances(mpScene->getTypeConformances());
        ray.program = ray.compute->getProgram();
    }
}

void RTXGIDDGI::createPrograms()
{
    // Compute passes capture scene shader modules/type conformances too.
    mAmdGI12.passes.clear();
    mAmdGI12.reset = true;
    for (uint32_t i = 0; i < 32; ++i) { mpProbeCapturePrograms[i] = nullptr; mpProbeCaptureVariables[i] = nullptr; }
    mpProbeCaptureProgram = nullptr; mpProbeCaptureVars = nullptr; mpProbeCaptureCull = nullptr; mpProbeMeshBounds = nullptr; mpProbeCaptureCompare = nullptr; mpProbeCaptureReference = nullptr; mpProbeCaptureDifference = nullptr;
    buildRayProgram(mTrace, kRayShader, "traceProbes");
    buildRayProgram(mRender, kRayShader, "render");
    buildRayProgram(mHalfGather, kRayShader, "gatherHalf");
    if (sharedPrimaryGather()) buildRayProgram(mComparisonDirect, kRayShader, "fgComparisonDirect");
    if (mOptions.lumenScreenProbeGather)
    {
        auto& l = mLumenScreenProbe;
        buildRayProgram(l.place, kRayShader, "lspPlace"); buildRayProgram(l.mark, kRayShader, "lspMark");
        buildRayProgram(l.spawn, kRayShader, "lspSpawn"); buildRayProgram(l.args, kRayShader, "lspBuildArgs"); buildRayProgram(l.screenData, kRayShader, "lspScreenData");
        buildRayProgram(l.importance, kRayShader, "lspImportance"); buildRayProgram(l.trace, kRayShader, "lspTrace"); buildRayProgram(l.aoDepth, kRayShader, "lspAODepth"); buildRayProgram(l.shortAO, kRayShader, "lspShortAO"); buildRayProgram(l.aoUpsample, kRayShader, "lspAOUpsample");
        buildRayProgram(l.scatter, kRayShader, "lspScatter"); buildRayProgram(l.spatial, kRayShader, "lspSpatial");
        buildRayProgram(l.sh, kRayShader, "lspSH"); buildRayProgram(l.irradiance, kRayShader, "lspIrradiance"); buildRayProgram(l.integrate, kRayShader, "lspIntegrate");
        buildRayProgram(l.temporal, kRayShader, "lspTemporal");
        l.reset = true;
    }
    if (mOptions.screenProbeGather)
    {
        buildRayProgram(mScreenProbePlace, kRayShader, "screenProbePlace");
        buildRayProgram(mScreenProbeAdaptive8, kRayShader, "screenProbePlaceAdaptive8");
        buildRayProgram(mScreenProbeAdaptive4, kRayShader, "screenProbePlaceAdaptive4");
        buildRayProgram(mScreenProbeTrace, kRayShader, "screenProbeTrace");
        buildRayProgram(mScreenProbeResolve, kRayShader, "screenProbeResolve");
    }
    if (mOptions.kajiyaRTDGI)
    {
        auto& k = mKajiyaRTDGI;
        buildRayProgram(k.bridge, kRayShader, "kjRtdgiBridge");
        buildRayProgram(k.composite, kRayShader, "kjRtdgiComposite");
        buildRayProgram(k.reprojectionMap, kRayShader, "kjRtdgiReprojectionMap");
        buildRayProgram(k.invalidityIntegrate, kRayShader, "kjRtdgiInvalidityIntegrate");
        buildRayProgram(k.aoTrace, kRayShader, "kjRtdgiAOTrace");
        buildRayProgram(k.aoSpatial, kRayShader, "kjRtdgiAOSpatial");
        buildRayProgram(k.aoUpsample, kRayShader, "kjRtdgiAOUpsample");
        buildRayProgram(k.aoTemporal, kRayShader, "kjRtdgiAOTemporal");
        buildRayProgram(k.lumenAODepth, kRayShader, "lspAODepth");
        buildRayProgram(k.lumenAOTrace, kRayShader, "lspShortAO");
        buildRayProgram(k.lumenAOUpsample, kRayShader, "lspAOUpsample");
        buildRayProgram(k.lumenAOTemporal, kRayShader, "kjRtdgiLumenAOTemporal");
        buildRayProgram(k.reproject, kRayShader, "kjRtdgiReproject");
        buildRayProgram(k.validate, kRayShader, "kjRtdgiValidate");
        buildRayProgram(k.candidate, kRayShader, "kjRtdgiCandidate");
        buildRayProgram(k.temporal, kRayShader, "kjRtdgiTemporal");
        buildRayProgram(k.spatial, kRayShader, "kjRtdgiSpatial");
        buildRayProgram(k.resolve, kRayShader, "kjRtdgiResolve");
        buildRayProgram(k.temporalFilter, kRayShader, "kjRtdgiTemporalFilter");
        buildRayProgram(k.spatialFilter, kRayShader, "kjRtdgiSpatialFilter");
        k.reset = true;
    }
    buildRayProgram(mRestirInitialProgram, kRayShader, "restirInitial");
    buildRayProgram(mRestirTemporalProgram, kRayShader, "restirTemporal");
    buildRayProgram(mRestirSpatialProgram, kRayShader, "restirSpatial");
    buildRayProgram(mRestirIntegrateProgram, kRayShader, "restirIntegrate");
    mKjAccessibility = {}; mKjValidate = {}; mKjTrace = {};
    for (auto& pass : mpKjLifecycle) pass = nullptr;
    mKjReset = true;
    mWorldCacheTrace = {};
    mpWorldCacheLightGrid = mpWorldCacheGenerate = mpWorldCacheLast = mpWorldCacheDirect = mpWorldCacheResolve = mpWorldCacheBackprop = mpWorldCacheRefine = nullptr;
    // WRC pipelines are compiled lazily and never replace the original traceProbes entry point.
    mWrcTrace = {};
    mpWrcBuild = mpWrcPrepare = mpWrcShade = mpWrcGather = mpWrcMaintain = nullptr;
    mWrcReallocate = true;
    mRebuildPrograms = false;
}

void RTXGIDDGI::allocateResources(RenderContext* context)
{
    if (mOptions.autoBounds)
    {
        const auto bounds = mpScene->getSceneBounds();
        const auto extent = max(bounds.extent(), float3(0.01f));
        const auto center = (bounds.minPoint + bounds.maxPoint) * 0.5f;
        // Keep scene surfaces inside the SDK's full-weight region. Its exterior
        // fade spans one probe spacing, so an inset volume darkens as density rises.
        // Add 5% of the scene extent on each side, independent of probe counts.
        mGridMin = center - extent * 0.55f;
        mGridMax = center + extent * 0.55f;
    }
    else { mGridMin = mOptions.gridMin; mGridMax = mOptions.gridMax; }
    mSpacing = (mGridMax - mGridMin) / float3(mOptions.counts - 1u);
    auto texture = [&](uint32_t width, uint32_t height)
    {
        return mpDevice->createTexture2D(width, height, ResourceFormat::RGBA32Float, mOptions.counts.y, 1, nullptr, kTextureFlags);
    };
    // SDK right-handed Y-up indexing: each array layer is an XZ plane.
    mpRayData = texture(mOptions.rays, mOptions.counts.x * mOptions.counts.z);
    mpIrradiance = texture(mOptions.counts.x * 8, mOptions.counts.z * 8);
    mpDistance = texture(mOptions.counts.x * 16, mOptions.counts.z * 16);
    mpProbeData = texture(mOptions.counts.x, mOptions.counts.z);
    mpVariability = texture(mOptions.counts.x * 8, mOptions.counts.z * 8);
    static_assert(sizeof(rtxgi::DDGIVolumeDescGPUPacked) == 128);
    mpVolume = mpDevice->createStructuredBuffer(128, 1, ResourceBindFlags::ShaderResource);
    mpDiagnostics = mpDevice->createStructuredBuffer(sizeof(uint32_t), 4, kTextureFlags);
    if (!mpBlendIrradiance)
    {
        mpRelocate = ComputePass::create(mpDevice, "RenderPasses/RTXGIDDGI/ProbeRelocation.cs.slang", "DDGIProbeRelocationCS");
        mpClassify = ComputePass::create(mpDevice, "RenderPasses/RTXGIDDGI/ProbeClassification.cs.slang", "DDGIProbeClassificationCS");
    }
    DefineList irradianceDefines = {{"RTXGI_DDGI_BLEND_RADIANCE", "1"}, {"RTXGI_DDGI_PROBE_NUM_TEXELS", "8"},
        {"RTXGI_DDGI_PROBE_NUM_INTERIOR_TEXELS", "6"}, {"RTXGI_DDGI_BLEND_RAYS_PER_PROBE", std::to_string(mOptions.rays)}};
    DefineList distanceDefines = {{"RTXGI_DDGI_BLEND_RADIANCE", "0"}, {"RTXGI_DDGI_PROBE_NUM_TEXELS", "16"},
        {"RTXGI_DDGI_PROBE_NUM_INTERIOR_TEXELS", "14"}, {"RTXGI_DDGI_BLEND_RAYS_PER_PROBE", std::to_string(mOptions.rays)}};
    mpBlendIrradiance = ComputePass::create(mpDevice, "RenderPasses/RTXGIDDGI/ProbeBlending.cs.slang", "DDGIProbeBlendingCS", irradianceDefines);
    mpBlendDistance = ComputePass::create(mpDevice, "RenderPasses/RTXGIDDGI/ProbeBlending.cs.slang", "DDGIProbeBlendingCS", distanceDefines);
    mReallocate = false;
    mWrcReallocate = true;
    mResetPending = true;
}

void RTXGIDDGI::clearHistory(RenderContext* context)
{
    for (auto texture : {mpRayData, mpIrradiance, mpDistance, mpProbeData, mpVariability})
        context->clearUAV(texture->getUAV().get(), float4(0.f));
    // SDK classification ACTIVE == 0; offsets start at zero.
    mUpdatedFrames = 0;
    mProbeCursor = mProbeBatchCount = mProbeSweeps = 0;
    mLastProbeBatchStart = mLastProbeBatchCount = 0;
    mProbeUpdatesTotal = 0;
    context->clearUAV(mpDiagnostics->getUAV().get(), uint4(0));
    mRandom.seed(1337);
    mWrcResetPending = true;
    mScreenCacheValid = false; // Previous-frame pixels carry the discarded probe history.
    mResetPending = false;
}

void RTXGIDDGI::allocateWrcResources()
{
    const uint32_t rayCount = mOptions.rays * mOptions.counts.x * mOptions.counts.y * mOptions.counts.z;
    std::vector<uint32_t> typeMap(1, std::numeric_limits<uint32_t>::max());
    mWrcTypeCount = 0;
    for (const auto type : mpScene->getMaterialSystem().getMaterialTypes())
    {
        const uint32_t id = uint32_t(type);
        if (id >= typeMap.size()) typeMap.resize(size_t(id) + 1, std::numeric_limits<uint32_t>::max());
        typeMap[id] = mWrcTypeCount++;
    }
    mWrcTypeCount = std::max(mWrcTypeCount, 1u);
    // One bounded active list per material shader type. A bucket can never contain
    // more than tableSize entries; separate segments avoid a CPU prefix-sum/readback.
    mpWrcHits = mpDevice->createStructuredBuffer(64, rayCount, kTextureFlags);
    mpWrcOwners = mpDevice->createStructuredBuffer(4, mOptions.wrcTableSize, kTextureFlags);
    mpWrcKeys = mpDevice->createStructuredBuffer(32, mOptions.wrcTableSize, kTextureFlags);
    mpWrcRadiance = mpDevice->createStructuredBuffer(16, mOptions.wrcTableSize, kTextureFlags);
    mpWrcLastUpdate = mpDevice->createStructuredBuffer(4, mOptions.wrcTableSize, kTextureFlags);
    mpWrcCounters = mpDevice->createStructuredBuffer(4, 18, kTextureFlags);
    mpWrcRaySlots = mpDevice->createStructuredBuffer(4, rayCount, kTextureFlags);
    mpWrcActiveSlots = mpDevice->createStructuredBuffer(4, mOptions.wrcTableSize * mWrcTypeCount, kTextureFlags);
    mpWrcActiveCounts = mpDevice->createStructuredBuffer(4, mWrcTypeCount, kTextureFlags);
    mpWrcDispatchArgs = mpDevice->createBuffer(size_t(mWrcTypeCount) * 12, kTextureFlags | ResourceBindFlags::IndirectArg);
    mpWrcTypeMap = mpDevice->createStructuredBuffer(4, uint32_t(typeMap.size()), ResourceBindFlags::ShaderResource,
        MemoryType::DeviceLocal, typeMap.data());
    mWrcAllocatedBytes = uint64_t(rayCount) * 68 + uint64_t(mOptions.wrcTableSize) * (56 + 4 * mWrcTypeCount) +
        uint64_t(mWrcTypeCount) * 16 + typeMap.size() * 4 + 72;
    mWrcReallocate = false;
    mWrcResetPending = true;
}

void RTXGIDDGI::clearWrc(RenderContext* context)
{
    context->clearUAV(mpWrcLastUpdate->getUAV().get(), uint4(0));
    context->clearUAV(mpWrcRadiance->getUAV().get(), float4(0.f));
    context->clearUAV(mpWrcCounters->getUAV().get(), uint4(0));
    // Final-gather lookups stop probing at a never-written key (valid == 0).
    context->clearUAV(mpWrcKeys->getUAV().get(), uint4(0));
    context->uavBarrier(mpWrcLastUpdate.get());
    context->uavBarrier(mpWrcRadiance.get());
    context->uavBarrier(mpWrcKeys.get());
    mWrcResetPending = false;
    ++mWrcInvalidations;
}

void RTXGIDDGI::bindWrcProgram(RayProgram& ray, const RenderData& data)
{
    bindRayProgram(ray, data);
    bindWrcResources(ray.vars->getRootVar());
}

void RTXGIDDGI::bindWrcResources(const ShaderVar& root, uint32_t shaderBucket)
{
    root["gWrcHits"] = mpWrcHits;
    root["gWrcOwners"] = mpWrcOwners;
    root["gWrcKeys"] = mpWrcKeys;
    root["gWrcRadiance"] = mpWrcRadiance;
    root["gWrcLastUpdate"] = mpWrcLastUpdate;
    root["gWrcCounters"] = mpWrcCounters;
    root["gWrcRaySlots"] = mpWrcRaySlots;
    root["gWrcActiveSlots"] = mpWrcActiveSlots;
    root["gWrcActiveCounts"] = mpWrcActiveCounts;
    // Only prepareWRC writes this buffer. In shadeWRC it is an indirect argument,
    // so do not also bind its UAV (Falcor transitions every bound UAV).
    root["gWrcDispatchArgs"] = ref<Buffer>();
    root["gWrcTypeMap"] = mpWrcTypeMap;
    auto cb = root["WrcCB"];
    root["PerFrameCB"]["gProbeBatchStart"] = mProbeCursor;
    root["PerFrameCB"]["gProbeBatchCount"] = mProbeBatchCount;
    cb["gWrcTableSize"] = mOptions.wrcTableSize;
    cb["gWrcPersistentCache"] = uint32_t(mOptions.wrcPersistentCache);
    cb["gWrcPersistentMaxAge"] = mOptions.wrcPersistentMaxAge;
    cb["gWrcMaxAge"] = mOptions.wrcMaxAge;
    cb["gWrcFrame"] = mUpdatedFrames + 1;
    cb["gWrcCellSize"] = mOptions.wrcCellSize;
    cb["gWrcShadeSamples"] = mOptions.wrcShadeSamples;
    cb["gWrcBypassSharing"] = uint32_t(mOptions.wrcBypassSharing);
    cb["gWrcLodDistance"] = mOptions.wrcLodDistance;
    cb["gWrcCamera"] = mWrcCamera;
    cb["gWrcMaxLod"] = mOptions.wrcMaxLod;
    cb["gWrcProbeLimit"] = mOptions.wrcProbeLimit;
    cb["gWrcTypeCount"] = mWrcTypeCount;
    cb["gWrcGroupByMaterial"] = uint32_t(mOptions.wrcGroupByMaterial);
    cb["gWrcStressMode"] = mOptions.wrcStressMode;
    cb["gWrcStressIterations"] = mOptions.wrcStressIterations;
    cb["gWrcStressStats"] = uint32_t(mOptions.wrcStressStats);
    cb["gWrcShaderBucket"] = shaderBucket;
    cb["gWrcRayCount"] = mOptions.rays * mOptions.counts.x * mOptions.counts.y * mOptions.counts.z;
}

// Final gather reads the cache written by the latest probe update.
void RTXGIDDGI::bindWrcLookup(const ShaderVar& root)
{
    root["gWrcKeys"] = mpWrcKeys;
    root["gWrcRadiance"] = mpWrcRadiance;
    root["gWrcLastUpdate"] = mpWrcLastUpdate;
    auto cb = root["WrcCB"];
    cb["gWrcTableSize"] = mpWrcKeys && !mWrcResetPending && !mWrcReallocate ? mOptions.wrcTableSize : 0u; // Frozen invalidated caches must not be queried.
    cb["gWrcPersistentCache"] = uint32_t(mOptions.wrcPersistentCache);
    cb["gWrcPersistentMaxAge"] = mOptions.wrcPersistentMaxAge;
    cb["gWrcMaxAge"] = mOptions.wrcMaxAge;
    cb["gWrcFrame"] = mUpdatedFrames; // Entries of the latest update carry this index.
    cb["gWrcCellSize"] = mOptions.wrcCellSize;
    cb["gWrcLodDistance"] = mOptions.wrcLodDistance;
    cb["gWrcMaxLod"] = mOptions.wrcMaxLod;
    cb["gWrcProbeLimit"] = mOptions.wrcProbeLimit;
    cb["gWrcCamera"] = mWrcCamera;
}

void RTXGIDDGI::prepareScreenCache(const uint2& frameDim)
{
    const bool half = mOptions.halfResolutionGather;
    const uint2 size = half ? max(frameDim / uint2(2), uint2(1)) : frameDim;
    if (!mpScreenCacheColor[0] || mpScreenCacheColor[0]->getWidth() != size.x || mpScreenCacheColor[0]->getHeight() != size.y ||
        mScreenCacheHalf != half)
    {
        for (uint32_t i = 0; i < 2; ++i)
        {
            mpScreenCacheColor[i] = mpDevice->createTexture2D(size.x, size.y, ResourceFormat::RGBA32Float, 1, 1, nullptr, kTextureFlags);
            mpScreenCachePos[i] = mpDevice->createTexture2D(size.x, size.y, ResourceFormat::RGBA32Float, 1, 1, nullptr, kTextureFlags);
        }
        mScreenCacheHalf = half;
        mScreenCacheValid = false;
    }
}

ref<ComputePass> RTXGIDDGI::createWrcCompute(const char* entry)
{
    ProgramDesc desc;
    desc.addShaderModules(mpScene->getShaderModules());
    desc.addShaderLibrary(kWrcComputeShader).csEntry(entry);
    desc.addTypeConformances(mpScene->getTypeConformances());
    auto defines = mpScene->getSceneDefines();
    defines.add(mpSampleGenerator->getDefines());
    defines.add("PAD_RANDOM_NUMBERS", "0");
    return ComputePass::create(mpDevice, desc, defines, false);
}

void RTXGIDDGI::bindWrcCompute(RenderContext* context, const ref<ComputePass>& pass, const RenderData& data, uint32_t shaderBucket)
{
    auto program = pass->getProgram();
    bool mathChanged = program->addDefine("WRC_FAST_PATH", mOptions.wrcFastPath ? "1" : "0");
    mathChanged |= program->addDefine("DDGI_HOIST_NORMAL_OCT",mOptions.hoistNormalOct ? "1" : "0");
    mathChanged |= program->addDefine("DDGI_SKIP_DIRECTION_NORMALIZE",mOptions.skipDirectionNormalize ? "1" : "0");
    bool tetraChanged = program->addDefine("DDGI_TETRAHEDRAL", mOptions.tetrahedralInterpolation ? "1" : "0");
    bool changed = program->addDefine("USE_ANALYTIC_LIGHTS", mpScene->useAnalyticLights() ? "1" : "0");
    changed |= tetraChanged || mathChanged;
    changed |= program->addDefine("USE_EMISSIVE_LIGHTS", mpScene->useEmissiveLights() ? "1" : "0");
    changed |= program->addDefine("USE_ENV_LIGHT", mpScene->useEnvLight() ? "1" : "0");
    changed |= program->addDefine("USE_ENV_BACKGROUND", mpScene->useEnvBackground() ? "1" : "0");
    changed |= program->addDefine("OUTPUT_INDIRECT", "0");
    changed |= program->addDefine("HAS_DIRECT_LIGHTING", "0");
    changed |= program->addDefine("is_valid_gViewW", "0");
    changed |= program->addDefine("WRC_STRESS_ENABLED", mOptions.wrcStressMode && mOptions.wrcStressIterations ? "1" : "0");
    if (changed || !pass->hasVars()) pass->setVars(ProgramVars::create(mpDevice, program.get()));
    auto root = pass->getRootVar();
    mpScene->bindShaderDataForRaytracing(context, root["gScene"], 0);
    mpSampleGenerator->bindShaderData(root);
    root["DDGIVolumes"] = mpVolume;
    root["gRayData"] = mpRayData;
    root["gIrradiance"] = mpIrradiance;
    root["gDistance"] = mpDistance;
    root["gProbeData"] = mpProbeData;
    root["gProbeSampler"] = mpSampler;
    root["gDiagnostics"] = mpDiagnostics;
    if (mpEnvMapSampler && mpScene->useEnvLight()) mpEnvMapSampler->bindShaderData(root["gEnvMapSampler"]);
    if (mpEnvMapSampler && (mpScene->useEnvLight() || mpScene->useEnvBackground()))
        root["gSafeEnvironment"] = mpEnvMapSampler->getEnvMap()->getEnvMap();
    root["PerFrameCB"]["gFrameCount"] = mFrame;
    root["PerFrameCB"]["gHistoryValid"] = mUpdatedFrames > 0;
    bindWrcResources(root, shaderBucket);
    if (pass == mpWrcPrepare) root["gWrcDispatchArgs"] = mpWrcDispatchArgs;
}

void RTXGIDDGI::traceWithWrc(RenderContext* context, const RenderData& data)
{
    if (!mWrcTrace.program)
    {
        buildRayProgram(mWrcTrace, kWrcShader, "traceWRC");
        mpWrcMaintain = createWrcCompute("maintainWRC");
        mpWrcBuild = createWrcCompute("buildWRC");
        mpWrcPrepare = createWrcCompute("prepareWRC");
        mpWrcShade = createWrcCompute("shadeWRC");
        mpWrcGather = createWrcCompute("gatherWRC");
    }
    if (mWrcReallocate) allocateWrcResources();
    if (mWrcResetPending) clearWrc(context);
    // Distance levels are relative to this camera; final gather uses the same one.
    mWrcCamera = mpScene->getCamera()->getPosition();
    if (!mOptions.wrcPersistentCache) context->clearUAV(mpWrcOwners->getUAV().get(), uint4(0xffffffffu));
    context->clearUAV(mpWrcCounters->getUAV().get(), uint4(0));
    context->clearUAV(mpWrcActiveCounts->getUAV().get(), uint4(0));
    context->uavBarrier(mpWrcOwners.get());
    context->uavBarrier(mpWrcCounters.get());
    context->uavBarrier(mpWrcActiveCounts.get());
    if (mOptions.wrcPersistentCache)
    {
        FALCOR_PROFILE(context, "WRCMaintain");
        bindWrcCompute(context, mpWrcMaintain, data);
        mpWrcMaintain->execute(context, uint3(mOptions.wrcTableSize, 1, 1));
        for (const auto& buffer : {mpWrcOwners, mpWrcKeys, mpWrcLastUpdate, mpWrcCounters})
            context->uavBarrier(buffer.get());
    }
    const uint3 dimensions(mOptions.rays, mProbeBatchCount, 1);
    const uint32_t rayCount = mOptions.wrcFastPath ? mOptions.rays * mProbeBatchCount :
        mOptions.rays * mOptions.counts.x * mOptions.counts.y * mOptions.counts.z;
    // Match the linear indexing in buildWRC/gatherWRC without exceeding D3D12's
    // 65535 thread groups per dimension at the largest supported probe grid.
    constexpr uint32_t linearWidth = 65535u * 64u;
    const uint3 linearDimensions(std::min(rayCount, linearWidth), (rayCount + linearWidth - 1u) / linearWidth, 1u);
    {
        FALCOR_PROFILE(context, "WRCTrace");
        bindWrcProgram(mWrcTrace, data);
        mpScene->raytrace(context, mWrcTrace.program.get(), mWrcTrace.vars, dimensions);
    }
    context->uavBarrier(mpWrcHits.get());
    context->uavBarrier(mpRayData.get());
    context->uavBarrier(mpWrcCounters.get());
    {
        FALCOR_PROFILE(context, "WRCBuild");
        bindWrcCompute(context, mpWrcBuild, data);
        mpWrcBuild->execute(context, linearDimensions);
    }
    for (const auto& buffer : {mpWrcOwners, mpWrcRaySlots, mpWrcActiveSlots, mpWrcActiveCounts, mpWrcCounters})
        context->uavBarrier(buffer.get());
    {
        FALCOR_PROFILE(context, "WRCPrepare");
        bindWrcCompute(context, mpWrcPrepare, data);
        mpWrcPrepare->execute(context, uint3(getWrcDispatchCount(), 1, 1));
    }
    context->uavBarrier(mpWrcDispatchArgs.get());
    {
        FALCOR_PROFILE(context, "WRCShade");
        for (uint32_t bucket = 0; bucket < getWrcDispatchCount(); ++bucket)
        {
            bindWrcCompute(context, mpWrcShade, data, bucket);
            // One record per material type, or one mixed list when grouping is disabled.
            mpWrcShade->executeIndirect(context, mpWrcDispatchArgs.get(), uint64_t(bucket) * 12);
        }
    }
    context->uavBarrier(mpWrcKeys.get());
    context->uavBarrier(mpWrcRadiance.get());
    context->uavBarrier(mpWrcLastUpdate.get());
    context->uavBarrier(mpWrcCounters.get());
    context->uavBarrier(mpDiagnostics.get());
    {
        FALCOR_PROFILE(context, "WRCGather");
        bindWrcCompute(context, mpWrcGather, data);
        mpWrcGather->execute(context, linearDimensions);
    }
    context->uavBarrier(mpWrcCounters.get());
}

void RTXGIDDGI::drawWrcCells(RenderContext* context, const ref<Texture>& color)
{
    if (!mOptions.showWrcCells || !wrcActive() || mOptions.wrcBypassSharing || !mUpdatedFrames ||
        mWrcReallocate || mWrcResetPending || !mpWrcKeys || !mpWrcDebugDepth) return;
    FALCOR_PROFILE(context, "WRCCellOverlay");
    if (!mpWrcDebugDraw)
    {
        mpWrcDebugPrepare = ComputePass::create(mpDevice, kWrcDebugShader, "prepareDebug");
        mpWrcDebugDraw = RasterPass::create(mpDevice, kWrcDebugShader, "vsMain", "psMain");
        auto state = mpWrcDebugDraw->getState();
        state->setVao(Vao::create(Vao::Topology::LineList));
        state->setRasterizerState(RasterizerState::create(RasterizerState::Desc().setCullMode(RasterizerState::CullMode::None)));
        state->setDepthStencilState(DepthStencilState::create(DepthStencilState::Desc().setDepthEnabled(false).setDepthWriteMask(false)));
        BlendState::Desc blend;
        blend.setRtBlend(0, true).setRtParams(0, BlendState::BlendOp::Add, BlendState::BlendOp::Add,
            BlendState::BlendFunc::SrcAlpha, BlendState::BlendFunc::OneMinusSrcAlpha,
            BlendState::BlendFunc::Zero, BlendState::BlendFunc::One);
        state->setBlendState(BlendState::create(blend));
        mpWrcDebugFbo = Fbo::create(mpDevice);
    }
    if (!mpWrcDebugArgs || mpWrcDebugArgs->getSize() != size_t(mWrcTypeCount) * 16)
        mpWrcDebugArgs = mpDevice->createBuffer(size_t(mWrcTypeCount) * 16, kTextureFlags | ResourceBindFlags::IndirectArg);
    auto prepare = mpWrcDebugPrepare->getRootVar();
    prepare["gActiveCounts"] = mpWrcActiveCounts;
    prepare["gDrawArgs"] = mpWrcDebugArgs;
    prepare["DebugCB"]["gTypeCount"] = getWrcDispatchCount();
    prepare["DebugCB"]["gTableSize"] = mOptions.wrcTableSize;
    mpWrcDebugPrepare->execute(context, uint3(getWrcDispatchCount(), 1, 1));
    context->uavBarrier(mpWrcDebugArgs.get());
    context->uavBarrier(mpWrcDebugDepth.get());
    mpWrcDebugFbo->attachColorTarget(color, 0);
    mpWrcDebugDraw->getState()->setFbo(mpWrcDebugFbo);
    auto root = mpWrcDebugDraw->getRootVar();
    root["gKeys"] = mpWrcKeys;
    root["gActiveSlots"] = mpWrcActiveSlots;
    root["gSurfaceDistance"] = mpWrcDebugDepth;
    auto cb = root["DebugCB"];
    cb["gViewProj"] = mpScene->getCamera()->getViewProjMatrix();
    cb["gCameraPosition"] = mpScene->getCamera()->getPosition();
    cb["gBaseCellWidth"] = mOptions.wrcCellSize;
    cb["gTableSize"] = mOptions.wrcTableSize;
    cb["gLodFilter"] = mOptions.wrcCellsLod;
    cb["gXRay"] = mOptions.wrcCellsXRay;
    cb["gOpacity"] = mOptions.wrcCellsOpacity;
    for (uint32_t bucket = 0; bucket < getWrcDispatchCount(); ++bucket)
    {
        cb["gBucket"] = bucket;
        context->drawIndirect(mpWrcDebugDraw->getState().get(), mpWrcDebugDraw->getVars().get(),
            1, mpWrcDebugArgs.get(), uint64_t(bucket) * 16, nullptr, 0);
    }
}

void RTXGIDDGI::uploadConstants()
{
    rtxgi::DDGIVolumeDescGPU volume = {};
    const auto center = (mGridMin + mGridMax) * 0.5f;
    const float scale = std::min(mSpacing.x, std::min(mSpacing.y, mSpacing.z));
    volume.origin = {center.x, center.y, center.z};
    volume.rotation = {0.f, 0.f, 0.f, 1.f};
    std::uniform_real_distribution<float> uniform(0.f, 1.f);
    const float a = uniform(mRandom), b = 6.28318530718f * uniform(mRandom), c = 6.28318530718f * uniform(mRandom);
    volume.probeRayRotation = {std::sqrt(1.f - a) * std::sin(b), std::sqrt(1.f - a) * std::cos(b),
                               std::sqrt(a) * std::sin(c), std::sqrt(a) * std::cos(c)};
    volume.probeSpacing = {mSpacing.x, mSpacing.y, mSpacing.z};
    volume.probeCounts = {int(mOptions.counts.x), int(mOptions.counts.y), int(mOptions.counts.z)};
    volume.probeNumRays = int(mOptions.rays);
    volume.probeNumIrradianceInteriorTexels = 6;
    volume.probeNumDistanceInteriorTexels = 14;
    // Bootstrap an empty volume without applying a long steady-state history.
    volume.probeHysteresis = std::min(mOptions.hysteresis, float(mProbeSweeps) / float(mProbeSweeps + 1u));
    volume.probeMaxRayDistance = std::max(length(mGridMax - mGridMin) * 2.f, 1.f);
    volume.probeNormalBias = mOptions.normalBias * scale;
    volume.probeViewBias = mOptions.viewBias * scale;
    volume.probeDistanceExponent = 50.f;
    volume.probeIrradianceEncodingGamma = 5.f;
    volume.probeIrradianceThreshold = 0.25f;
    volume.probeBrightnessThreshold = mProbeSweeps < 32 ? std::numeric_limits<float>::max() : 0.10f;
    volume.probeRandomRayBackfaceThreshold = 0.10f;
    volume.probeFixedRayBackfaceThreshold = 0.25f;
    volume.probeMinFrontfaceDistance = mOptions.minFrontfaceDistance * scale;
    volume.probeRayDataFormat = 6; // SDK F32x4
    volume.probeIrradianceFormat = 6;
    volume.probeRelocationEnabled = mOptions.relocation;
    volume.probeClassificationEnabled = mOptions.classification;
    volume.probeVariabilityEnabled = false;
    const auto packed = rtxgi::PackDDGIVolumeDescGPU(volume);
    mpVolume->setBlob(&packed, 0, sizeof(packed));
}

void RTXGIDDGI::bindRayProgram(RayProgram& ray, const RenderData& data)
{
    // Camera-side cache lookup retains its baseline shader variant: the masked
    // lookup/diagnostic variant regressed HalfGather in batched Sponza.
    bool rasterChanged = ray.program->addDefine("WRC_FAST_PATH", mOptions.wrcFastPath && &ray == &mWrcTrace ? "1" : "0");
    rasterChanged |= ray.program->addDefine("RASTER_PROBE_CAPTURE",mOptions.rasterProbeUpdate && &ray == &mTrace ? "1" : "0");
    bool mathChanged = ray.program->addDefine("DDGI_HOIST_NORMAL_OCT",mOptions.hoistNormalOct ? "1" : "0");
    mathChanged |= ray.program->addDefine("DDGI_SKIP_DIRECTION_NORMALIZE",mOptions.skipDirectionNormalize ? "1" : "0");
    bool tetraChanged = ray.program->addDefine("DDGI_TETRAHEDRAL", mOptions.tetrahedralInterpolation ? "1" : "0");
    bool changed = ray.program->addDefine("LUMEN_WORLD_CACHE", !fixedDepthGather() && mOptions.worldCache && !mOptions.sharc && !mOptions.kajiya && !mOptions.amdGI12 ? "1" : "0");
    changed |= tetraChanged || mathChanged || rasterChanged;
    changed |= ray.program->addDefine("SHARC_CACHE", !fixedDepthGather() && mOptions.sharc ? "1" : "0");
    changed |= ray.program->addDefine("AMD_GI12_CACHE", !fixedDepthGather() && mOptions.amdGI12 ? "1" : "0");
    changed |= ray.program->addDefine("AMD_GI12_NATIVE_GATHER", mOptions.amdGI12 && mOptions.amdGI12NativeGather ? "1" : "0");
    changed |= ray.program->addDefine("AMD_GI12_DIAGNOSTICS", mOptions.amdGI12 && mOptions.amdGI12Diagnostics ? "1" : "0");
    changed |= ray.program->addDefine("KAJIYA_CACHE", !fixedDepthGather() && mOptions.kajiya ? "1" : "0");
    changed |= ray.program->addDefine("KAJIYA_DIAGNOSTICS", mOptions.kajiyaDiagnostics ? "1" : "0");
    changed |= ray.program->addDefine("HASH_GRID_COMPACT", mOptions.sharcCompact ? "1" : "0");
    changed |= ray.program->addDefine("SHARC_LOCAL_ONLY_GATHER", mOptions.sharcLocalOnlyGather ? "1" : "0");
    changed |= ray.program->addDefine("COMMON_CACHE_GATHER", mOptions.commonCacheGather ? "1" : "0");
    const bool indirectOnly = mOptions.cacheIndirectOnly && mOptions.worldCache && !mOptions.kajiya && !mOptions.amdGI12 && !fixedDepthGather();
    changed |= ray.program->addDefine("CACHE_INDIRECT_ONLY", indirectOnly ? "1" : "0");
    changed |= ray.program->addDefine("WC_ADAPTIVE", useAdaptiveLOD(mOptions) ? "1" : "0");
    changed |= ray.program->addDefine("WC_NEAR_HIT", needsWorldCacheAuxLighting(mOptions) && &ray != &mWorldCacheTrace ? "1" : "0");
    changed |= ray.program->addDefine("SHARC_UPDATE", mOptions.sharc && &ray == &mWorldCacheTrace ? "1" : "0");
    changed |= ray.program->addDefine("SHARC_QUERY", mOptions.sharc && &ray != &mWorldCacheTrace ? "1" : "0");
    changed |= ray.program->addDefine("USE_ANALYTIC_LIGHTS", mpScene->useAnalyticLights() ? "1" : "0");
    changed |= ray.program->addDefine("USE_EMISSIVE_LIGHTS", mpScene->useEmissiveLights() ? "1" : "0");
    changed |= ray.program->addDefine("USE_ENV_LIGHT", mpScene->useEnvLight() ? "1" : "0");
    changed |= ray.program->addDefine("USE_ENV_BACKGROUND", mpScene->useEnvBackground() ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_INDIRECT", data.getTexture("indirect") ? "1" : "0");
    changed |= ray.program->addDefine("is_valid_gViewW", data.getTexture("viewW") ? "1" : "0");
    changed |= ray.program->addDefine("HAS_DIRECT_LIGHTING", data.getTexture("directLighting") ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_GATHER_DIFFUSE", data.getTexture("gatherDiffuse") ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_GATHER_SPECULAR", data.getTexture("gatherSpecular") ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_DIFFUSERADIANCEHITDIST", data.getTexture("diffuseRadianceHitDist") ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_SPECULARRADIANCEHITDIST", data.getTexture("specularRadianceHitDist") ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_DIFFUSEREFLECTANCE", data.getTexture("diffuseReflectance") ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_SPECULARREFLECTANCE", data.getTexture("specularReflectance") ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_UNFILTEREDCOLOR", data.getTexture("unfilteredColor") ? "1" : "0");
    changed |= ray.program->addDefine("SPLIT_HALF_GATHER",
        mOptions.finalGather && mOptions.halfResolutionGather && !mOptions.showWrcCells ? "1" : "0");
    changed |= ray.program->addDefine("OUTPUT_RESTIR_DEBUG", data.getTexture("restirDebug") ? "1" : "0");
    changed |= ray.program->addDefine("RESTIR_MOTION", data.getTexture("mvec") ? "1" : "0");
    changed |= ray.program->addDefine("RESTIR_GATHER", restirActive() ? "1" : "0");
    changed |= ray.program->addDefine("LUMEN_SCREEN_PROBE_GATHER", mOptions.lumenScreenProbeGather ? "1" : "0");
    changed |= ray.program->addDefine("LSP_WORLD_MOTION", data.getTexture("mvecW") ? "1" : "0");
    changed |= ray.program->addDefine("FG_FIXED_DEPTH", fixedDepthGather() ? "1" : "0");
    changed |= ray.program->addDefine("FG_COMMON_LIGHTING", mOptions.gatherLightingMode == GatherLightingMode::CommonCache ? "1" : "0");
    changed |= ray.program->addDefine("FG_SHARED_PRIMARY", sharedPrimaryGather() ? "1" : "0");
    changed |= ray.program->addDefine("FG_RAY_STATS", mOptions.gatherRayStats ? "1" : "0");
    changed |= ray.program->addDefine("SCREEN_PROBE_GATHER", mOptions.screenProbeGather ? "1" : "0");
    changed |= ray.program->addDefine("KAJIYA_RTDGI", mOptions.kajiyaRTDGI ? "1" : "0");
    changed |= ray.program->addDefine("KAJIYA_RTDGI_OCCLUSION", data.getTexture("rtdgiOcclusion") ? "1" : "0");
    // Only the camera programs read the final-gather caches; probe/WRC tracers never do.
    const bool gatherProgram = &ray == &mRender || &ray == &mHalfGather;
    const auto view = activeWorldCacheView(mOptions);
    changed |= ray.program->addDefine("FG_WC_VIEW", view != WorldCacheView::Default ? "1" : "0");
    const bool reflections = gatherProgram && usesFullResolutionReflections();
    changed |= ray.program->addDefine("FG_TRADITIONAL_REFLECTIONS", reflections ? "1" : "0");
    const bool useWrcLookup = gatherProgram && wrcActive() && mOptions.enableGI;
    const bool useScreenCache = gatherProgram && screenCacheActive();
    changed |= ray.program->addDefine("FINAL_GATHER_WRC", useWrcLookup ? "1" : "0");
    changed |= ray.program->addDefine("FINAL_GATHER_SCREEN_CACHE", useScreenCache ? "1" : "0");
    if (changed) ray.vars = nullptr;
    if (!ray.vars && !ray.compute)
    {
        ray.vars = RtProgramVars::create(mpDevice, ray.program, ray.table);
        mpSampleGenerator->bindShaderData(ray.vars->getRootVar());
    }
    if (ray.compute && (changed || !ray.compute->getVars())) ray.compute->setVars(nullptr);
    auto root = ray.compute ? ray.compute->getRootVar() : ray.vars->getRootVar();
    if (ray.compute) mpSampleGenerator->bindShaderData(root);
    if (fixedDepthGather()) {} // No external cache bindings or maintenance in comparison mode.
    else if (mOptions.amdGI12) bindAmdGI12(root);
    else if (mOptions.kajiya) bindKajiya(root);
    else if (mOptions.sharc) bindSharc(root);
    else if (mOptions.worldCache) bindWorldCache(root, &ray == &mWorldCacheTrace ? 2u : 0u);
    if (useWrcLookup) bindWrcLookup(root);
    if (useWrcLookup || useScreenCache) root["gFgCacheCounters"] = mpFgCacheCounters;
    if (useScreenCache)
    {
        const uint32_t read = mScreenCacheWrite ^ 1u;
        root["gScreenCacheColor"] = mpScreenCacheColor[read];
        root["gScreenCachePos"] = mpScreenCachePos[read];
        root["gScreenCacheColorOut"] = mpScreenCacheColor[mScreenCacheWrite];
        root["gScreenCachePosOut"] = mpScreenCachePos[mScreenCacheWrite];
    }
    root["DDGIVolumes"] = mpVolume;
    root["gRayData"] = mpRayData;
    root["gIrradiance"] = mpIrradiance;
    root["gDistance"] = mpDistance;
    root["gProbeData"] = mpProbeData;
    root["gProbeSampler"] = mpSampler;
    root["gDiagnostics"] = mpDiagnostics;
    if (mpEnvMapSampler && mpScene->useEnvLight()) mpEnvMapSampler->bindShaderData(root["gEnvMapSampler"]);
    if (mpEnvMapSampler && (mpScene->useEnvLight() || mpScene->useEnvBackground()))
        root["gSafeEnvironment"] = mpEnvMapSampler->getEnvMap()->getEnvMap();
    if (restirActive())
    {
        root["gReservoirHistory"] = mpRestirHistory;
        root["gReservoirInput"] = mpRestirInput;
        root["gReservoirOutput"] = mpRestirOutput;
        root["gReservoirTemporal"] = mpRestirTemporal;
        if (data.getTexture("mvec")) root["gMotionVectors"] = data.getTexture("mvec");
        if (data.getTexture("restirDebug")) root["gRestirDebug"] = data.getTexture("restirDebug");
    }
    if (mOptions.kajiyaRTDGI)
    {
        bindKajiyaRTDGI(root, ray);
        if (data.getTexture("restirDebug")) root["gRestirDebug"] = data.getTexture("restirDebug");
        if (data.getTexture("rtdgiOcclusion")) root["gKrtOcclusion"] = mOptions.kajiyaRTDGIAO ? data.getTexture("rtdgiOcclusion") : ref<Texture>();
        if (data.getTexture("mvec")) root["gMotionVectors"] = data.getTexture("mvec");
    }
    if (sharedPrimaryGather() && &ray == &mComparisonDirect) bindComparisonDirect(root);
    if (mOptions.gatherRayStats) root["gGatherRayCounters"] = mpGatherRayCounters;
    if (mOptions.lumenScreenProbeGather)
    {
        bindLumenScreenProbe(root, ray);
        if (data.getTexture("mvec")) root["gLspMotion"] = data.getTexture("mvec");
        if (data.getTexture("mvecW")) root["gLspMotionW"] = data.getTexture("mvecW");
    }
    if (mOptions.screenProbeGather)
    {
        root["gScreenProbeIrradiance"] = mpScreenProbeIrradiance;
        root["gScreenProbeData"] = mpScreenProbeData;
        root["gScreenProbeMap8"] = mpScreenProbeMap8;
        root["gScreenProbeMap4"] = mpScreenProbeMap4;
        root["gScreenProbeCounters"] = mpScreenProbeCounters;
        root["ScreenProbeCB"]["gScreenProbeAdaptiveCapacity"] = mScreenProbeAdaptiveCapacity;
    }
    root["gVBuffer"] = data.getTexture("vbuffer");
    root["gViewW"] = data.getTexture("viewW");
    if (data.getTexture("directLighting")) root["gDirectLighting"] = data.getTexture("directLighting");
    root["gOutputColor"] = data.getTexture("color");
    root["gWrcDebugDepth"] = mpWrcDebugDepth;
    if (data.getTexture("indirect")) root["gOutputIndirect"] = data.getTexture("indirect");
    if (data.getTexture("gatherDiffuse")) root["gOutputGatherDiffuse"] = data.getTexture("gatherDiffuse");
    if (data.getTexture("gatherSpecular")) root["gOutputGatherSpecular"] = data.getTexture("gatherSpecular");
    if (data.getTexture("diffuseRadianceHitDist")) root["gDiffuseRadianceHitDist"] = data.getTexture("diffuseRadianceHitDist");
    if (data.getTexture("specularRadianceHitDist")) root["gSpecularRadianceHitDist"] = data.getTexture("specularRadianceHitDist");
    if (data.getTexture("diffuseReflectance")) root["gDiffuseReflectance"] = data.getTexture("diffuseReflectance");
    if (data.getTexture("specularReflectance")) root["gSpecularReflectance"] = data.getTexture("specularReflectance");
    if (data.getTexture("unfilteredColor")) root["gUnfilteredColor"] = data.getTexture("unfilteredColor");
    if (mOptions.rasterProbeUpdate && &ray == &mTrace) {
        root["gRasterHits"] = mpProbeCaptureHits;
        root["RasterCB"]["gRasterOffset"] = mRasterOffset;
        root["RasterCB"]["gRasterSize"] = mOptions.probeCubemapSize;
    }
    auto cb = root["PerFrameCB"];
    cb["gFrameCount"] = mFrame;
    cb["gProbeBatchStart"] = mProbeCursor;
    cb["gProbeBatchCount"] = mProbeBatchCount;
    cb["gFrameDim"] = data.getDefaultTextureDims();
    cb["gAdjustPrimaryShadingNormals"] = mOptions.primaryShadingNormalCorrection &&
        data.getDictionary().getValue(kRenderPassGBufferAdjustShadingNormals, false);
    cb["gFinalGather"] = mOptions.finalGather;
    cb["gHalfResolutionGather"] = mOptions.halfResolutionGather;
    cb["gGatherOffset"] = mGatherOffset;
    cb["gRestirHistoryLength"] = mOptions.restirHistoryLength;
    cb["gRestirMaxAge"] = mOptions.restirMaxAge;
    cb["gRestirTemporalCellMapping"] = mOptions.restirTemporalCellMapping;
    cb["gRestirDim"] = mRestirDim;
    cb["gRestirPreviousViewProj"] = mRestirPreviousViewProj;
    cb["gRestirPreviousOffset"] = mRestirPreviousOffset;
    cb["gRestirHistoryValid"] = mRestirHistoryValid && mOptions.restirTemporal;
    cb["gRestirSpatialSamples"] = mOptions.restirSpatialSamples;
    cb["gRestirBiasCorrection"] = mOptions.restirBiasCorrection;
    cb["gRestirIntegrateSamples"] = mOptions.restirIntegrateSamples;
    cb["gRestirSpatialRadius"] = mOptions.restirSpatialRadius;
    cb["gRestirSpatialPassIndex"] = mRestirSpatialPassIndex;
    cb["gRestirIntegrateRadius"] = mOptions.restirIntegrateRadius;
    cb["gRestirFullResolution"] = mOptions.restirFullResolution;
    cb["gGatherDiffuse"] = mOptions.gatherDiffuse;
    cb["gGatherSpecular"] = view == WorldCacheView::Default && mOptions.gatherSpecular && !reflections;
    cb["gWCSpecular"] = view != WorldCacheView::DiffuseOnly;
    cb["gWCMixedHitCorrection"] = useMixedHitCorrection(mOptions);
    cb["gDiffuseHitLightingMode"] = uint32_t(diffuseHitLighting(mOptions));
    cb["gReflectionHitLighting"] = reflectionHitLighting(mOptions);
    cb["gReflectionMaxRoughness"] = mOptions.reflectionMaxRoughness;
    cb["gEnableGI"] = mOptions.enableGI;
    cb["gIndirectOnly"] = mOptions.indirectOnly;
    cb["gUseRTXDI"] = mOptions.useRTXDI;
    cb["gShowWrcCells"] = bool(mpWrcDebugDepth) && (mOptions.showProbes || (mOptions.showWrcCells && wrcActive() && !mOptions.wrcBypassSharing));
    cb["gHistoryValid"] = mUpdatedFrames > 0;
    cb["gIntensity"] = mOptions.intensity;
    cb["gProbeRadius"] = std::min(mSpacing.x, std::min(mSpacing.y, mSpacing.z)) * 0.08f;
    cb["gScreenCachePrevViewProj"] = mScreenCachePrevViewProj;
    cb["gScreenCachePrevCamera"] = mScreenCachePrevCamera;
    cb["gScreenCacheValid"] = useScreenCache && mScreenCacheValid;
    cb["gScreenCachePrevOffset"] = mScreenCachePrevOffset;
    // Nearest half-resolution sample is up to ~1.5 gather pixels away; at 1080p and a
    // 67 degree FOV that is ~0.4% of the camera distance. Allow slanted surfaces.
    cb["gScreenCacheTolerance"] = 0.02f;
}

void RTXGIDDGI::updateProbes(RenderContext* context)
{
    const auto bind = [&](const ref<ComputePass>& pass)
    {
        auto root = pass->getRootVar();
        root["ProbeBatchCB"]["gBatchStart"] = mProbeCursor;
        root["ProbeBatchCB"]["gBatchCount"] = mProbeBatchCount;
        root["ProbeBatchCB"]["gBatchTotal"] = mOptions.counts.x * mOptions.counts.y * mOptions.counts.z;
        root["DDGI"]["volumeIndex"] = 0u;
        root["DDGIVolumes"] = mpVolume;
        root["RayData"] = mpRayData;
        root["ProbeData"] = mpProbeData;
        return root;
    };
    auto irradiance = bind(mpBlendIrradiance);
    irradiance["Output"] = mpIrradiance;
    irradiance["ProbeVariability"] = mpVariability;
    mpBlendIrradiance->execute(context, uint3(mOptions.counts.x * 8, mOptions.counts.z * 8, mOptions.counts.y));
    auto distance = bind(mpBlendDistance);
    distance["Output"] = mpDistance;
    mpBlendDistance->execute(context, uint3(mOptions.counts.x * 16, mOptions.counts.z * 16, mOptions.counts.y));
    context->uavBarrier(mpIrradiance.get());
    context->uavBarrier(mpDistance.get());
    const uint32_t count = mOptions.counts.x * mOptions.counts.y * mOptions.counts.z;
    if (mOptions.relocation)
    {
        bind(mpRelocate);
        mpRelocate->execute(context, uint3(count, 1, 1));
        context->uavBarrier(mpProbeData.get());
    }
    if (mOptions.classification)
    {
        bind(mpClassify);
        mpClassify->execute(context, uint3(count, 1, 1));
        context->uavBarrier(mpProbeData.get());
    }
    mLastProbeBatchStart = mProbeCursor;
    mLastProbeBatchCount = mProbeBatchCount;
    mProbeUpdatesTotal += mProbeBatchCount;
    mProbeCursor += mProbeBatchCount;
    if (mProbeCursor >= count) { mProbeCursor -= count; ++mProbeSweeps; }
    ++mUpdatedFrames;
}

void RTXGIDDGI::bindCommonScaleDiagnostics(const ShaderVar& root)
{
    auto cb=root.findMember("CommonScaleDiagnosticsCB");
    if(cb.isValid()) cb["gCommonScaleDiagnostics"]=uint32_t(mOptions.commonScaleDiagnostics);
    auto stats=root.findMember("gCommonScaleStats");
    if(stats.isValid()) stats=mpCommonScaleStats;
}
void RTXGIDDGI::execute(RenderContext* context, const RenderData& data)
{
    // Scoped, per-frame protocol. Consumers must have a resource edge from this pass.
    data.getDictionary()[getName() + ".completedColor"] = mOptions.kajiyaRTDGI || mOptions.screenProbeGather || mOptions.lumenScreenProbeGather;
    data.getDictionary()[getName() + ".gatherMethodEpoch"] = mGatherMethodEpoch;
    data.getDictionary()[getName() + ".rtdgiFiltered"] = false;
    data.getDictionary()[getName() + ".internallyFiltered"] = false;
    if (mOptions.gatherRayStats)
    {
        if (!mpGatherRayCounters) mpGatherRayCounters = mpDevice->createStructuredBuffer(4, 10, kTextureFlags);
        context->clearUAV(mpGatherRayCounters->getUAV().get(), uint4(0));
    }
    data.getDictionary()[getName() + ".screenProbeGather"] = mOptions.screenProbeGather && mOptions.enableGI;
    data.getDictionary()[getName() + ".reprojectionGather"] = mOptions.enableGI && !mOptions.kajiyaRTDGI && !mOptions.lumenScreenProbeGather && !restirActive() &&
        (mOptions.screenProbeGather || (mOptions.finalGather && !(mOptions.amdGI12 && mOptions.amdGI12NativeGather)));
    if (!mpCommonScaleStats) mpCommonScaleStats=mpDevice->createStructuredBuffer(4,33,kTextureFlags);
    if (mOptions.commonScaleDiagnostics) context->clearUAV(mpCommonScaleStats->getUAV().get(),uint4(0));
    // Quantized Hammersley(i, 8) in a 2x2 block: all four phases occur twice.
    const uint2 dim = data.getDefaultTextureDims();
    mGatherOffset = mOptions.finalGather && mOptions.halfResolutionGather && mOptions.jitterHalfGather
        ? min(uint2((mFrame & 7u) >> 2u, mFrame & 1u), dim - uint2(1)) : uint2(0);
    data.getDictionary()["RTXGIDDGI.gatherOffset"] = mGatherOffset;
    mHasDirectLighting = data.getTexture("directLighting") != nullptr;
    if (!mpScene || !mSupported)
    {
        for (const auto& output : kOutputs)
            if (auto texture = data.getTexture(output.name)) context->clearTexture(texture.get());
        return;
    }
    if (auto debug = data.getTexture("restirDebug")) context->clearTexture(debug.get());
    if (restirActive())
    {
        uint2 reservoirDim = mOptions.halfResolutionGather ? (dim + uint2(1)) / uint2(2) : dim;
        if (!mpRestirHistory || any(mRestirDim != reservoirDim))
        {
            mRestirDim = reservoirDim;
            const uint32_t count = reservoirDim.x * reservoirDim.y;
            mpRestirInitial = mpDevice->createStructuredBuffer(96, count, kTextureFlags);
            mpRestirTemporal = mpDevice->createStructuredBuffer(96, count, kTextureFlags);
            mpRestirSpatial = mpDevice->createStructuredBuffer(96, count, kTextureFlags);
            mpRestirHistory = mpDevice->createStructuredBuffer(96, count, kTextureFlags);
            mRestirResetPending = true;
        }
        if (mRestirResetPending || mResetPending || mReallocate || mOptionsChanged)
        {
            mRestirHistoryValid = false;
            mRestirResetPending = false;
            ++mRestirResetCount;
        }
        mpRestirInput = mpRestirInitial;
        mpRestirOutput = mpRestirInitial;
    }
    else
    {
        mpRestirInitial = mpRestirTemporal = mpRestirSpatial = mpRestirHistory = nullptr;
        mpRestirInput = mpRestirOutput = nullptr;
        mRestirInitialProgram.vars = mRestirTemporalProgram.vars = mRestirSpatialProgram.vars = mRestirIntegrateProgram.vars = nullptr;
        mRestirHistoryValid = false;

    }
    if (mOptionsChanged || mResetPending || mReallocate)
    {
        auto& dictionary = data.getDictionary();
        dictionary[kRenderPassRefreshFlags] = dictionary.getValue(kRenderPassRefreshFlags, RenderPassRefreshFlags::None) |
                                              RenderPassRefreshFlags::RenderOptionsChanged;
        mOptionsChanged = false;
    }
    if (mpScene->getRenderSettings().useEmissiveLights) mpScene->getLightCollection(context);
    if ((mpScene->useEnvLight() || mpScene->useEnvBackground()) &&
        (!mpEnvMapSampler || mpSamplerSource != mpScene->getEnvMap()))
    {
        mpSamplerSource = mpScene->getEnvMap();
        auto source = mpSamplerSource->getEnvMap();
        auto safeTexture = mpDevice->createTexture2D(source->getWidth(), source->getHeight(), ResourceFormat::RGBA32Float,
            1, 1, nullptr, kTextureFlags);
        auto sanitize = ComputePass::create(mpDevice, "RenderPasses/RTXGIDDGI/SanitizeEnvironment.cs.slang", "main");
        sanitize->getRootVar()["gSource"] = source;
        sanitize->getRootVar()["gDestination"] = safeTexture;
        sanitize->execute(context, source->getWidth(), source->getHeight());
        // Some HDR assets contain Inf/negative pixels. A single Inf can poison
        // every level of an importance hierarchy, even if ray output is guarded.
        mpEnvMapSampler = std::make_unique<EnvMapSampler>(mpDevice, EnvMap::create(mpDevice, safeTexture));
    }
    if (mRebuildPrograms) createPrograms();
    if (sharedPrimaryGather() && mOptions.enableGI) prepareComparisonDirect(context, dim);
    else mComparisonDirectState = {};
    if (mOptions.kajiyaRTDGI) prepareKajiyaRTDGI(context, dim);
    if (mOptions.lumenScreenProbeGather && mOptions.enableGI) prepareLumenScreenProbe(context, dim);
    if (fixedDepthGather())
    {
        if (!mpDiagnostics) mpDiagnostics = mpDevice->createStructuredBuffer(4, 8, kTextureFlags);
        context->clearUAV(mpDiagnostics->getUAV().get(), uint4(0));
        mResetPending = false; mReallocate = false;
    }
    else if (mOptions.amdGI12) prepareAmdGI12(context,data);
    else if (mOptions.kajiya) prepareKajiya(context);
    else if (mOptions.sharc) prepareSharc(context);
    else if (mOptions.worldCache) prepareWorldCache(context);
    else
    {
        if (mReallocate) allocateResources(context);
        if (mResetPending) clearHistory(context);
        const uint32_t total = mOptions.counts.x * mOptions.counts.y * mOptions.counts.z;
        mProbeBatchCount = mOptions.batchProbeUpdates ? std::min(mOptions.probesPerFrame, mOptions.wrapProbeBatches ? total : total - mProbeCursor) : total;
        uploadConstants();
    }
    if (!fixedDepthGather() && mOptions.amdGI12 && mOptions.update) updateAmdGI12(context,data);
    else if (!fixedDepthGather() && mOptions.kajiya && mOptions.update) updateKajiya(context, data);
    else if (!fixedDepthGather() && mOptions.sharc && mOptions.update) updateSharc(context, data);
    else if (!fixedDepthGather() && mOptions.worldCache && !mOptions.sharc && !mOptions.kajiya && !mOptions.amdGI12 && (mOptions.update || mWCNeedsFill)) updateWorldCache(context, data);
    if (!fixedDepthGather() && !mOptions.worldCache && mOptions.update)
    {
        FALCOR_PROFILE(context, "ProbeUpdate");
        if (mOptions.rasterProbeUpdate) rasterizeProbes(context,data);
        else if (wrcActive()) traceWithWrc(context, data);
        else
        {
            FALCOR_PROFILE(context, "OriginalTrace");
            bindRayProgram(mTrace, data);
            mpScene->raytrace(context, mTrace.program.get(), mTrace.vars,
                              uint3(mOptions.rays, mProbeBatchCount, 1));
        }
        context->uavBarrier(mpRayData.get());
        {
            FALCOR_PROFILE(context, "SDKUpdate");
            if (!mOptions.captureOnly) updateProbes(context);
        }
    }
    if (mOptions.showProbes || (mOptions.showWrcCells && wrcActive() && !mOptions.wrcBypassSharing))
    {
        const auto size = data.getDefaultTextureDims();
        if (!mpWrcDebugDepth || mpWrcDebugDepth->getWidth() != size.x || mpWrcDebugDepth->getHeight() != size.y)
            mpWrcDebugDepth = mpDevice->createTexture2D(size.x, size.y, ResourceFormat::R32Float, 1, 1, nullptr, kTextureFlags);
    }
    const uint2 frameDim = data.getDefaultTextureDims();
    if (wrcActive() && mOptions.enableGI)
    {
        if (!mpFgCacheCounters) mpFgCacheCounters = mpDevice->createStructuredBuffer(4, 4, kTextureFlags);
        context->clearUAV(mpFgCacheCounters->getUAV().get(), uint4(0));
    }
    if (screenCacheActive()) prepareScreenCache(frameDim);
    else
    {
        mpScreenCacheColor[0] = mpScreenCacheColor[1] = mpScreenCachePos[0] = mpScreenCachePos[1] = nullptr;
        mScreenCacheValid = false;
    }
    if (mOptions.screenProbeGather && mOptions.enableGI)
    {
        const uint2 probes = (dim + uint2(15)) / uint2(16);
        const uint2 grid8 = (dim + uint2(7)) / uint2(8), grid4 = (dim + uint2(3)) / uint2(4);
        // Exact map sizes matter even when ceil(dim/16) has not changed.
        if (!mpScreenProbeIrradiance || any(mScreenProbeDim != probes) ||
            mpScreenProbeMap8->getElementCount() != grid8.x * grid8.y || mpScreenProbeMap4->getElementCount() != grid4.x * grid4.y)
        {
            mScreenProbeDim = probes;
            const uint32_t uniform = probes.x * probes.y;
            mScreenProbeAdaptiveCapacity = uint32_t(std::ceil(uniform * mOptions.screenProbeAdaptiveAllocationFraction));
            const uint32_t capacity = uniform + mScreenProbeAdaptiveCapacity;
            mpScreenProbeIrradiance = mpDevice->createStructuredBuffer(16, capacity, kTextureFlags);
            mpScreenProbeData = mpDevice->createStructuredBuffer(32, capacity, kTextureFlags);
            mpScreenProbeMap8 = mpDevice->createStructuredBuffer(4, grid8.x * grid8.y, kTextureFlags);
            mpScreenProbeMap4 = mpDevice->createStructuredBuffer(4, grid4.x * grid4.y, kTextureFlags);
            mpScreenProbeCounters = mpDevice->createStructuredBuffer(4, 7, kTextureFlags);
        }
    }
    else
    {
        // ProgramVars also retain bound UAVs. Drop those references while GI is
        // off so the adaptive pool/maps are actually released, not just hidden
        // from accounting. Programs remain cached for the next enable.
        for (auto* program : {&mScreenProbePlace, &mScreenProbeAdaptive8, &mScreenProbeAdaptive4, &mScreenProbeTrace, &mScreenProbeResolve})
            program->vars = nullptr;
        mpScreenProbeIrradiance = mpScreenProbeData = mpScreenProbeMap8 = mpScreenProbeMap4 = mpScreenProbeCounters = nullptr;
        mScreenProbeDim = uint2(0); mScreenProbeAdaptiveCapacity = 0;
    }
    bindRayProgram(mRender, data);
    const bool splitGather = !restirActive() && mOptions.finalGather && mOptions.halfResolutionGather && !mOptions.showWrcCells;
    {
        FALCOR_PROFILE(context, "PrimaryShading");
        mpScene->raytrace(context, mRender.program.get(), mRender.vars, uint3(frameDim, 1));
        if (sharedPrimaryGather() && mOptions.enableGI) executeComparisonDirect(context, data);
    }
    if (splitGather)
    {
        FALCOR_PROFILE(context, "HalfGather");
        // Preserve diagnostic outputs and order the sparse color read-modify-write.
        for (const auto& output : kOutputs)
            if (auto texture = data.getTexture(output.name)) context->uavBarrier(texture.get());
        bindRayProgram(mHalfGather, data);
        mpScene->raytrace(context, mHalfGather.program.get(), mHalfGather.vars, uint3(max(frameDim / uint2(2), uint2(1)), 1));
    }
    if (screenCacheActive())
    {
        // This frame's gather samples become next frame's screen-space cache.
        context->uavBarrier(mpScreenCacheColor[mScreenCacheWrite].get());
        context->uavBarrier(mpScreenCachePos[mScreenCacheWrite].get());
        mScreenCacheWrite ^= 1u;
        mScreenCachePrevViewProj = mpScene->getCamera()->getViewProjMatrix();
        mScreenCachePrevCamera = mpScene->getCamera()->getPosition();
        mScreenCachePrevOffset = mGatherOffset;
        mScreenCacheValid = true;
    }
    if (restirActive())
    {
        const auto dispatch = [&](RayProgram& program, const ref<Buffer>& input, const ref<Buffer>& output, uint2 size)
        {
            mpRestirInput = input; mpRestirOutput = output;
            if (input) context->uavBarrier(input.get());
            bindRayProgram(program, data);
            mpScene->raytrace(context, program.program.get(), program.vars, uint3(size, 1));
            if (output) context->uavBarrier(output.get());
        };
        { FALCOR_PROFILE(context, "ReSTIRInitial");
          dispatch(mRestirInitialProgram, mpRestirInitial, mpRestirInitial, mRestirDim); }
        { FALCOR_PROFILE(context, "ReSTIRTemporal");
          dispatch(mRestirTemporalProgram, mpRestirInitial, mpRestirTemporal, mRestirDim); }
        ref<Buffer> integratedReservoirs = mpRestirTemporal;
        if (mOptions.restirSpatial)
        {
            FALCOR_PROFILE(context, "ReSTIRSpatial");
            for (uint32_t pass = 0; pass < mOptions.restirSpatialPasses; ++pass)
            {
                mRestirSpatialPassIndex = pass;
                // Initial candidates are dead after temporal resampling; reuse
                // their storage as the second spatial ping-pong buffer.
                auto destination = (pass & 1u) ? mpRestirInitial : mpRestirSpatial;
                dispatch(mRestirSpatialProgram, integratedReservoirs, destination, mRestirDim);
                integratedReservoirs = destination;
            }
        }
        { FALCOR_PROFILE(context, "ReSTIRIntegrate");
          for (const auto& output : kOutputs)
              if (auto texture = data.getTexture(output.name)) context->uavBarrier(texture.get());
          dispatch(mRestirIntegrateProgram, integratedReservoirs, nullptr, mOptions.restirFullResolution ? dim : mRestirDim); }
        // NVIDIA's separate temporal+spatial pipeline retains the final spatial
        // result. Keep the temporal-only feedback available for controlled audits.
        // Swap the owning member (not the local alias), preserving four distinct buffers.
        if (mOptions.restirSpatialFeedback && mOptions.restirSpatial)
        {
            if (integratedReservoirs == mpRestirInitial) std::swap(mpRestirInitial, mpRestirHistory);
            else std::swap(mpRestirSpatial, mpRestirHistory);
        }
        else std::swap(mpRestirTemporal, mpRestirHistory);
        mRestirPreviousViewProj = mpScene->getCamera()->getViewProjMatrix();
        mRestirPreviousOffset = mGatherOffset;
        mRestirHistoryValid = true;
    }
    // Screen resolves add diffuse GI to the primary pass's optional reflection.
    if (mOptions.screenProbeGather || mOptions.lumenScreenProbeGather || mOptions.kajiyaRTDGI)
        if (auto indirect = data.getTexture("indirect")) context->uavBarrier(indirect.get());
    if (mOptions.screenProbeGather && mOptions.enableGI)
    {
        context->clearUAV(mpScreenProbeCounters->getUAV().get(), uint4(0));
        context->uavBarrier(mpScreenProbeCounters.get());
        { FALCOR_PROFILE(context, "ScreenProbePlacement");
          bindRayProgram(mScreenProbePlace, data);
          mpScene->raytrace(context, mScreenProbePlace.program.get(), mScreenProbePlace.vars, uint3(mScreenProbeDim, 1)); }
        context->uavBarrier(mpScreenProbeData.get());
        context->uavBarrier(mpScreenProbeCounters.get());
        const auto placeAdaptive = [&](RayProgram& program, uint32_t factor, const ref<Buffer>& map)
        {
            bindRayProgram(program, data);
            mpScene->raytrace(context, program.program.get(), program.vars, uint3((dim + uint2(factor-1)) / uint2(factor), 1));
            context->uavBarrier(mpScreenProbeData.get());
            context->uavBarrier(mpScreenProbeCounters.get());
            context->uavBarrier(map.get());
        };
        { FALCOR_PROFILE(context, "ScreenProbeAdaptivePlacement");
          placeAdaptive(mScreenProbeAdaptive8, 8u, mpScreenProbeMap8);
          placeAdaptive(mScreenProbeAdaptive4, 4u, mpScreenProbeMap4); }
        { FALCOR_PROFILE(context, "ScreenProbeTrace");
          bindRayProgram(mScreenProbeTrace, data);
          const uint32_t capacity = mScreenProbeDim.x * mScreenProbeDim.y + mScreenProbeAdaptiveCapacity;
          mpScene->raytrace(context, mScreenProbeTrace.program.get(), mScreenProbeTrace.vars, uint3(capacity, 1, 1)); }
        context->uavBarrier(mpScreenProbeIrradiance.get());
        context->uavBarrier(data.getTexture("color").get());
        { FALCOR_PROFILE(context, "ScreenProbeResolve");
          bindRayProgram(mScreenProbeResolve, data);
          mpScene->raytrace(context, mScreenProbeResolve.program.get(), mScreenProbeResolve.vars, uint3(dim, 1)); }
    }
    if (mOptions.lumenScreenProbeGather && mOptions.enableGI)
    {
        executeLumenScreenProbe(context, data);
        data.getDictionary()[getName() + ".internallyFiltered"] = true;
        // Legacy graphs use this scoped bypass key. Both mature gathers own temporal filtering.
        data.getDictionary()[getName() + ".rtdgiFiltered"] = true;
    }
    else if (mOptions.lumenScreenProbeGather) { mLumenScreenProbe.valid = false; mLumenScreenProbe.reset = true; mLumenScreenProbe.stageMask = 0; }
    if (mOptions.kajiyaRTDGI && mOptions.enableGI)
    {
        data.getDictionary()[getName() + ".internallyFiltered"] = true;
        executeKajiyaRTDGI(context, data);
        // Internal indirect temporal filtering completed; primary direct is composed afterwards.
        data.getDictionary()[getName() + ".rtdgiFiltered"] = true;
    }
    else mKajiyaRTDGI.stageMask = 0;
    drawWrcCells(context, data.getTexture("color"));
    if (!fixedDepthGather()) drawProbeVisualization(context, data);
    if (!fixedDepthGather()) drawWorldCacheSurface(context, data);
    else if (auto surface = data.getTexture("surfaceCache")) context->clearTexture(surface.get());
    if (mOptions.hashCacheDebugView) updateHashCacheDebug(context, data);
    mStatus = mOptions.update ? (wrcActive() ? "Updating probes via active WRC cells; final gather reads screen/WRC caches." : "Updating probes with original per-ray shading.") :
        "Probe updates frozen; camera and direct light remain live.";
    if (mOptions.rasterProbeUpdate && mOptions.update) mStatus = "Raster cubemap visibility; shared DDGI shading with ray-traced shadows.";
    if (mOptions.worldCache) mStatus = "WorldCache: independent diffuse surface radiance; no DDGI probe updates.";
    if (mOptions.sharc) mStatus = "NVIDIA SHaRC: update, resolve and half/full FG query; no DDGI probes.";
    if (mOptions.kajiya) mStatus = "Kajiya: native clipmap lifecycle, accessibility, validation, recurrent irradiance; common diffuse FG.";
    if (fixedDepthGather()) mStatus = "Hardware triangle RT, shared fixed-depth lighting; external caches inactive.";
    ++mFrame;
}

ref<Buffer> RTXGIDDGI::getGatherDiagnosticBuffer(const std::string& name) const
{
    const auto& l = mLumenScreenProbe;
    if (name == "lspTraces") return l.traces;
    if (name == "lspRayInfo") return l.rayInfo;
    if (name == "lspProbes") return l.probes[l.ping ^ 1u];
    if (name == "lspRadiance") return l.radiance[1];
    FALCOR_THROW("Unknown gather diagnostic buffer '{}'.", name);
}

ref<Texture> RTXGIDDGI::getGatherDiagnosticTexture(const std::string& name) const
{
    const auto& k = mKajiyaRTDGI;
    const auto& l = mLumenScreenProbe;
    if (name == "krtResolved") return k.resolved;
    if (name == "krtTemporalFiltered") return k.filtered;
    if (name == "krtSpatialFiltered") return k.spatialFiltered;
    if (name == "krtCandidateRadiance") return k.candidateRadiance;
    if (name == "krtCandidateHit") return k.candidateHit;
    if (name == "krtHalfNormal") return k.halfNormal;
    if (name == "krtPackedNormal") return k.packedNormal;
    if (name == "krtTemporalReservoir") return k.reservoir[k.ping ^ 1u];
    if (name == "krtSpatialReservoir0") return k.spatialSamples[0];
    if (name == "krtSpatialReservoir1") return k.spatialSamples[1];
    if (name == "krtTemporalRadiance") return k.radiance[k.ping ^ 1u];
    if (name == "krtPackedTemporal") return k.packedTemporal;
    if (name == "krtFullDepth") return k.depth[k.ping ^ 1u];
    if (name == "krtAO") return k.aoFinal;
    if (name == "lspResolved") return l.resolved;
    if (name == "lspTemporalFiltered") return l.lighting[l.ping ^ 1u];
    if (name == "lspAO") return l.aoHistory[l.ping ^ 1u];
    FALCOR_THROW("Unknown gather diagnostic texture '{}'.", name);
}

Properties RTXGIDDGI::getStats() const
{
    Properties stats = getProbeCaptureStats();
    if (mOptions.hashCacheDebugView && mHashDebug.ready)
    {
        const auto& rows = mHashDebug.rows;
        stats["hashDebugPixel"] = mHashDebug.pixel;
        stats["hashDebugValid"] = rows[3].w > 0.f;
        if (rows[3].w > 0.f)
        {
            stats["hashDebugCell"] = rows[0];
            stats["hashDebugNormalLevel"] = rows[1];
            stats["hashDebugMaterialBin"] = rows[2];
            stats["hashDebugPosition"] = float3(rows[3].xyz());
            for (uint32_t i = 0; i < (mOptions.sharc ? 8u : 6u); ++i)
                stats[fmt::format("hashDebugBin{}", i)] = rows[4 + i];
        }
    }
    stats["cacheResourceStats"] = getCacheResourceStats();
    stats["lumenScreenProbeGather"] = mOptions.lumenScreenProbeGather;
    stats["comparisonLighting"] = fixedDepthGather();
    stats["gatherLightingMode"] = std::string(gatherLightingModeName());
    stats["kajiyaRTDGIAO"] = mOptions.kajiyaRTDGIAO;
    stats["kajiyaRTDGIAOMethod"] = std::string(mOptions.kajiyaRTDGILumenAO ? "Lumen" : "Kajiya");
    stats["kajiyaRTDGITemporalPermutations"] = mOptions.kajiyaRTDGITemporalPermutations;
    stats["lumenScreenProbeAO"] = mOptions.lumenScreenProbeAO;
    stats["lumenScreenProbeFrame"] = mLumenScreenProbe.frame;
    stats["lumenScreenProbeScreenHistoryValid"] = mLumenScreenProbe.screenHistoryValid;
    stats["lumenScreenProbeStageMask"] = mLumenScreenProbe.stageMask;
    stats["lumenScreenProbeAllocatedBytes"] = mLumenScreenProbe.allocatedBytes;
    stats["lumenScreenProbeCapacity"] = mLumenScreenProbe.capacity;
    uint32_t lumenCounts[4] = {};
    if (mOptions.lumenScreenProbeGather && mLumenScreenProbe.counters) mLumenScreenProbe.counters->getBlob(lumenCounts, 0, sizeof(lumenCounts));
    stats["lumenScreenProbeAdaptiveCount"] = std::min(lumenCounts[0], mLumenScreenProbe.adaptiveCapacity);
    stats["lumenScreenProbeAdaptiveOverflow"] = lumenCounts[1];
    stats["lumenScreenProbeUnsupportedPixels"] = lumenCounts[2];
    uint32_t rayCounts[10] = {};
    if (mOptions.gatherRayStats && mpGatherRayCounters) mpGatherRayCounters->getBlob(rayCounts, 0, sizeof(rayCounts));
    stats["gatherRayStats"] = mOptions.gatherRayStats;
    stats["gatherCandidateRays"] = rayCounts[0]; stats["gatherValidationRays"] = rayCounts[1];
    stats["gatherShadowRays"] = rayCounts[2]; stats["gatherPrimaryShadowRays"] = rayCounts[3];
    stats["gatherPrimarySpecularRays"] = rayCounts[4];
    stats["gatherHitSpecularRays"] = rayCounts[5];
    stats["gatherOcclusionRays"] = rayCounts[6];
    stats["worldCacheGatherHits"] = rayCounts[7];
    stats["diffuseHitLightingMode"] = std::string(diffuseHitLightingName(diffuseHitLighting(mOptions)));
    stats["worldCacheNearHitCells"] = mOptions.worldCacheNearHitCells;
    stats["worldCacheNearHits"] = rayCounts[8];
    stats["worldCacheGatherMisses"] = rayCounts[9];
    stats["screenProbeGather"] = mOptions.screenProbeGather;
    stats["screenProbeWidth"] = mScreenProbeDim.x;
    stats["screenProbeHeight"] = mScreenProbeDim.y;
    uint64_t screenProbeBytes = 0;
    for (const auto& buffer : {mpScreenProbeIrradiance, mpScreenProbeData, mpScreenProbeMap8, mpScreenProbeMap4, mpScreenProbeCounters})
        if (buffer) screenProbeBytes += buffer->getSize();
    stats["screenProbeAllocatedBytes"] = screenProbeBytes;
    stats["screenProbeAdaptiveCapacity"] = mScreenProbeAdaptiveCapacity;
    // Explicit stats inspection synchronizes; the rendering path never reads back.
    uint32_t screenProbeCounters[6] = {};
    if (mpScreenProbeCounters) mpScreenProbeCounters->getBlob(screenProbeCounters, 0, sizeof(screenProbeCounters));
    stats["screenProbeAdaptiveCount"] = std::min(screenProbeCounters[0], mScreenProbeAdaptiveCapacity);
    stats["screenProbeAdaptiveOverflow"] = screenProbeCounters[1];
    stats["screenProbeUnsupportedPixels"] = screenProbeCounters[2];
    stats["screenProbeUniformValidCount"] = screenProbeCounters[3];
    stats["screenProbeAdaptive8Count"] = screenProbeCounters[4];
    stats["screenProbeAdaptive4Count"] = screenProbeCounters[5];
    stats["gatherMethodEpoch"] = mGatherMethodEpoch;
    stats["kajiyaRTDGI"] = mOptions.kajiyaRTDGI;
    stats["kajiyaRTDGIHistoryValid"] = mKajiyaRTDGI.valid;
    stats["kajiyaRTDGIResetCount"] = mKajiyaRTDGI.resets;
    stats["kajiyaRTDGIStageMask"] = mKajiyaRTDGI.stageMask;
    stats["kajiyaRTDGIFrame"] = mKajiyaRTDGI.frame;
    // Payload capacity only, intentionally separate from native backend cache accounting.
    uint64_t rtdgiPixels = uint64_t(mKajiyaRTDGI.dim.x) * mKajiyaRTDGI.dim.y;
    uint64_t rtdgiHalfPixels = uint64_t((mKajiyaRTDGI.dim.x+1u)/2u) * ((mKajiyaRTDGI.dim.y+1u)/2u);
    stats["kajiyaRTDGIAllocatedBufferBytes"] = 0ull;
    stats["kajiyaRTDGIAllocatedTextureBytes"] = mKajiyaRTDGI.allocatedTextureBytes + mKajiyaRTDGI.lumenAOBytes;
    stats["kajiyaRTDGIHalfWidth"] = (mKajiyaRTDGI.dim.x + 1u) / 2u;
    stats["kajiyaRTDGIHalfHeight"] = (mKajiyaRTDGI.dim.y + 1u) / 2u;
    stats["commonScaleDiagnostics"] = mOptions.commonScaleDiagnostics;
    if (mOptions.commonScaleDiagnostics && mpCommonScaleStats)
    {
        uint32_t histogram[33]={}; mpCommonScaleStats->getBlob(histogram,0,sizeof(histogram));
        for(uint32_t l=0;l<33;++l) stats["commonRequestedLevel"+std::to_string(l)]=histogram[l];
    }
    stats["commonScaleEnabled"] = mOptions.commonScaleEnabled;
    stats["commonMinCell"] = mOptions.commonMinCell;
    stats["commonFirstRadius"] = mOptions.commonFirstRadius;
    stats["sharcUpdateDownsample"] = mOptions.sharcUpdateDownsample;
    stats["kajiyaUpdateStride"] = mOptions.kajiyaUpdateStride;
    stats["kajiyaSamplesPerFrame"] = mOptions.kajiyaSamplesPerFrame;
    stats["kajiyaValidationSamplesPerFrame"] = mOptions.kajiyaValidationSamplesPerFrame;
    stats["amdGI12UpdateStride"] = mOptions.amdGI12UpdateStride;
    stats["worldCache"] = mOptions.worldCache;
    stats["sharc"] = mOptions.sharc;
    stats["sharcCompact"] = mOptions.sharcCompact;
    stats["rasterProbeUpdate"] = mOptions.rasterProbeUpdate;
    stats["probeCubemapSize"] = mOptions.probeCubemapSize;
    if (mOptions.sharc && mpSharcStats)
    {
        uint32_t c[4] = {}; mpSharcStats->getBlob(c,0,sizeof(c));
        stats["sharcQueries"] = c[0]; stats["sharcHits"] = c[1];
        stats["sharcOccupied"] = c[2]; stats["sharcNonFinite"] = c[3];
        stats["sharcEntries"] = 1u << 22;
        stats["sharcDownsample"] = mOptions.sharcUpdateDownsample;
        stats["sharcMaxVertices"] = 8u;
        stats["sharcHistory"] = 20u;
        stats["sharcStaleAge"] = 60u;
        stats["sharcMaterialDemodulation"] = true;
    }
    stats["amdGI12"] = mOptions.amdGI12;
    stats["amdGI12Updates"] = mAmdGI12.frame;
    stats["amdGI12AllocatedBufferBytes"] = mAmdGI12.allocatedBytes;
    stats["amdGI12AllocatedTextureBytes"] = mAmdGI12.allocatedTextureBytes;
    stats["amdGI12AllocatedBytes"] = mAmdGI12.allocatedBytes+mAmdGI12.allocatedTextureBytes; // Resource payload, excludes driver/PrefixSum internal heaps.
    stats["amdGI12DiagnosticsEnabled"] = mOptions.amdGI12 && mOptions.amdGI12Diagnostics;
    if(mOptions.amdGI12 && mOptions.amdGI12Diagnostics && mAmdGI12.frame>0)
    {
        const auto& a=mAmdGI12;
        auto count=[&](uint32_t slot) { uint32_t n=0; a.hashUint[slot]->getBlob(&n,0,4); return n; };
        stats["amdGI12PrimaryVisibility"]=count(7); stats["amdGI12SecondaryVisibility"]=count(8);
        stats["amdGI12ShadowRays"]=count(12); stats["amdGI12ResolveCount"]=count(13); stats["amdGI12UpdateTiles"]=count(4);
        const uint32_t completed=a.ping^1u, live=count(15+completed);
        stats["amdGI12LiveTiles"]=live;
        uint32_t fg[8]={}; a.buffers.at("g_AmdGI12Diagnostics")->getBlob(fg,0,sizeof(fg));
        const char* names[]={"amdGI12QueryEligible","amdGI12EmissionBypass","amdGI12DegenerateSegment","amdGI12FindCellMiss","amdGI12ZeroSampleFallback","amdGI12CacheHits","amdGI12LocalFallback","amdGI12IndirectHits"};
        for(uint32_t i=0;i<8;++i) stats[names[i]]=fg[i];
        uint32_t sampled=std::min(live,16u), directValid=0, indirectValid=0, nonfinite=0;
        float maxDirectSamples=0.f,maxIndirectSamples=0.f;
        std::vector<uint32_t> tiles(sampled);
        if(sampled) a.hashUint[17+completed]->getBlob(tiles.data(),0,sampled*4);
        for(uint32_t tile:tiles)
        {
            FALCOR_CHECK(tile<a.tiles,"AMD GI12 diagnostic live tile out of bounds.");
            uint2 direct[85],indirect[85];
            a.hashUint2[0]->getBlob(direct,uint64_t(tile)*85*8,sizeof(direct));
            a.hashUint2[1]->getBlob(indirect,uint64_t(tile)*85*8,sizeof(indirect));
            for(uint32_t c=0;c<64;++c) // mip0 only, not aggregate mip sample counts
            {
                float4 d= float4(math::f16tof32(direct[c].x),math::f16tof32(direct[c].x>>16),math::f16tof32(direct[c].y),math::f16tof32(direct[c].y>>16));
                float4 in= float4(math::f16tof32(indirect[c].x),math::f16tof32(indirect[c].x>>16),math::f16tof32(indirect[c].y),math::f16tof32(indirect[c].y>>16));
                if(!std::isfinite(d.x)||!std::isfinite(d.y)||!std::isfinite(d.z)||!std::isfinite(d.w)||!std::isfinite(in.x)||!std::isfinite(in.y)||!std::isfinite(in.z)||!std::isfinite(in.w)) ++nonfinite;
                if(d.w>0.f) ++directValid; if(in.w>0.f) ++indirectValid;
                maxDirectSamples=std::max(maxDirectSamples,d.w); maxIndirectSamples=std::max(maxIndirectSamples,in.w);
            }
        }
        stats["amdGI12SampledTiles"]=sampled; stats["amdGI12SampledMip0Cells"]=sampled*64;
        stats["amdGI12SampledDirectValid"]=directValid; stats["amdGI12SampledIndirectValid"]=indirectValid;
        stats["amdGI12SampledNonfinite"]=nonfinite; stats["amdGI12MaxDirectSamples"]=maxDirectSamples; stats["amdGI12MaxIndirectSamples"]=maxIndirectSamples;
    }
    stats["amdGI12BucketBits"] = mOptions.amdGI12BucketBits; stats["amdGI12TilesPerBucketBits"] = mOptions.amdGI12TilesPerBucketBits;
    stats["amdGI12MaxRays"] = mAmdGI12.maxRays; stats["amdGI12Tiles"] = mAmdGI12.tiles; stats["amdGI12Cells"] = mAmdGI12.cells;
    stats["kajiya"] = mOptions.kajiya;
    stats["kajiyaDiagnosticsEnabled"] = mOptions.kajiya && mOptions.kajiyaDiagnostics;
    if (mOptions.kajiya && mpKjMeta)
    {
        uint32_t c[9] = {}, meta[8] = {};
        if (mOptions.kajiyaDiagnostics && mpKjStats && mKjDiagnosticsEnabled) mpKjStats->getBlob(c,0,sizeof(c));
        mpKjMeta->getBlob(meta,0,sizeof(meta));
        stats["kajiyaUpdates"] = mKjFrames; stats["kajiyaAllocated"] = meta[3]; stats["kajiyaTracingActive"] = meta[0];
        stats["kajiyaQueries"] = c[0]; stats["kajiyaHits"] = c[1]; stats["kajiyaAllocationFailures"] = c[2];
        stats["kajiyaNonFinite"] = c[3]; stats["kajiyaReadySummed"] = c[4]; stats["kajiyaAccessibilityRays"] = c[5];
        stats["kajiyaValidationRays"] = c[6]; stats["kajiyaFreshRays"] = c[7];
        stats["kajiyaBoundedMisses"] = c[8];
        stats["kajiyaCapacity"] = 65536u; stats["kajiyaCascades"] = 12u;
    }
    stats["worldCacheUpdates"] = mWorldCacheFrames;
    stats["cacheIndirectOnly"] = mOptions.cacheIndirectOnly;
    stats["worldCacheAdaptiveLOD"] = useAdaptiveLOD(mOptions);
    if (mOptions.worldCache && !mOptions.sharc && !mOptions.kajiya && !mOptions.amdGI12 && mpWCStats)
    {
        uint32_t counters[4] = {};
        mpWCStats->getBlob(counters, 0, sizeof(counters));
        if (useAdaptiveLOD(mOptions))
        {
            stats["adaptiveParents"] = counters[0];
            stats["adaptiveSplit"] = counters[1];
            stats["adaptiveChildren"] = counters[2];
            stats["adaptiveInsertFailures"] = counters[3];
        }
        else if (mOptions.worldCacheSplitView)
        {
            stats["splitFineA"] = counters[0]; stats["splitFineB"] = counters[1];
            stats["splitFineShared"] = counters[2]; stats["splitFineHistory"] = counters[3];
        }
        else
        {
            stats["cacheLookups"] = counters[0]; stats["cacheHits"] = counters[1];
            stats["cacheInsertionFailures"] = counters[2]; stats["cacheOccupied"] = counters[3];
        }
    }
    stats["updatedFrames"] = mUpdatedFrames;
    stats["batchProbeUpdates"] = mOptions.batchProbeUpdates;
    stats["probesPerFrame"] = mOptions.probesPerFrame;
    stats["lastProbeBatchStart"] = mLastProbeBatchStart;
    stats["lastProbeBatchCount"] = mLastProbeBatchCount;
    stats["completedProbeSweeps"] = mProbeSweeps;
    stats["probeUpdatesTotal"] = mProbeUpdatesTotal;
    const bool allocated = mpProbeData && !mReallocate && mpScene && mSupported;
    stats["totalProbes"] = allocated ? mOptions.counts.x * mOptions.counts.y * mOptions.counts.z : 0u;
    stats["status"] = mStatus;
    stats["supported"] = mSupported;
    stats["usingRTXDI"] = mHasDirectLighting && mOptions.useRTXDI && !mOptions.finalGather;
    stats["finalGather"] = mOptions.finalGather;
    stats["restirGather"] = mOptions.restirGather;
    stats["restirHistoryLength"] = mOptions.restirHistoryLength;
    stats["restirMaxAge"] = mOptions.restirMaxAge;
    stats["restirFullResolution"] = mOptions.restirFullResolution;
    stats["restirSpatialPasses"] = mOptions.restirSpatialPasses;
    stats["restirSpatialFeedback"] = mOptions.restirSpatialFeedback;
    stats["restirTemporalCellMapping"] = mOptions.restirTemporalCellMapping;
    stats["restirIntegrateSamples"] = mOptions.restirIntegrateSamples;
    stats["restirAllocatedBytes"] = restirActive() ? uint64_t(mRestirDim.x) * mRestirDim.y * 96u * 4u : 0ull;
    stats["restirResetCount"] = mRestirResetCount;
    stats["gridMin"] = mGridMin;
    stats["gridMax"] = mGridMax;
    stats["wrcEnabled"] = wrcActive();
    stats["wrcDiagnosticCountersValid"] = !mOptions.wrcFastPath;
    stats["fgCacheCountersValid"] = true;
    stats["wrcFastPath"] = mOptions.wrcFastPath;
    stats["wrcScreenCache"] = screenCacheActive();
    stats["wrcPersistentCache"] = mOptions.wrcPersistentCache;
    stats["wrcPersistentMaxAge"] = mOptions.wrcPersistentMaxAge;
    stats["wrcGroupByMaterial"] = mOptions.wrcGroupByMaterial;
    stats["wrcStressMode"] = mOptions.wrcStressMode;
    stats["wrcStressIterations"] = mOptions.wrcStressIterations;
    stats["showWrcCells"] = mOptions.showWrcCells;
    stats["wrcCellsLod"] = mOptions.wrcCellsLod;
    stats["wrcCellSize"] = mOptions.wrcCellSize;
    stats["wrcTableSize"] = mOptions.wrcTableSize;
    stats["wrcLodDistance"] = mOptions.wrcLodDistance;
    // Final-gather cache use in the latest frame (diffuse gather hits only).
    uint32_t fgCounters[4] = {};
    if (wrcActive() && mOptions.enableGI && mpFgCacheCounters) mpFgCacheCounters->getBlob(fgCounters, 0, sizeof(fgCounters));
    stats["fgGatherHits"] = fgCounters[0];
    stats["fgScreenCacheHits"] = fgCounters[1];
    stats["fgWrcHits"] = fgCounters[2];
    stats["fgShadedHits"] = fgCounters[3];
    stats["wrcProbeLimit"] = mOptions.wrcProbeLimit;
    stats["wrcInvalidations"] = mWrcInvalidations;
    stats["wrcAllocatedBytes"] = mWrcAllocatedBytes;
    uint32_t wrcCounters[18] = {};
    uint32_t activeEntries = 0, shaderGroups = 0, scheduledThreads = 0;
    if (wrcActive() && mpWrcCounters && !mWrcReallocate && !mWrcResetPending)
    {
        mpWrcCounters->getBlob(wrcCounters, 0, sizeof(wrcCounters));
        const uint32_t dispatchCount = getWrcDispatchCount();
        std::vector<uint32_t> counts(dispatchCount), args(size_t(dispatchCount) * 3);
        mpWrcActiveCounts->getBlob(counts.data(), 0, counts.size() * sizeof(uint32_t));
        mpWrcDispatchArgs->getBlob(args.data(), 0, args.size() * sizeof(uint32_t));
        for (uint32_t i = 0; i < dispatchCount; ++i)
        {
            activeEntries += counts[i];
            shaderGroups += counts[i] != 0 ? 1u : 0u;
            scheduledThreads += args[size_t(i) * 3] * 64;
        }
    }
    stats["wrcValidRays"] = wrcCounters[0];
    stats["wrcOccupiedEntries"] = wrcCounters[1];
    stats["wrcShadedEntries"] = wrcCounters[2];
    stats["wrcServedRays"] = wrcCounters[3];
    stats["wrcFallbackRays"] = wrcCounters[4];
    stats["wrcTemporalReusedEntries"] = wrcCounters[5];
    stats["wrcNonFiniteResults"] = wrcCounters[6];
    stats["wrcShadeEvaluations"] = uint64_t(wrcCounters[2]) * mOptions.wrcShadeSamples + wrcCounters[4];
    stats["wrcProbeSteps"] = wrcCounters[7];
    stats["wrcProbeLimitFailures"] = wrcCounters[8];
    stats["wrcMaxLod"] = wrcCounters[9];
    stats["wrcLodRays"] = wrcCounters[10];
    stats["wrcCrossPrimitiveServedRays"] = wrcCounters[11];
    stats["wrcWaveTypeSum"] = wrcCounters[12];
    stats["wrcWaveCount"] = wrcCounters[13];
    stats["wrcStressChecksum"] = wrcCounters[14];
    stats["wrcStressEntries"] = wrcCounters[15];
    stats["wrcRetainedEntries"] = wrcCounters[16];
    stats["wrcExpiredEntries"] = wrcCounters[17];
    stats["wrcResidentEntries"] = mOptions.wrcPersistentCache ? wrcCounters[16] + wrcCounters[2] : wrcCounters[1];
    stats["wrcActiveEntries"] = activeEntries;
    stats["wrcShaderGroups"] = shaderGroups;
    stats["wrcMaterialTypes"] = mWrcTypeCount;
    stats["wrcDispatches"] = wrcActive() && mpWrcCounters && !mWrcReallocate && !mWrcResetPending ? getWrcDispatchCount() : 0u;
    stats["wrcScheduledThreads"] = scheduledThreads;
    uint32_t active = 0, relocated = 0, nonFinite = 0;
    float maximum = 0.f;
    // Explicit diagnostic readback only. No GPU/CPU synchronization in normal rendering.
    if (allocated)
    {
        auto context = mpDevice->getRenderContext();
        for (uint32_t layer = 0; layer < mOptions.counts.y; ++layer)
        {
            const auto bytes = context->readTextureSubresource(mpProbeData.get(), layer);
            for (size_t offset = 0; offset + sizeof(float4) <= bytes.size(); offset += sizeof(float4))
            {
                float4 value;
                std::memcpy(&value, bytes.data() + offset, sizeof(value));
                if (!all(isfinite(value))) ++nonFinite;
                if (value.w < 0.5f) ++active;
                if (dot(value.xyz(), value.xyz()) > 1e-12f) ++relocated;
            }
            const auto irradiance = context->readTextureSubresource(mpIrradiance.get(), layer);
            for (size_t offset = 0; offset + sizeof(float4) <= irradiance.size(); offset += sizeof(float4))
            {
                float4 value;
                std::memcpy(&value, irradiance.data() + offset, sizeof(value));
                if (!all(isfinite(value))) ++nonFinite;
                maximum = std::max(maximum, std::max(value.x, std::max(value.y, value.z)));
            }
            for (auto texture : {mpRayData, mpDistance})
            {
                const auto values = context->readTextureSubresource(texture.get(), layer);
                for (size_t offset = 0; offset + sizeof(float4) <= values.size(); offset += sizeof(float4))
                {
                    float4 value;
                    std::memcpy(&value, values.data() + offset, sizeof(value));
                    if (!all(isfinite(value))) ++nonFinite;
                }
            }
        }
    }
    if (mOptions.worldCache && !mOptions.sharc && !mOptions.kajiya && !mOptions.amdGI12 && mpWCLighting && !mWorldCacheReset)
    {
        std::vector<uint32_t> lighting(1u << 20);
        mpWCLighting->getBlob(lighting.data(), 0, lighting.size() * sizeof(uint32_t));
        // R11G11B10 has unsigned 5-bit exponents in each channel.
        for (uint32_t value : lighting)
            if (((value >> 6u) & 31u) == 31u || ((value >> 17u) & 31u) == 31u || ((value >> 27u) & 31u) == 31u) ++nonFinite;
    }
    if (mpDiagnostics)
    {
        uint32_t diagnostics[4] = {};
        mpDiagnostics->getBlob(diagnostics, 0, sizeof(diagnostics));
        stats["rejectedMaterialSamples"] = diagnostics[0];
        stats["rejectedDirectSamples"] = diagnostics[1];
        stats["rejectedHistorySamples"] = diagnostics[2];
        stats["rejectedRaySamples"] = diagnostics[3];
    }
    stats["activeProbes"] = active;
    stats["relocatedProbes"] = relocated;
    if (mOptions.sharc && mpSharcStats)
    {
        uint32_t counters[4] = {};
        mpSharcStats->getBlob(counters, 0, sizeof(counters));
        nonFinite += counters[3];
    }
    stats["finite"] = nonFinite == 0;
    stats["nonFiniteTexels"] = nonFinite;
    stats["irradianceMax"] = maximum;
    return stats;
}

bool RTXGIDDGI::renderFinalGatherModeUI(Gui::Widgets& gather, Properties& properties)
{
    uint32_t mode = uint32_t(mOptions.lumenScreenProbeGather ? FinalGatherMode::LumenScreenProbeGather : mOptions.screenProbeGather ? FinalGatherMode::ScreenProbeGather : mOptions.kajiyaRTDGI ? FinalGatherMode::KajiyaRTDGI : FinalGatherMode::Traditional);
    const Gui::DropdownList modes = {{0, "Traditional FG + Accumulation"}, {1, "Kajiya RTDGI"}, {2, "Screen Probe Gather + Accumulation"}, {3, "Lumen Screen Probe Gather"}};
    const bool raster = properties.has("rasterProbeUpdate") ? bool(properties["rasterProbeUpdate"]) : mOptions.rasterProbeUpdate;
    if (mOptions.amdGI12 || mOptions.rasterProbeUpdate || raster)
        gather.text("Dedicated screen gathers are not supported by AMD GI12 or raster probe capture.");
    else if (gather.dropdown("Mode", modes, mode))
        properties["finalGatherMode"] = mode == 3 ? "LumenScreenProbeGather" : mode == 2 ? "ScreenProbeGather" : mode == 1 ? "KajiyaRTDGI" : "Traditional";
    uint32_t lighting = uint32_t(mOptions.gatherLightingMode);
    Gui::DropdownList lightingModes = {{0, "Shared cache lighting"}, {1, "Fixed-depth direct lighting"}};
    if (mode == uint32_t(FinalGatherMode::KajiyaRTDGI)) lightingModes.push_back({2, "Kajiya original screen feedback"});
    else if (lighting == 2u) lighting = 0u;
    if (gather.dropdown("Hit source", lightingModes, lighting))
        properties["gatherLightingMode"] = lighting == 1u ? "FixedDepth" : lighting == 2u ? "KajiyaNative" : "CommonCache";
    gather.tooltip("Shared cache lighting uses the selected backend at ray hits. Fixed-depth omits cached indirect light. Kajiya original feedback also reuses visible screen GI.");
    if (mOptions.worldCache && !mOptions.sharc && !mOptions.kajiya && !mOptions.amdGI12 && !restirActive() &&
        lighting == uint32_t(GatherLightingMode::CommonCache))
    {
        uint32_t diffuse = uint32_t(diffuseHitLighting(mOptions));
        gather.text("Diffuse hit lighting");
        if (useMixedHitCorrection(mOptions))
            gather.text("Adaptive mixed-hit correction on");
        const Gui::DropdownList hitModes = {{0, "Cache Only"}, {1, "Near Hit Lighting"}, {2, "Always Hit Lighting"}};
        if (gather.dropdown("##DiffuseHitLighting", hitModes, diffuse))
            properties["diffuseHitLightingMode"] = diffuseHitLightingName(DiffuseHitLightingMode(diffuse));
        gather.tooltip("Choose where diffuse rays evaluate direct light and emission at the hit. Indirect light always comes from World Cache.");
        if (diffuse == uint32_t(DiffuseHitLightingMode::NearHitLighting))
        {
            float cells = mOptions.worldCacheNearHitCells;
            const float cell = mOptions.commonScaleEnabled ? mOptions.commonMinCell :
                2.f * mOptions.worldCacheFirstRadius / float(mOptions.worldCacheResolution);
            gather.text(fmt::format("Near hit distance ({:.3f} m)", cells * cell));
            if (gather.var("Cells", cells, 0.f, 256.f, .25f)) properties["worldCacheNearHitCells"] = cells;
            gather.tooltip("Maximum ray distance from the visible surface to the hit, in finest cell widths.");
        }
    }
    const auto view = activeWorldCacheView(mOptions);
    if (view != WorldCacheView::Default)
    {
        bool specular = view == WorldCacheView::Reflections;
        if (gather.checkbox("Specular highlights and rough response", specular))
        {
            properties["worldCacheView"] = specular ? "Reflections" : "DiffuseOnly";
            properties["traditionalReflections"] = mOptions.traditionalReflections;
        }
        gather.tooltip("UE direct highlights and rough specular from diffuse GI. Turn both specular controls off for diffuse only.");
    }
    if (mOptions.finalGather && !restirActive())
    {
        bool reflections = mOptions.traditionalReflections;
        if (gather.checkbox("Ray-traced reflections", reflections)) properties["traditionalReflections"] = reflections;
        gather.tooltip("One full-resolution reflection ray on smooth surfaces, independent of diffuse resolution. Replaces legacy specular gathering.");
        if (reflections)
        {
            if (hasWorldCacheReflections(mOptions))
            {
                bool hitLighting = reflectionHitLighting(mOptions);
                if (gather.checkbox("Hit lighting for reflections", hitLighting)) properties["reflectionHitLighting"] = hitLighting;
                gather.tooltip("On: evaluate direct light and emission at the reflection hit and reuse cached indirect light. Off: read complete cached lighting. Cache misses return black when off.");
            }
            float roughness = mOptions.reflectionMaxRoughness;
            if (gather.var("Max reflection roughness", roughness, 0.f, 1.f, .01f)) properties["reflectionMaxRoughness"] = roughness;
            gather.tooltip("Fade the dedicated ray over the last 0.1 of roughness.");
        }
    }
    if (mode == uint32_t(FinalGatherMode::LumenScreenProbeGather))
    {
        bool ao = mOptions.lumenScreenProbeAO;
        if (gather.checkbox("Ambient occlusion (screen space)", ao)) properties["lumenScreenProbeAO"] = ao;
        bool fourProbes = !mOptions.lumenScreenProbeStochasticInterpolation;
        if (gather.checkbox("Four-probe interpolation", fourProbes)) properties["lumenScreenProbeStochasticInterpolation"] = !fourProbes;
        gather.tooltip("Blend four neighboring probes instead of randomly choosing one. Adds texture reads, no extra rays.");
        bool jitter = mOptions.lumenScreenProbeReconstructionJitter;
        if (gather.checkbox("Reconstruction jitter", jitter)) properties["lumenScreenProbeReconstructionJitter"] = jitter;
        gather.tooltip("Jitter the full-resolution reconstruction position. Disable to compare temporal stability and spatial artifacts.");
        uint32_t frames = mOptions.lumenScreenProbeTemporalMaxFrames;
        if (gather.var("Temporal history frames", frames, 1u, 64u)) properties["lumenScreenProbeTemporalMaxFrames"] = frames;
        gather.tooltip("Default 32. Larger values reduce fluctuations but can slow lighting response and increase trails.");
        gather.text("Lumen directional probes: hardware RT, selected hit lighting, internal temporal filter.");
    }
    if (mode == uint32_t(FinalGatherMode::KajiyaRTDGI))
    {
        bool ao = mOptions.kajiyaRTDGIAO;
        if (gather.checkbox("Ambient occlusion (screen space)", ao)) properties["kajiyaRTDGIAO"] = ao;
        if (ao)
        {
            uint32_t method = mOptions.kajiyaRTDGILumenAO ? 1u : 0u;
            const Gui::DropdownList methods = {{0, "Kajiya (reconstruction)"}, {1, "Lumen (short-range)"}};
            if (gather.dropdown("AO method", methods, method)) properties["kajiyaRTDGIAOMethod"] = method ? "Lumen" : "Kajiya";
            gather.tooltip("Kajiya guides reuse and filtering. Lumen applies short-range visibility to filtered diffuse GI only.");
        }
        bool permutations = mOptions.kajiyaRTDGITemporalPermutations;
        if (gather.checkbox("Temporal neighbor reuse", permutations)) properties["kajiyaRTDGITemporalPermutations"] = permutations;
        gather.tooltip("Kajiya's original permutation reuse. Disable to use only reprojected center history: can reduce darkening, but may increase noise.");
    }
    if (mode == uint32_t(FinalGatherMode::KajiyaRTDGI))
        gather.text("RTDGI resolves and accumulates internally. Traditional preferences are retained.");
    if (mOptions.screenProbeGather)
    {
        float fraction = mOptions.screenProbeAdaptiveAllocationFraction;
        if (gather.var("Adaptive probe allocation fraction", fraction, 0.f, 8.f, .25f))
            properties["screenProbeAdaptiveAllocationFraction"] = fraction;
        gather.text("16 / 8 / 4 pixel placement. Budget is extra probes per uniform probe.");
    }
    // Hide traditional-only controls immediately when selecting RTDGI.
    return mode == uint32_t(FinalGatherMode::Traditional);
}

void RTXGIDDGI::renderUI(Gui::Widgets& widgets)
{
    if (mOptions.kajiya)
    {
        widgets.text("Kajiya irradiance cache / diffuse common FG");
        bool linearSH = mOptions.kajiyaLinearSH;
        if (widgets.checkbox("Linear SH (Messiah)", linearSH))
        {
            Properties p; p["kajiyaLinearSH"] = linearSH; setProperties(p);
        }
        widgets.tooltip("On: linear cosine-convolved SH. Off: native Geomerics nonlinear reconstruction. Clear screen accumulation after switching.");
        Properties p;
        const Gui::DropdownList samples = {{1, "1"}, {2, "2"}, {4, "4"}};
        uint32_t fresh = mOptions.kajiyaSamplesPerFrame, validation = mOptions.kajiyaValidationSamplesPerFrame;
        if (widgets.dropdown("New samples per entry", samples, fresh)) p["kajiyaSamplesPerFrame"] = fresh;
        if (widgets.dropdown("Validation samples per entry", samples, validation)) p["kajiyaValidationSamplesPerFrame"] = validation;
        if (auto gather = widgets.group("Final gather", true))
        {
            if (renderFinalGatherModeUI(gather, p))
            {
                uint32_t resolution = mOptions.halfResolutionGather ? 0u : 1u;
                if (gather.dropdown("Resolution", {{0, "Half"}, {1, "Full"}}, resolution)) p["halfResolutionGather"] = resolution == 0;
                bool jitter = mOptions.jitterHalfGather;
                if (gather.checkbox("Jitter sample position", jitter)) p["jitterHalfGather"] = jitter;
            }
        }
        if (!p.empty()) setProperties(p);
        return;
    }
    if (mOptions.worldCache) { renderWorldCacheUI(widgets); return; }
    widgets.text("NVIDIA RTXGI-DDGI 1.3.7 | dynamic diffuse GI");
    widgets.text(mStatus);
    widgets.text("Probe updates: " + std::to_string(mUpdatedFrames));
    Properties p;
    auto options = mOptions;
    if (!options.kajiyaRTDGI && !options.screenProbeGather && !options.lumenScreenProbeGather && widgets.checkbox("Raster cubemap probe capture", options.rasterProbeUpdate)) p["rasterProbeUpdate"] = options.rasterProbeUpdate;
    if (options.rasterProbeUpdate && widgets.checkbox("Cull objects per probe face", options.optimizedProbeCapture)) p["optimizedProbeCapture"] = options.optimizedProbeCapture;
    if (options.rasterProbeUpdate && options.optimizedProbeCapture)
    {
        if (widgets.checkbox("Precompute probe world positions", options.precomputeProbePositions))
            p["precomputeProbePositions"] = options.precomputeProbePositions;
        if (getProbeViewInstancingTier() >= 2)
        {
            if (widgets.checkbox("Hardware multiview (3 views)", options.multiviewProbeCapture)) p["multiviewProbeCapture"] = options.multiviewProbeCapture;
            if (options.multiviewProbeCapture)
            {
                uint32_t grouping = options.multiviewAcrossProbes ? 1u : 0u;
                const Gui::DropdownList modes = {{0, "Faces of one probe"}, {1, "Same face across probes"}};
                if (widgets.dropdown("View grouping", modes, grouping)) p["multiviewAcrossProbes"] = grouping == 1;
            }
        }
        else widgets.text("Hardware multiview unavailable; using per-face capture.");
    }
    if (options.rasterProbeUpdate && widgets.var("Cubemap face resolution", options.probeCubemapSize,8u,128u,8u)) p["probeCubemapSize"] = options.probeCubemapSize;
    widgets.tooltip("Raster primary visibility; shared DDGI lighting still uses ray-traced shadows. Expensive for many probes; use update batching.");
    if (widgets.checkbox("Update probes", options.update)) p["updateEnabled"] = options.update;
    if (!options.worldCache)
    {
        if (widgets.checkbox("Batch probe updates", options.batchProbeUpdates)) p["batchProbeUpdates"] = options.batchProbeUpdates;
        if (options.batchProbeUpdates && widgets.var("Probes per frame", options.probesPerFrame, 1u, 32768u)) p["probesPerFrame"] = options.probesPerFrame;
        widgets.tooltip("Round-robin probe budget. The last batch of a sweep may be smaller. Changing the budget resets probe history. Off updates all probes.");
    }
    if (widgets.button("Reset history")) reset();
    if (widgets.checkbox("Enable DDGI", options.enableGI)) p["enableGI"] = options.enableGI;
    if (widgets.checkbox("4-probe tetrahedral interpolation", options.tetrahedralInterpolation)) p["tetrahedralInterpolation"] = options.tetrahedralInterpolation;
    widgets.tooltip("Off: original 8-probe interpolation. On: 4 corners of the containing grid tetrahedron. Changing clears probe and image history.");
    if (auto gather = widgets.group("Final gather", true))
    {
        if (renderFinalGatherModeUI(gather, p))
        {
        if (gather.checkbox("Enabled", options.finalGather)) p["finalGather"] = options.finalGather;
        gather.tooltip("Trace diffuse and specular reflection from primary visibility. Uses internal direct lighting to avoid double-counting environment/emissive hits. No recursive specular or transmission.");
        uint32_t gatherResolution = options.halfResolutionGather ? 0u : 1u;
        const Gui::DropdownList gatherResolutions = {{0, "Half"}, {1, "Full"}};
        if (gather.dropdown("Resolution", gatherResolutions, gatherResolution))
            p["halfResolutionGather"] = gatherResolution == 0u;
        gather.tooltip("Half traces one pixel per 2x2 block and reconstructs full-resolution lighting. Applies when final gather is enabled.");
        if (options.halfResolutionGather)
        {
            if (gather.checkbox("Jitter sample position", options.jitterHalfGather)) p["jitterHalfGather"] = options.jitterHalfGather;
            gather.tooltip("Cycle the sampled pixel within each 2x2 block over eight frames. Reconstruction follows the actual sample position. Experimental Accumulate path; leave off for NRD.");
        }
        if (options.finalGather)
        {
            if (gather.checkbox("ReSTIR gather (experimental)", options.restirGather)) p["restirGather"] = options.restirGather;
            gather.tooltip("Uniform hemisphere candidates, reprojected temporal reservoirs and spatial resampling. Full-resolution integration and Accumulate are independent options.");
            if (options.restirGather)
            {
                if (gather.checkbox("Full-resolution integration", options.restirFullResolution)) p["restirFullResolution"] = options.restirFullResolution;
                gather.tooltip("Off: shade each reservoir at gather resolution, then use the original guided upsampler. On: evaluate multiple reservoir samples at every full-resolution pixel. Independent of temporal/spatial reuse.");
                if (gather.checkbox("Temporal reuse", options.restirTemporal)) p["restirTemporal"] = options.restirTemporal;
                if (gather.checkbox("Source visibility correction", options.restirBiasCorrection)) p["restirBiasCorrection"] = options.restirBiasCorrection;
                if (gather.checkbox("Spatial reuse", options.restirSpatial)) p["restirSpatial"] = options.restirSpatial;
                if (gather.checkbox("Spatial reservoir feedback", options.restirSpatialFeedback)) p["restirSpatialFeedback"] = options.restirSpatialFeedback;
                if (gather.var("Spatial passes", options.restirSpatialPasses, 1u, 4u)) p["restirSpatialPasses"] = options.restirSpatialPasses;
                if (gather.var("Integration radius", options.restirIntegrateRadius, 0.f, 8.f)) p["restirIntegrateRadius"] = options.restirIntegrateRadius;
                if (gather.var("Spatial samples", options.restirSpatialSamples, 0u, 16u)) p["restirSpatialSamples"] = options.restirSpatialSamples;
                if (gather.var("Integration samples", options.restirIntegrateSamples, 1u, 16u)) p["restirIntegrateSamples"] = options.restirIntegrateSamples;
                if (gather.var("Spatial radius", options.restirSpatialRadius, 1.f, 64.f)) p["restirSpatialRadius"] = options.restirSpatialRadius;
                if (gather.var("Maximum sample age (0 disables)", options.restirMaxAge, 0u, 1024u)) p["restirMaxAge"] = options.restirMaxAge;
                if (gather.var("Reservoir candidates", options.restirHistoryLength, 1u, 32u)) p["restirHistoryLength"] = options.restirHistoryLength;
                gather.tooltip("Maximum temporal candidate count. Visibility rays and full-resolution integration add cost; this is not the rays-per-pixel setting.");
            }
            if (gather.checkbox("Gather diffuse", options.gatherDiffuse)) p["gatherDiffuse"] = options.gatherDiffuse;
            if (activeWorldCacheView(options) == WorldCacheView::Default && (options.restirGather || !options.traditionalReflections) && gather.checkbox("Gather specular (legacy)", options.gatherSpecular))
                p["gatherSpecular"] = options.gatherSpecular;
            gather.text("RTXDI input bypassed. Toggle temporal accumulation in Accumulate > Enabled.");
            if (!options.restirGather)
            {
                if (gather.checkbox("World radiance cache (idTech 8)", options.useWRC)) p["useWRC"] = options.useWRC;
                gather.tooltip("Probe rays shade one representative per 25 cm cell; diffuse gather hits read the screen-space cache, then the WRC, and shade only on a miss. Switching resets probe history.");
            }
        }
    }
        }
    if (widgets.checkbox("Indirect only", options.indirectOnly)) p["indirectOnly"] = options.indirectOnly;
    if (wrcActive())
    {
        if (widgets.checkbox("WRC screen-space cache", options.wrcScreenCache)) p["wrcScreenCache"] = options.wrcScreenCache;
        widgets.tooltip("Gather hits visible to the previous camera reuse that frame's lit pixel before trying the WRC.");
        if (widgets.var("Cell size", options.wrcCellSize, 0.01f, 10.f, 0.01f)) p["wrcCellSize"] = options.wrcCellSize;
        widgets.tooltip("Base cell width in world units (idTech 8 uses 0.25). Distance LOD doubles it per level.");
        if (widgets.var("LOD dist", options.wrcLodDistance, 0.01f, 64.f * options.wrcCellSize - 0.01f, 0.1f)) p["wrcLodDistance"] = options.wrcLodDistance;
        widgets.tooltip("World units. Cell width doubles at 1x, 3x, 7x ... this distance. Must stay below 64 cell sizes (8-bit wrapped keys).");
        const Gui::DropdownList lodScales = {{1, "1x"}, {2, "2x"}, {4, "4x"}, {8, "8x"}, {16, "16x"}, {32, "32x"}, {64, "64x"}};
        if (widgets.dropdown("Max LOD", lodScales, options.wrcMaxLod)) p["wrcMaxLod"] = options.wrcMaxLod;
        widgets.tooltip("Maximum cell-width multiplier. 1x disables distance LOD while keeping the active-list cache.");
        if (widgets.var("Hash steps", options.wrcProbeLimit, 1u, 64u)) p["wrcProbeLimit"] = options.wrcProbeLimit;
        widgets.tooltip("Maximum slots examined on a hash collision. Exhausted searches shade that ray directly.");
        if (widgets.checkbox("Persistent WRC (A/B)", options.wrcPersistentCache)) p["wrcPersistentCache"] = options.wrcPersistentCache;
        widgets.tooltip("Stable cross-update entries with key-staggered expiration. Cell overlay shows newly scheduled entries in this mode.");
        if (widgets.var("Persistent lifetime range", options.wrcPersistentMaxAge, 1u, 255u)) p["wrcPersistentMaxAge"] = options.wrcPersistentMaxAge;
        if (widgets.var("Legacy max age", options.wrcMaxAge, 0u, 8u)) p["wrcMaxAge"] = options.wrcMaxAge;
        widgets.tooltip("0 refreshes active cells every probe update. Higher values reuse radiance across updates, with slower lighting feedback. Disabled during the first 32 updates.");
        if (widgets.var("Samples", options.wrcShadeSamples, 1u, 8u)) p["wrcShadeSamples"] = options.wrcShadeSamples;
        widgets.text("Cache setting changes reset probe history.");
        if (widgets.checkbox("Fast WRC scheduling (A/B)", options.wrcFastPath)) p["wrcFastPath"] = options.wrcFastPath;
        widgets.tooltip("Dispatch only the current probe batch and omit per-ray diagnostic atomics. Diagnostic WRC ray counters are unavailable in this mode; shading and ray budgets are unchanged.");
        if (widgets.checkbox("Group shading by material", options.wrcGroupByMaterial)) p["wrcGroupByMaterial"] = options.wrcGroupByMaterial;
        widgets.tooltip("On: one compute dispatch per material type. Off: shade all active WRC cells in one mixed dispatch. Preserves probe history; rebuilds WRC lists on the next update.");
        Gui::DropdownList stressModes = {{0, "Off"}, {1, "Common loop"}, {2, "Per-type loops"}};
        if (widgets.dropdown("Synthetic shading load", stressModes, options.wrcStressMode)) p["wrcStressMode"] = options.wrcStressMode;
        if (options.wrcStressMode)
        {
            if (widgets.var("Stress iterations", options.wrcStressIterations, 0u, 10000u)) p["wrcStressIterations"] = options.wrcStressIterations;
            widgets.tooltip("Benchmark-only integer work next to material setup. Writes a checksum to unused WRC alpha; does not change lighting.");
        }
        if (widgets.checkbox("Show WRC cells", options.showWrcCells)) p["showWrcCells"] = options.showWrcCells;
        if (options.showWrcCells)
        {
            if (widgets.checkbox("Cell X-ray", options.wrcCellsXRay)) p["wrcCellsXRay"] = options.wrcCellsXRay;
            const Gui::DropdownList filters = {{0, "All"}, {1, "1x"}, {2, "2x"}, {4, "4x"},
                {8, "8x"}, {16, "16x"}, {32, "32x"}, {64, "64x"}};
            if (widgets.dropdown("Cell LOD", filters, options.wrcCellsLod)) p["wrcCellsLod"] = options.wrcCellsLod;
            if (widgets.var("Cell opacity", options.wrcCellsOpacity, 0.f, 1.f, 0.05f)) p["wrcCellsOpacity"] = options.wrcCellsOpacity;
            const float width = options.wrcCellSize;
            widgets.text("Base cell width: " + std::to_string(width) + " world units");
            if (options.wrcCellsLod) widgets.text("Selected width: " + std::to_string(width * options.wrcCellsLod));
            widgets.text("LOD: 1x cyan, 2x green, 4x yellow, 8x orange");
            widgets.text("16x pink, 32x purple, 64x blue");
            widgets.text("Occupied cells from the last probe update. Overlay affects display only.");
            if (options.wrcBypassSharing) widgets.text("Bypass creates no occupied WRC cells.");
        }
    }
    if (mHasDirectLighting)
    {
        if (widgets.checkbox("Use RTXDI direct light", options.useRTXDI)) p["useRTXDI"] = options.useRTXDI;
        widgets.tooltip("Use ReSTIR DI for camera-visible lighting. Disable to compare the original one-sample lighting; probe history is preserved.");
    }
    if (widgets.checkbox("Show probes", options.showProbes)) p["showProbes"] = options.showProbes;
    if (widgets.checkbox("Probe relocation", options.relocation)) p["enableRelocation"] = options.relocation;
    if (widgets.checkbox("Probe classification", options.classification)) p["enableClassification"] = options.classification;
    if (widgets.var("Grid counts", options.counts, 2u, 32u)) p["gridCounts"] = options.counts;
    if (widgets.var("Rays per probe", options.rays, 64u, 512u)) p["raysPerProbe"] = options.rays;
    if (widgets.var("History weight", options.hysteresis, 0.f, 0.999f, 0.005f)) p["hysteresis"] = options.hysteresis;
    if (widgets.var("Normal bias", options.normalBias, 0.f, 1.f, 0.005f)) p["normalBias"] = options.normalBias;
    if (widgets.var("View bias", options.viewBias, 0.f, 1.f, 0.005f)) p["viewBias"] = options.viewBias;
    if (widgets.var("Relocation min distance", options.minFrontfaceDistance, 0.f, 1.f, 0.005f))
        p["minFrontfaceDistance"] = options.minFrontfaceDistance;
    widgets.tooltip("Normal bias, view bias and relocation minimum distance are fractions of the smallest probe spacing.");
    if (widgets.var("GI intensity", options.intensity, 0.f, 10.f, 0.05f)) p["intensity"] = options.intensity;
    if (widgets.checkbox("Fit bounds to scene", options.autoBounds)) p["autoBounds"] = options.autoBounds;
    widgets.tooltip("Enclose the scene bounds with 5% padding on each side, keeping surfaces out of the volume's exterior fade.");
    if (!options.autoBounds)
    {
        bool changed = widgets.var("Grid min", options.gridMin, -1e6f, 1e6f, 0.1f);
        changed |= widgets.var("Grid max", options.gridMax, -1e6f, 1e6f, 0.1f);
        if (changed && all(options.gridMax > options.gridMin))
        {
            p["gridMin"] = options.gridMin;
            p["gridMax"] = options.gridMax;
        }
        else if (changed) widgets.text("Grid max must exceed grid min.");
    }
    if (!p.empty()) setProperties(p);
}

Properties RTXGIDDGI::getProbeCaptureStats() const
{
    Properties stats;
    stats["optimizedProbeCapture"] = mProbeCaptureOptimized;
    stats["precomputeProbePositions"] = mProbeCapturePrecomputed;
    stats["multiviewProbeCapture"] = mProbeCaptureMultiview;
    stats["multiviewAcrossProbes"] = mProbeCaptureMultiview && mProbeCaptureAcrossProbes;
    stats["viewInstancingTier"] = getProbeViewInstancingTier();
    if (mpProbeDrawCounts && mProbeCaptureOptimized)
    {
        uint32_t counts[14] = {};
        mpProbeDrawCounts->getBlob(counts, 0, sizeof(counts));
        uint32_t visible = 0;
        for (uint32_t i = 0; i < (mProbeCaptureMultiview ? 14u : 2u); ++i) visible += counts[i];
        stats["visibleMeshViews"] = visible;
        stats["candidateMeshViews"] = mpScene->getGeometryInstanceCount() * (mProbeCaptureMultiview ? (mProbeCaptureAcrossProbes ? ((std::min(32u, mProbeBatchCount) + 2) / 3) * 6 : std::min(32u, mProbeBatchCount) * 2) : std::min(32u, mProbeBatchCount) * 6);
        stats["hardwareViewMaskBuckets"] = mProbeCaptureMultiview ? 7u : 1u;
    }
    if (mpProbeCaptureDifference && mOptions.validateCapture)
    {
        uint32_t counts[8] = {};
        mpProbeCaptureDifference->getBlob(counts, 0, sizeof(counts));
        stats["referencePixels"] = counts[0];
        stats["missingCapturePixels"] = counts[1];
        stats["extraCapturePixels"] = counts[2];
        stats["capturePositionMismatch"] = counts[3];
        float error;
        std::memcpy(&error, counts + 4, sizeof(error));
        stats["captureMaxPositionError"] = error;
        stats["captureNonFinite"] = counts[5];
        stats["captureMaterialMismatch"] = counts[6];
        stats["captureSameTrianglePositionMismatch"] = counts[7];
    }
    return stats;
}
