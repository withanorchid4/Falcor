#pragma once
#include "Falcor.h"
#include "RenderGraph/RenderPass.h"
#include "Utils/Sampling/SampleGenerator.h"
#include "Core/Pass/ComputePass.h"
#include "Core/Pass/RasterPass.h"
#include "Rendering/Lights/EnvMapSampler.h"
#include <random>
#include <map>
#include <optional>
#include "Utils/Algorithm/PrefixSum.h"

using namespace Falcor;

/** Dynamic diffuse GI using the original RTXGI-DDGI 1.3.7 SDK shaders.
 * Falcor owns resources and dispatches; no static SH cache is used.
 */
struct ProbeCapturePipelineDiagnostics;

class RTXGIDDGI : public RenderPass
{
public:
    FALCOR_PLUGIN_CLASS(RTXGIDDGI, "RTXGIDDGI", "Dynamic diffuse probe GI (NVIDIA RTXGI-DDGI 1.3.7).");
    static ref<RTXGIDDGI> create(ref<Device> device, const Properties& properties)
    {
        return make_ref<RTXGIDDGI>(device, properties);
    }
    RTXGIDDGI(ref<Device> device, const Properties& properties);
    Properties getProperties() const override;
    void setProperties(const Properties& properties) override;
    RenderPassReflection reflect(const CompileData& data) override;
    void execute(RenderContext* context, const RenderData& data) override;
    void renderUI(Gui::Widgets& widgets) override;
    void renderOverlayUI(RenderContext* context) override;
    bool onMouseEvent(const MouseEvent& event) override;
    void setScene(RenderContext* context, const ref<Scene>& scene) override;
    void onSceneUpdates(RenderContext* context, IScene::UpdateFlags flags) override;
    void reset() { mResetPending = true; mWorldCacheReset = true; mKjReset = true; mKajiyaRTDGI.reset = true; mLumenScreenProbe.reset = true; mComparisonDirectState.reset = true; }
    uint32_t getUpdatedFrames() const { return mUpdatedFrames; }
    const std::string& getStatus() const { return mStatus; }
    Properties getStats() const;
    ref<Texture> getGatherDiagnosticTexture(const std::string& name) const;
    ref<Buffer> getGatherDiagnosticBuffer(const std::string& name) const;
    // Unique selected-backend Buffer/Texture payload capacity; no GPU readback.
    Properties getCacheResourceStats() const;
    ref<Texture> evaluateWorldCache(uint32_t samples = 64, uint32_t width = 320, uint32_t height = 180, uint32_t sequence = 0, const std::string& outputPath = "");
    // Pure persistent component: WC/SHaRC outgoing total, Kajiya indirect SH * B albedo.
    ref<Texture> evaluateCache(uint32_t samples = 64, uint32_t width = 320, uint32_t height = 180, uint32_t sequence = 0, const std::string& outputPath = "");
    Properties benchmarkCacheQueries(uint32_t width = 320, uint32_t height = 180, uint32_t samples = 64, uint32_t sequence = 0,
        uint32_t warmups = 8, uint32_t repetitions = 21, uint32_t batch = 8);
    Properties getWorldCacheFingerprint() const;
    Properties getProbeCaptureStats() const;
    Properties getProbePipelineStats() const;

private:
    enum class FinalGatherMode : uint32_t { Traditional = 0, KajiyaRTDGI = 1, ScreenProbeGather = 2, LumenScreenProbeGather = 3 };
    enum class WorldCacheView : uint32_t { Default, DiffuseOnly, Reflections };
    enum class DiffuseHitLightingMode : uint32_t { CacheOnly, NearHitLighting, AlwaysHitLighting };
    enum class GatherLightingMode : uint32_t { CommonCache, FixedDepth, KajiyaNative };
    uint64_t mGatherMethodEpoch = 0;
    struct GatherPreferences
    {
        bool finalGather = false, halfResolutionGather = false, restirGather = false;
        bool useRTXDI = true, useWRC = false, commonCacheGather = true;
        bool gatherDiffuse = true, gatherSpecular = true;
        template<typename T> void save(const T& o)
        {
            finalGather = o.finalGather; halfResolutionGather = o.halfResolutionGather; restirGather = o.restirGather;
            useRTXDI = o.useRTXDI; useWRC = o.useWRC; commonCacheGather = o.commonCacheGather;
            gatherDiffuse = o.gatherDiffuse; gatherSpecular = o.gatherSpecular;
        }
        template<typename T> void restore(T& o) const
        {
            o.finalGather = finalGather; o.halfResolutionGather = halfResolutionGather; o.restirGather = restirGather;
            o.useRTXDI = useRTXDI; o.useWRC = useWRC; o.commonCacheGather = commonCacheGather;
            o.gatherDiffuse = gatherDiffuse; o.gatherSpecular = gatherSpecular;
        }
    } mGatherPreferences;
    struct Options
    {
        uint3 counts = uint3(8, 6, 8);
        uint32_t rays = 256;
        bool rasterProbeUpdate = false;
        bool optimizedProbeCapture = true;
        bool precomputeProbePositions = true; // Cache relocated positions once per capture; false retains the A/B baseline.
        bool multiviewProbeCapture = false;
        bool multiviewAcrossProbes = false;
        uint32_t probeCaptureDiagnosticMode = 0; // 0 normal, 1 minimal PS, 2 full VS/clip all, 3 minimal VS/clip all, 4 no vertex-position input/clip all, 5 view-independent position/clip all.
        bool probeCapturePipelineStats = false;
        bool probeCaptureDiagnosticRestore = false;
        uint32_t probeCaptureTriangleDivisor = 1;
        bool captureOnly = false, validateCapture = false; // Diagnostic: retain the same probe field for A/B.
        uint32_t probeCubemapSize = 32;
        bool batchProbeUpdates = false;
        bool wrapProbeBatches = false; // Fill the frame budget across the end of the probe grid.
        uint32_t probesPerFrame = 1024;
        float hysteresis = 0.97f;
        float normalBias = 0.05f;
        float viewBias = 0.05f;
        float minFrontfaceDistance = 0.10f; // Fraction of the minimum probe spacing, like the bias properties.
        float intensity = 1.f;
        float3 gridMin = float3(-1.f);
        float3 gridMax = float3(1.f);
        bool autoBounds = true;
        bool relocation = true;
        bool classification = true;
        bool update = true;
        bool enableGI = true;
        bool worldCache = false;
        WorldCacheView worldCacheView = WorldCacheView::Default;
        bool hashCacheDebugView = false;
        bool cacheIndirectOnly = false; // Main WC/SHaRC storage omits local emission and direct light.
        bool worldCacheAdaptiveLOD = false;
        float worldCacheMixedVariance = 0.20f; // Shade unresolved high-variance hits within one finest cell. Zero keeps pure LOD.
        uint32_t worldCacheAdaptiveLevels = 5;
        float worldCacheAdaptiveMinCell = 0.016f;
        float worldCacheDirectVariance = 0.035f;
        float worldCacheNormalVariance = 0.04f;
        std::optional<DiffuseHitLightingMode> diffuseHitLightingMode; // Unset follows legacy scene settings.
        float worldCacheNearHitCells = 0.f; // Distance from the primary surface, in finest cell widths.
        bool amdGI12 = false; // Native AMD GI-1.2 updater and screen-probe interpolation.
        bool amdGI12NativeGather = true; // False explicitly selects shared FG comparison.
        bool amdGI12Resampling = false, amdGI12Multibounce = true, amdGI12Feedback = false;
        bool amdGI12Diagnostics = false; // Opt-in sync/readback and FG atomics; disable for timing.
        uint32_t amdGI12BucketBits = 14, amdGI12TilesPerBucketBits = 4; // Native capacity: 1020 MiB values + scratch.
        bool kajiya = false; // Native independent irradiance cache; common diffuse FG consumer only.
        bool kajiyaDiagnostics = false; // Optional cache counters; disabled for normal rendering.
        bool kajiyaLinearSH = true; // Messiah-style cosine-convolved linear SH; false selects native Geomerics.
        bool sharc = false; // Independent SHaRC backend within the shared world-cache/FG host.
        bool sharcCompact = false; // Native SDK 32-bit hash keys; false preserves the 64-bit baseline.
        bool sharcLocalOnlyGather = false; // Query only the gather hit; cache misses use local emission/direct lighting.
        bool commonCacheGather = true; // Native WC/SHaRC updates, shared raw B lookup/local fallback; no continuation.
        // Explicit spatial-scale experiment; cache representations and temporal histories stay native.
        bool commonScaleEnabled = false;
        bool preserveLightHistory = false; // Opt-in light-step experiment, independent of spatial scale.
        bool commonScaleDiagnostics = false; // Key-request level histograms; getStats synchronizes. Off for timings.
        float commonMinCell = .128f, commonFirstRadius = 1.792f;
        uint32_t sharcUpdateDownsample = 5, kajiyaUpdateStride = 1, amdGI12UpdateStride = 1;
        uint32_t kajiyaSamplesPerFrame = 4, kajiyaValidationSamplesPerFrame = 4;
        float sharcSceneScale = 20.f;
        uint32_t worldCacheDownsample = 8, worldCacheBounces = 3, worldCacheHistory = 16;
        float worldCacheDensity = 20.f, worldCacheMaxIntensity = 40.f;
        float worldCacheFirstRadius = 5.12f, worldCacheContinueProbability = .5f, worldCacheTraceDistance = 200.f;
        uint32_t worldCacheResolution = 80;
        // Experimental full-resolution, side-by-side Traditional FG. A uses the scene camera.
        bool worldCacheSplitView = false;
        float3 worldCacheViewB = float3(9.f, 1.6f, 0.f), worldCacheTargetB = float3(0.f, 2.f, 0.f);
        bool worldCacheFilter = false; // Optional UE tangent-plane filter; can blur across surface boundaries.
        bool finalGather = false;
        bool hoistNormalOct = true;
        bool skipDirectionNormalize = true;
        bool tetrahedralInterpolation = false; // Optional four-corner query; default SDK eight-corner interpolation.
        bool primaryShadingNormalCorrection = true; // Diagnostic A/B override; still honors the GBuffer policy.
        bool halfResolutionGather = false;
        bool jitterHalfGather = false;
        bool screenProbeGather = false; // Uniform + adaptive screen probes, 64 rays, external accumulation.
        bool lumenScreenProbeGather = false;
        bool kajiyaRTDGIAO = true;
        bool kajiyaRTDGILumenAO = false; // Alternative to the native reconstruction guide.
        bool kajiyaRTDGITemporalPermutations = true; // Native optional neighbor-history reuse.
        bool lumenScreenProbeAO = true; // Optional screen-space horizon AO.
        bool lumenScreenProbeStochasticInterpolation = true;
        bool lumenScreenProbeReconstructionJitter = true;
        uint32_t lumenScreenProbeTemporalMaxFrames = 32;
        GatherLightingMode gatherLightingMode = GatherLightingMode::CommonCache;
        bool comparisonLighting = false; // Legacy serialization alias; derived from gatherLightingMode.
        bool gatherRayStats = false; // Optional GPU atomics/readback. Disable when timing.
        float screenProbeAdaptiveAllocationFraction = 2.f; // Extra probes / uniform probes; zero disables refinement.
        bool kajiyaRTDGI = false; // Opt-in original-style diffuse screen pipeline, independent of cache backend.
        bool restirGather = false;
        bool restirTemporal = true;
        bool restirSpatial = true;
        bool restirSpatialFeedback = false; // Feed the final spatial reservoir into next-frame temporal reuse.
        bool restirTemporalCellMapping = true; // Prefer the reprojected coarse cell before searching neighbors.
        bool restirBiasCorrection = true;
        bool restirFullResolution = false;
        uint32_t restirSpatialSamples = 4;
        uint32_t restirSpatialPasses = 2;
        uint32_t restirIntegrateSamples = 16;
        float restirIntegrateRadius = 3.f;
        float restirSpatialRadius = 8.f;
        uint32_t restirMaxAge = 0; // Optional sample-age limit; disabled to preserve the static gather baseline.
        uint32_t restirHistoryLength = 20; // Effective candidate count, including the fresh candidate.
        bool gatherDiffuse = true;
        bool gatherSpecular = true; // Legacy lobe at gather resolution.
        bool traditionalReflections = false; // Historical property name. Shared full-resolution reflection for all four gathers.
        std::optional<bool> reflectionHitLighting; // Unset preserves the active World Cache preset.
        float reflectionMaxRoughness = .4f;
        bool showProbes = false;
        bool indirectOnly = false;
        bool useRTXDI = true;
        bool useWRC = false; // idTech 8 world radiance cache; DDGI + final gather only.
        bool wrcScreenCache = true; // Final gather reads the previous frame's gather pixels first.
        bool wrcGroupByMaterial = false; // Measured slower than one mixed dispatch (docs/IdTech8).
        uint32_t wrcStressMode = 0; // Experiment: 0 off, 1 common loop, 2 distinct loops per type.
        uint32_t wrcStressIterations = 0;
        bool wrcStressStats = false; // Wave diagnostics; disable during GPU timing.
        bool wrcFastPath = false; // Opt-in compact batch dispatch without per-ray diagnostic atomics; false preserves diagnostic tests.
        float wrcCellSize = 0.25f;   // Base cell width in world units (idTech 8: 25 cm).
        float wrcLodDistance = 8.f;  // World units; must stay below 64 cells for 8-bit wrapped keys.
        uint32_t wrcMaxLod = 64;
        uint32_t wrcProbeLimit = 16;
        uint32_t wrcTableSize = 262144; // Sponza fills ~51k slots per update; keep load below ~25%.
        bool wrcPersistentCache = false; // Stable entries with staggered expiration (A/B opt-in).
        uint32_t wrcPersistentMaxAge = 8; // Key-dependent lifetime in probe updates, 0..N-1.
        uint32_t wrcMaxAge = 0;
        uint32_t wrcShadeSamples = 1;
        bool wrcBypassSharing = false; // Validation: split dispatches with original per-ray shading.
        bool showWrcCells = false;
        bool wrcCellsXRay = false;
        uint32_t wrcCellsLod = 0; // 0 shows every occupied LOD.
        float wrcCellsOpacity = 0.65f;
    } mOptions;
    static bool useAdaptiveLOD(const Options& o)
    {
        return o.worldCacheAdaptiveLOD && o.worldCache && !o.sharc && !o.kajiya && !o.amdGI12 &&
            !o.cacheIndirectOnly && !o.worldCacheSplitView && o.gatherLightingMode != GatherLightingMode::FixedDepth;
    }
    // The matched view needs the native full cache and a separate incident-light buffer.
    // Keep the preference dormant on other backends and incompatible experiment modes.
    static WorldCacheView activeWorldCacheView(const Options& o)
    {
        return o.worldCache && !o.sharc && !o.kajiya && !o.amdGI12 && !o.cacheIndirectOnly &&
            !o.worldCacheAdaptiveLOD && !o.worldCacheSplitView &&
            o.finalGather && !o.restirGather && !o.kajiyaRTDGI && !o.screenProbeGather && o.gatherLightingMode == GatherLightingMode::CommonCache
            ? o.worldCacheView : WorldCacheView::Default;
    }
    bool usesFullResolutionReflections() const
    {
        return mOptions.finalGather && mOptions.traditionalReflections && !restirActive();
    }
    static bool hasWorldCacheReflections(const Options& o)
    {
        return o.worldCache && !o.sharc && !o.kajiya && !o.amdGI12 && o.finalGather && !o.restirGather &&
            o.traditionalReflections && o.gatherLightingMode == GatherLightingMode::CommonCache;
    }
    static bool reflectionHitLighting(const Options& o)
    {
        return o.reflectionHitLighting.value_or(o.cacheIndirectOnly || activeWorldCacheView(o) != WorldCacheView::Default);
    }
    static DiffuseHitLightingMode diffuseHitLighting(const Options& o)
    {
        return o.diffuseHitLightingMode.value_or(o.cacheIndirectOnly ? DiffuseHitLightingMode::AlwaysHitLighting :
            o.worldCacheNearHitCells > 0.f ? DiffuseHitLightingMode::NearHitLighting : DiffuseHitLightingMode::CacheOnly);
    }
    static const char* diffuseHitLightingName(DiffuseHitLightingMode mode)
    {
        return mode == DiffuseHitLightingMode::AlwaysHitLighting ? "AlwaysHitLighting" :
            mode == DiffuseHitLightingMode::NearHitLighting ? "NearHitLighting" : "CacheOnly";
    }
    static bool useMixedHitCorrection(const Options& o)
    {
        // Preserve adaptive-LOD experiments unless a diffuse policy was explicitly selected.
        return useAdaptiveLOD(o) && !o.diffuseHitLightingMode.has_value() && o.worldCacheMixedVariance > 0.f;
    }
    static bool needsWorldCacheAuxLighting(const Options& o)
    {
        // Keep both lighting representations warm across a reflection shading toggle.
        if (activeWorldCacheView(o) != WorldCacheView::Default || hasWorldCacheReflections(o)) return true;
        // Indirect-only storage needs auxiliary direct light for cache reads.
        // Full storage needs auxiliary indirect light for locally shaded hits.
        const auto mode = diffuseHitLighting(o);
        return o.worldCache && !o.sharc && !o.kajiya && !o.amdGI12 && o.commonCacheGather &&
            o.gatherLightingMode == GatherLightingMode::CommonCache &&
            (o.cacheIndirectOnly ? mode != DiffuseHitLightingMode::AlwaysHitLighting : mode != DiffuseHitLightingMode::CacheOnly);
    }
    bool renderFinalGatherModeUI(Gui::Widgets& gather, Properties& properties);
    struct RayProgram
    {
        ref<Program> program;
        ref<RtBindingTable> table;
        ref<RtProgramVars> vars;
        ref<ComputePass> compute; // RTDGI native non-ray stages only.
    } mTrace, mRender, mHalfGather;
    bool fixedDepthGather() const { return mOptions.finalGather && mOptions.gatherLightingMode == GatherLightingMode::FixedDepth; }
    bool sharedPrimaryGather() const { return (mOptions.lumenScreenProbeGather || mOptions.kajiyaRTDGI) && mOptions.gatherLightingMode != GatherLightingMode::KajiyaNative; }
    const char* gatherLightingModeName() const
    {
        return mOptions.gatherLightingMode == GatherLightingMode::FixedDepth ? "FixedDepth" :
            mOptions.gatherLightingMode == GatherLightingMode::KajiyaNative ? "KajiyaNative" : "CommonCache";
    }
    ref<Buffer> mpGatherRayCounters;
    RayProgram mComparisonDirect;
    struct ComparisonDirectState
    {
        ref<Texture> lighting[2], geometry[2], signature[2];
        uint2 dim = uint2(0);
        uint32_t ping = 0;
        uint64_t epoch = ~0ull;
        bool valid = false, reset = true;
        float4x4 previousViewProj = float4x4::identity(), previousView = float4x4::identity();
    } mComparisonDirectState;
    void prepareComparisonDirect(RenderContext* context, uint2 dim);
    void bindComparisonDirect(const ShaderVar& root);
    void executeComparisonDirect(RenderContext* context, const RenderData& data);
    struct LumenScreenProbeState
    {
        RayProgram place, mark, spawn, args, screenData, importance, trace, aoDepth, shortAO, aoUpsample, scatter, spatial, sh, irradiance, integrate, temporal;
        ref<Buffer> probes[2], masks, headers, indices, counters, brdf, rayInfo, traces, radiance[2], historyRadiance, harmonics;
        ref<Buffer> dispatchArgs, disocclusion, traceMoving, moving;
        ref<Texture> blueNoise, resolved, irradianceAtlas, aoDepthTexture, shortAOTexture, fullAOTexture, aoHistory[2], lighting[2], geometry[2];
        uint2 dim = uint2(0), grid = uint2(0);
        uint32_t capacity = 0, adaptiveCapacity = 0, ping = 0, frame = 0, spatialPass = 0, stageMask = 0;
        bool valid = false, reset = true;
        bool globalLightingValid = false, screenHistoryValid = false;
        float previousSunIntensity = 0.f, previousSkyIntensity = 0.f;
        uint64_t allocatedBytes = 0;
        float4x4 previousViewProj = float4x4::identity(), previousView = float4x4::identity();
    } mLumenScreenProbe;
    void prepareLumenScreenProbe(RenderContext* context, uint2 dim);
    void bindLumenScreenProbe(const ShaderVar& root, const RayProgram& program);
    void executeLumenScreenProbe(RenderContext* context, const RenderData& data);
    RayProgram mScreenProbePlace, mScreenProbeAdaptive8, mScreenProbeAdaptive4, mScreenProbeTrace, mScreenProbeResolve;
    ref<Buffer> mpScreenProbeIrradiance, mpScreenProbeData, mpScreenProbeMap8, mpScreenProbeMap4, mpScreenProbeCounters;
    uint32_t mScreenProbeAdaptiveCapacity = 0;
    uint2 mScreenProbeDim = uint2(0);
    RayProgram mWrcTrace;
    ref<ComputePass> mpWrcBuild, mpWrcPrepare, mpWrcShade, mpWrcGather, mpWrcMaintain;
    uint32_t mWrcTypeCount = 0;
    uint32_t getWrcDispatchCount() const { return mOptions.wrcGroupByMaterial ? mWrcTypeCount : 1u; }
    // WRC exists only for DDGI + (non-ReSTIR) final gather; setProperties enforces it.
    bool wrcActive() const { return mOptions.useWRC && mOptions.finalGather && !mOptions.restirGather && !mOptions.worldCache; }
    bool screenCacheActive() const { return wrcActive() && mOptions.wrcScreenCache && mOptions.enableGI; }
    void bindWrcLookup(const ShaderVar& root);
    void prepareScreenCache(const uint2& frameDim);
    float3 mWrcCamera = float3(0.f); // Camera of the latest WRC update; keys depend on it.
    ref<Texture> mpScreenCacheColor[2], mpScreenCachePos[2];
    uint32_t mScreenCacheWrite = 0;
    bool mScreenCacheValid = false, mScreenCacheHalf = false;
    float4x4 mScreenCachePrevViewProj = float4x4::identity();
    float3 mScreenCachePrevCamera = float3(0.f);
    uint2 mScreenCachePrevOffset = uint2(0);
    ref<Buffer> mpFgCacheCounters;

