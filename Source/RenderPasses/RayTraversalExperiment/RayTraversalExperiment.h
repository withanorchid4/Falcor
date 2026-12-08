#pragma once
#include "Falcor.h"
#include "RenderGraph/RenderPass.h"
#include <functional>
#include <map>
#include "NativeBrixelizer.h"
using namespace Falcor;

/** Isolated, opt-in camera-ray experiment. Never writes scene or upstream color. */
class RayTraversalExperiment : public RenderPass
{
public:
    FALCOR_PLUGIN_CLASS(RayTraversalExperiment, "RayTraversalExperiment", "Opt-in camera-ray traversal experiments.");
    static ref<RayTraversalExperiment> create(ref<Device> d, const Properties& p) { return make_ref<RayTraversalExperiment>(d, p); }
    RayTraversalExperiment(ref<Device> device, const Properties& props);
    Properties getProperties() const override;
    RenderPassReflection reflect(const CompileData&) override;
    void setScene(RenderContext*, const ref<Scene>& scene) override;
    void execute(RenderContext*, const RenderData&) override;
    void renderUI(Gui::Widgets&) override;
    bool isEnabled() const { return mEnabled; }
    void setEnabled(bool value);
    bool getSynchronousTiming() const { return mTiming; }
    void setSynchronousTiming(bool value) { mTiming = value; }
    std::string getAlgorithm() const;
    void setAlgorithm(const std::string& value);
    void setCellSize(float value);
    float getCellSize() const { return mCellSize; }
    void setOmega(float value);
    void rebuild();
    int getNativeDiagnostic() const { return mNativeDiagnostic; }
    void setNativeDiagnostic(int v) { FALCOR_CHECK(v >= -1 && v <= 5, "diagnostic must be -1..5"); mNativeDiagnostic=v; }
    bool getNativeFreeze() const { return mNativeFreeze; }
    void setNativeFreeze(bool v) { mNativeFreeze=v; }
    Properties getStatistics() const;
    void saveResults(const std::string& filename);
    bool getWorkloadDiagnostic() const { return mWorkloadDiagnostic; }
    void setWorkloadDiagnostic(bool v);
    void saveWorkload(const std::string& filename);
    void generateSecondaryFixture(const std::string& directory, uint32_t seed, float offset);
    void loadSecondaryRays(const std::string& filename);
    bool mExternalSecondary = false;
    bool getWorkloadDiffuse() const { return mWorkloadDiffuse; }
    void setWorkloadDiffuse(bool v);
    bool mWorkloadDiffuse = false;
    ref<Buffer> mpWorkloadRays;
    bool mWorkloadDiagnostic = false;
    bool mWorkloadCaptureValid = false;
    uint64_t mWorkloadCaptureElements = 0;
    void clearWorkloadBindings(bool clearCounters, bool clearRays);
    ref<Buffer> mpWorkload;
    void runGVDBQA(const std::string& directory);
    void runGVDBSourceQA(const std::string& directory);
    void runGodotQA(const std::string& directory);
    void runVVGIQA(const std::string& directory);
    // Explicit offline Bunny capture only; never enabled by normal rendering.
    void captureBunnyDiagnostic(const std::string& directory);
    std::string mBunnyDiagnosticDirectory;

private:
    ref<ComputePass> program(const std::string& file, const std::string& entry, bool scene = false);
    void bindBuild(const ShaderVar&);
    void bindGrid(const ShaderVar&, uint2 frameDim);
    void buildBase(RenderContext*);
    void buildSDF(RenderContext*);
    void buildGlobalField(RenderContext*);
    uint32_t mGlobalResolution = 128;
    float mGlobalCell = 0;
    bool mGlobalStrict = false;
    bool mGlobalManualInterpolation = false; // Optional FP32 interpolation of unchanged R16F nodes.
    bool mGlobalIntervalFix = false; // Experiment switch; old reference remains default pending GPU review.
    ref<Texture> mpGlobalSDF, mpGlobalBDF;
    uint64_t mGlobalCorrected = 0, mGlobalMissing = 0;
    double mGlobalHalfError = 0, mGlobalBuildMs = 0;
    void buildBinary(RenderContext*);
    void buildPacked(RenderContext*);
    void buildVVGI(RenderContext*);
    ref<Buffer> mpVVGIMasks;
    uint4 mVVGILevelInfo[4] = {};
    double mVVGIMs = 0;
    void buildGodotPacked(RenderContext*);
    void buildGVDBSource(RenderContext*);
    void bindGVDBSource(const ShaderVar&);
    ref<Buffer> mpGVDBNodes, mpGVDBMasks, mpGVDBChildren, mpGVDBActive;
    uint4 mGVDBLevelInfo[5] = {};
    uint32_t mGVDBTopLevel = 0;
    uint64_t mGVDBBytes = 0;
    double mGVDBBuildMs = 0;
    void buildROMA(RenderContext*);
    void buildBrickRoma(RenderContext*);
    ref<Texture> mpSnapMasks;
    ref<Buffer> mpSnapBases;
    uint64_t mSnapPayload = 0, mSnapMetadata = 0, mSnapScratch = 0;
    uint32_t mSnapReferences = 0, mSnapAtlasWidth = 0;
    uint64_t mBaseBuildCount = 0;
    bool mSnapValidation = false;
    bool mSkipVisualization = false;
    uint32_t mSnapOptimization = 0;
public:
    uint32_t getSnapOptimization() const { return mSnapOptimization; }
    void setSnapOptimization(uint32_t v);
private:
    double measure(RenderContext*, const std::function<void()>&);
    void linearDispatch(RenderContext*, const ref<ComputePass>&, uint64_t count);
    void releaseData();
    void checkAllocation(uint64_t bytes, const char* stage);
#if FALCOR_NATIVE_BRIXELIZER
    std::shared_ptr<NativeBrixelizer> mpNative;
    NativeBrixelizer::Config mNativeConfig;
    double mNativeUpdateMs = 0;
#endif
    int mNativeDiagnostic = -1;
    bool mNativeFreeze = false;
    bool mEnabled = false, mTiming = false, mDirty = true, mPackedFull = false, mAnyHit = false;
    uint32_t mAlgorithm = 2, mPadding = 3, mRomaAngular = 4, mRomaResolution = 0, mDisplay = 0;
    float mCellSize = .2f, mOmega = 1.2f, mDepthScale = 30.f;
    uint64_t mMemoryLimitMiB = 8192, mVoxelCount = 0, mRomaBytes = 0;
    uint32_t mTriangleCount = 0, mInstanceCount = 0, mLevelCount = 0, mRomaSplit = 1, mRomaMaxWords = 0;
    uint3 mDims = uint3(0);
    float3 mLo = float3(0);
    uint4 mLevelInfo[6] = {};
    uint4 mPackedOffsets = uint4(0);
    uint32_t mBrixActive = 0;
    uint64_t mBrixBytes = 0;
    double mBrixMs = 0;
    double mVoxelMs = 0, mFieldMs = 0, mStructureMs = 0, mTraceMs = 0, mVisualizeMs = 0, mTotalMs = 0;
    double mBinaryMs = 0, mPackedMs = 0, mGodotMs = 0, mRomaMs = 0;
    uint64_t mBuildCount = 0, mTraceCount = 0;
    uint32_t mRetireFrames = 0, mScratchFrames = 0;
    uint64_t mGpuBudgetBytes = 0, mGpuUsageBytes = 0;
    ref<Scene> mpScene;
    ref<Buffer> mpOccupancy, mpInstances, mpHierarchy, mpPacked, mpRoma[3], mpViews;
    ref<Texture> mpField, mpLastResult, mpGodotBlocks, mpGodotRegions;
    ref<Buffer> mpBrixBricks, mpBrixMiddle, mpBrixTop;
    ref<Sampler> mpSampler;
    ref<ComputePass> mpTrace, mpVisualize;
    std::map<std::string, ref<ComputePass>> mPrograms;
    std::map<std::string, ref<ComputePass>> mTracePrograms;
    std::string mStatus = "Disabled";
};