    struct AmdGI12State
    {
        std::map<std::string, ref<Buffer>> buffers;
        std::map<std::string, ref<Texture>> textures;
        std::map<std::string, ref<ComputePass>> passes;
        ref<Buffer> hashUint[24], hashUint2[3], hashFloat4[2], hashFloat;
        std::unique_ptr<PrefixSum> scan;
        uint2 dimensions = uint2(0), probeCount = uint2(0);
        uint32_t maxProbes = 0, maxSpawn = 0, maxRays = 0, tiles = 0, cells = 0, mipCount = 0;
        uint32_t frame = 0, ping = 0, bucketBits = 0, tileBits = 0;
        bool reset = true;
        uint64_t allocatedBytes = 0, allocatedTextureBytes = 0;
        float3 previousEye = float3(0);
        float4x4 previousViewProjection = float4x4::identity();
    } mAmdGI12;
    void prepareAmdGI12(RenderContext* context, const RenderData& data);
    void updateAmdGI12(RenderContext* context, const RenderData& data);
    void bindAmdGI12(const ShaderVar& root);
    void bindAmdGI12Scene(RenderContext* context, const ref<ComputePass>& pass, const RenderData& data);
    ref<ComputePass> createAmdGI12Pass(const char* file, const char* entry, bool prepareGBuffer = false);
    void prepareKajiya(RenderContext* context);
    void updateKajiya(RenderContext* context, const RenderData& data);
    void bindKajiya(const ShaderVar& root);
    RayProgram mKjAccessibility, mKjValidate, mKjTrace;
    ref<ComputePass> mpKjLifecycle[8];
    ref<ComputePass> mpDenseCacheEvaluation;
    bool mKjDiagnosticsEnabled = false; // Last prepared variant; prevents stale counters on enable.
    ref<Buffer> mpKjMeta, mpKjGrid[2], mpKjCell, mpKjLife, mpKjPool, mpKjVotes, mpKjActive, mpKjReady;
    ref<Buffer> mpKjSpatial, mpKjProposal, mpKjSH, mpKjAux, mpKjStats, mpKjOccupancy, mpKjBlockSums;
    int3 mKjOrigin[12] = {}, mKjScroll[12] = {};
    uint32_t mKjFrames = 0, mKjGridIndex = 0;
    bool mKjReset = true;
    void prepareWorldCache(RenderContext* context);
    void prepareSharc(RenderContext* context);
    void bindSharc(const ShaderVar& root);
    void updateSharc(RenderContext* context, const RenderData& data);
    ref<Buffer> mpSharcHash, mpSharcAccum, mpSharcResolved, mpSharcStats;
    float3 mSharcPreviousCamera = float3(0.f);
    void updateWorldCache(RenderContext* context, const RenderData& data);
    void bindWorldCache(const ShaderVar& root, uint32_t stage = 0); // 0 consumer,1 generate,2 trace,3 last,4 direct,5 backprop,6 update,7 grid
    void renderWorldCacheUI(Gui::Widgets& widgets);
    void drawWorldCacheSurface(RenderContext* context, const RenderData& data);
    ref<ComputePass> mpWorldCacheSurface;
    void bindSurfaceCacheRead(RenderContext* context, const ShaderVar& root, const ref<Texture>& vbuffer);
    void updateHashCacheDebug(RenderContext* context, const RenderData& data);
    void renderHashCacheDebugUI(Gui::Widgets& widgets);
    struct HashCacheDebug
    {
        ref<ComputePass> pass;
        ref<Buffer> output, readback;
        ref<Fence> fence;
        uint64_t pending = 0;
        // Signed cell + width, face normal + level, material multiplier + bin,
        // position + validity, then up to eight RGB + hash slot rows.
        float4 rows[12] = {};
        uint2 pixel = {}, pendingPixel = {};
        bool ready = false;
    } mHashDebug;
    float2 mHashCursor = float2(.5f);
    bool mShowRawSharc = false;
    RayProgram mWorldCacheTrace;
    ref<ComputePass> mpWorldCacheLightGrid, mpWorldCacheGenerate, mpWorldCacheLast, mpWorldCacheDirect, mpWorldCacheResolve, mpWorldCacheBackprop, mpWorldCacheRefine;
    ref<Buffer> mpWCLightGridCount, mpWCLightGridIndices;
    ref<Texture> mpWCSkyCube, mpWCSkySource, mpWCSkyMipSource, mpWCBlueNoise;
    ref<Sampler> mpWCSkySourceSampler;
    ref<ComputePass> mpWCSkyPrefilter;
    ref<ComputePass> createWorldCacheScenePass(const char* entry);
    void bindWorldCacheScenePass(RenderContext* context, const ref<ComputePass>& pass, const RenderData& data);
    ref<Buffer> mpWCState, mpWCKeys, mpWCLighting, mpWCAccumulation, mpWCStats;
    ref<Buffer> mpWCAdaptiveHistory, mpWCAdaptiveMoments;
    ref<Texture> mpWCChildEntry;
    ref<Buffer> mpWCIndirectLighting, mpWCIndirectSum;
    ref<Texture> mpWCHitT, mpWCSortKey, mpWCHitRay, mpWCContinuation, mpWCEntry, mpWCAlbedo, mpWCNormal, mpWCEmissive, mpWCDirect, mpWCLastRay, mpWCLastVertex;
    uint2 mWCPathDim = uint2(0);
    uint32_t mWCMaxVertices = 0, mWCDownsample = 8;
    float3 mWCCacheOrigin = float3(0.f);
    float3 mWCCacheOriginB = float3(0.f);
    ref<Buffer> mpCommonScaleStats; // 32 requested levels + overflowed level requests, per frame.
    void bindCommonScaleDiagnostics(const ShaderVar& root);
    bool mWorldCacheReset = true, mWCNeedsFill = true;
    uint32_t mWorldCacheFrames = 0;
    void buildRayProgram(RayProgram& ray, const char* shader, const char* entry);
    void createPrograms();
    void allocateWrcResources();
    void clearWrc(RenderContext* context);
    void bindWrcProgram(RayProgram& ray, const RenderData& data);
    void bindWrcResources(const ShaderVar& root, uint32_t shaderBucket = 0);
    void bindWrcCompute(RenderContext* context, const ref<ComputePass>& pass, const RenderData& data, uint32_t shaderBucket = 0);
    ref<ComputePass> createWrcCompute(const char* entry);
    void traceWithWrc(RenderContext* context, const RenderData& data);
    void drawWrcCells(RenderContext* context, const ref<Texture>& color);
    void drawProbeVisualization(RenderContext* context, const RenderData& data);
    ref<ComputePass> mpProbeVisUpdate, mpProbeVisDraw;
    ref<Buffer> mpProbeVisBounds, mpProbeVisBlasBuffer, mpProbeVisBlasScratch;
    ref<Buffer> mpProbeVisInstances, mpProbeVisTlasBuffer, mpProbeVisTlasScratch;
    ref<RtAccelerationStructure> mpProbeVisBlas, mpProbeVisTlas;
    uint32_t mProbeVisCount = 0;
    void allocateResources(RenderContext* context);
    void clearHistory(RenderContext* context);
    void uploadConstants();
    void bindRayProgram(RayProgram& ray, const RenderData& data);
    void updateProbes(RenderContext* context);
    uint32_t getProbeViewInstancingTier() const;
    void rasterizeProbes(RenderContext* context, const RenderData& data);
    ref<GraphicsState> mpProbeCaptureState;
    ref<Program> mpProbeCaptureProgram;
    ref<Program> mpProbeCapturePrograms[32];
    ref<ProgramVars> mpProbeCaptureVariables[32];
    ref<ProgramVars> mpProbeCaptureVars;
    ref<Fbo> mpProbeCaptureFbo;
    ref<Texture> mpProbeCaptureHits, mpProbeCaptureDepth;
    uint32_t mRasterOffset = 0;
    uint32_t mProbeCaptureDiagnosticShader = 0;
    bool mProbeCapturePrecomputed = false;
    ref<ComputePass> mpPrecomputeProbePositions;
    ref<Buffer> mpCaptureProbePositions;
    uint32_t mCaptureProbePositionCapacity = 0;
    bool mProbeCaptureOptimized = false, mProbeCaptureMultiview = false, mProbeCaptureAcrossProbes = false;
    std::shared_ptr<ProbeCapturePipelineDiagnostics> mpProbePipelineDiagnostics;
    ref<ComputePass> mpProbeCaptureCompare;
    ref<Texture> mpProbeCaptureReference;
    ref<Buffer> mpProbeCaptureDifference;
    ref<ComputePass> mpProbeCaptureCull;
    ref<Buffer> mpProbeViewMasks;
    ref<Buffer> mpProbeMeshBounds, mpProbeDraw16, mpProbeDraw32, mpProbeDrawCounts;
    ref<Vao> mpProbeCaptureVao16, mpProbeCaptureVao32;

    ref<Scene> mpScene;
    ref<SampleGenerator> mpSampleGenerator;
    ref<Buffer> mpVolume;
    ref<Buffer> mpDiagnostics;
    ref<Buffer> mpWrcHits, mpWrcOwners, mpWrcKeys, mpWrcRadiance, mpWrcLastUpdate, mpWrcCounters;
    ref<Buffer> mpWrcRaySlots, mpWrcActiveSlots, mpWrcActiveCounts, mpWrcDispatchArgs, mpWrcTypeMap;
    ref<ComputePass> mpWrcDebugPrepare;
    ref<RasterPass> mpWrcDebugDraw;
    ref<Buffer> mpWrcDebugArgs;
    ref<Texture> mpWrcDebugDepth;
    ref<Fbo> mpWrcDebugFbo;
    bool mWrcReallocate = true, mWrcResetPending = true;
    uint64_t mWrcInvalidations = 0, mWrcAllocatedBytes = 0;
    std::unique_ptr<EnvMapSampler> mpEnvMapSampler;
    ref<EnvMap> mpSamplerSource;
    ref<Texture> mpRayData, mpIrradiance, mpDistance, mpProbeData, mpVariability;
    ref<Sampler> mpSampler;
    ref<ComputePass> mpBlendIrradiance, mpBlendDistance, mpRelocate, mpClassify;
    float3 mGridMin = float3(0.f), mGridMax = float3(0.f), mSpacing = float3(1.f);
    uint32_t mFrame = 0, mUpdatedFrames = 0;
    uint32_t mProbeCursor = 0, mProbeBatchCount = 0, mProbeSweeps = 0;
    uint32_t mLastProbeBatchStart = 0, mLastProbeBatchCount = 0;
    uint64_t mProbeUpdatesTotal = 0;
    uint2 mGatherOffset = uint2(0);
    struct KajiyaRTDGIState
    {
        RayProgram reproject, validate, candidate, temporal, spatial, resolve, temporalFilter, spatialFilter;
        RayProgram aoTrace, aoSpatial, aoUpsample, aoTemporal, reprojectionMap, invalidityIntegrate;
        RayProgram lumenAODepth, lumenAOTrace, lumenAOUpsample, lumenAOTemporal;
        ref<Texture> lumenNoise, lumenDepth, lumenShortAO, lumenFullAO, lumenAOHistory[2];
        uint64_t lumenAOBytes = 0;
        // Native temporal SoA. Register-local samples never own persistent storage.
        ref<Texture> radiance[2], rayOrigin[2], ray[2], reservoir[2], candidateMeta[2], hitNormal[2];
        ref<Texture> candidateRadiance, candidateNormal, candidateHit, packedTemporal, spatialSamples[2];
        ref<Texture> validationPre, validationCurrent, halfSSAO, bouncedRadiance[2], blueNoise;
        ref<Texture> feedback[2], moments[2], reprojected, resolved, filtered, spatialFiltered;
        uint64_t allocatedTextureBytes = 0;
        ref<Texture> aoRaw, aoFiltered, aoFull, aoHistory[2], aoFinal;
        ref<Texture> reprojection, invalidity[2];
        ref<Texture> depth[2], halfDepth, halfNormal, packedNormal, geometricNormal, velocity;
        RayProgram bridge, composite;
        float4x4 previousView = float4x4::identity();
        uint2 dim = uint2(0);
        float4x4 previousViewProj = float4x4::identity();
        uint32_t ping = 0, pass = 0, frame = 0, stageMask = 0;
        uint64_t resets = 0;
        bool valid = false, reset = true;
    } mKajiyaRTDGI;
    void prepareKajiyaRTDGI(RenderContext* context, uint2 dim);
    void executeKajiyaRTDGI(RenderContext* context, const RenderData& data);
    void bindKajiyaRTDGI(const ShaderVar& root, const RayProgram& program);
    RayProgram mRestirInitialProgram, mRestirTemporalProgram, mRestirSpatialProgram, mRestirIntegrateProgram;
    ref<Buffer> mpRestirInitial, mpRestirTemporal, mpRestirSpatial, mpRestirHistory;
    ref<Buffer> mpRestirInput, mpRestirOutput;
    uint2 mRestirDim = uint2(0), mRestirPreviousOffset = uint2(0);
    float4x4 mRestirPreviousViewProj = float4x4::identity();
    uint32_t mRestirSpatialPassIndex = 0;
    bool mRestirHistoryValid = false;
    bool restirActive() const { return mOptions.restirGather && mOptions.finalGather && mOptions.enableGI; }
    bool mRestirResetPending = true;
    uint64_t mRestirResetCount = 0;
    bool mSupported = true;
    bool mHasDirectLighting = false;
    bool mReallocate = true, mRebuildPrograms = true, mResetPending = true, mOptionsChanged = true;
    std::string mStatus = "Load a scene to start DDGI.";
    std::mt19937 mRandom{1337};
};
