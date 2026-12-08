#include "RayTraversalExperiment.h"
#include "RomaDirections.h"
#include "GlobalBDF.h"
#include <algorithm>
#include <cmath>
#include <chrono>
#include <cctype>
#include <fstream>
#include <limits>
#if defined(_WIN32) && FALCOR_HAS_D3D12
#include "Core/API/NativeHandleTraits.h"
#include <dxgi1_4.h>
#include <wrl/client.h>
#pragma comment(lib, "dxgi.lib")
#endif

namespace
{
// Stable shader IDs: retired adapter IDs 10..14 must never be reassigned.
struct Algorithm { uint32_t id; const char* name; const char* label = nullptr; };
const Algorithm kAlgorithms[] = {
    {0, "sdf"},
    {1, "sdf-enhanced"},
    {2, "dda"},
    {3, "gvdb-hdda", "GVDB HDDA"},
    {4, "godot-hdda", "Godot HDDA"},
    {5, "fast-hdda"},
    {6, "roma-snap"},
    {7, "roma-nosnap"},
    {8, "hwrt"},
    {9, "dda-absolute"},
    {15, "amd-brixelizer-native"},
    {16, "aabb-roma-brick-snap16"},
    {17, "fast-hdda-vvgi"},
    {18, "hdda-packed-legacy"},
    {19, "gvdb-source"},
    {20, "bdf-global"},
    {21, "sdf-global-reference"},

};
uint64_t volume(uint3 d)
{
    return uint64_t(d.x) * d.y * d.z;
}
uint3 divided(uint3 d, uint32_t edge)
{
    return (d + uint3(edge - 1)) / edge;
}
const auto kShaderDir = std::filesystem::path(__FILE__).parent_path();
void bufferIfPresent(const ShaderVar& v, const char* name, const ref<Buffer>& buffer)
{
    auto member = v.findMember(name);
    if (member.isValid())
        member = buffer;
}
} // namespace

extern "C" FALCOR_API_EXPORT void registerPlugin(PluginRegistry& registry)
{
    registry.registerClass<RenderPass, RayTraversalExperiment>();
    ScriptBindings::registerBinding(
        [](pybind11::module& m)
        {
            pybind11::class_<RayTraversalExperiment, RenderPass, ref<RayTraversalExperiment>> p(m, "RayTraversalExperiment");
            p.def_property("enabled", &RayTraversalExperiment::isEnabled, &RayTraversalExperiment::setEnabled);
            p.def_property(
                "synchronousTiming", &RayTraversalExperiment::getSynchronousTiming, &RayTraversalExperiment::setSynchronousTiming
            );
            p.def_property("nativeDiagnostic", &RayTraversalExperiment::getNativeDiagnostic, &RayTraversalExperiment::setNativeDiagnostic);
            p.def_property("nativeFreeze", &RayTraversalExperiment::getNativeFreeze, &RayTraversalExperiment::setNativeFreeze);
            p.def_property("algorithm", &RayTraversalExperiment::getAlgorithm, &RayTraversalExperiment::setAlgorithm);
            p.def_property("cellSize", &RayTraversalExperiment::getCellSize, &RayTraversalExperiment::setCellSize);
            p.def("setOmega", &RayTraversalExperiment::setOmega);
            p.def("rebuild", &RayTraversalExperiment::rebuild);
            p.def("getStats", [](const RayTraversalExperiment& self) { return self.getStatistics().toPython(); });
            p.def("saveResults", &RayTraversalExperiment::saveResults);
            p.def_property("snapOptimization", &RayTraversalExperiment::getSnapOptimization, &RayTraversalExperiment::setSnapOptimization);
            p.def_property("workloadDiagnostic", &RayTraversalExperiment::getWorkloadDiagnostic, &RayTraversalExperiment::setWorkloadDiagnostic);
            p.def("saveWorkload", &RayTraversalExperiment::saveWorkload);
            p.def("generateSecondaryFixture", &RayTraversalExperiment::generateSecondaryFixture);
            p.def("loadSecondaryRays", &RayTraversalExperiment::loadSecondaryRays);
            p.def_property("workloadDiffuse", &RayTraversalExperiment::getWorkloadDiffuse, &RayTraversalExperiment::setWorkloadDiffuse);
            p.def("runGVDBQA", &RayTraversalExperiment::runGVDBQA);
            p.def("runGVDBSourceQA", &RayTraversalExperiment::runGVDBSourceQA);
            p.def("runGodotQA", &RayTraversalExperiment::runGodotQA);
            p.def("runVVGIQA", &RayTraversalExperiment::runVVGIQA);
            p.def("captureBunnyDiagnostic", &RayTraversalExperiment::captureBunnyDiagnostic);
            p.def_readwrite("bunnyDiagnosticDirectory", &RayTraversalExperiment::mBunnyDiagnosticDirectory);
        }
    );
}

RayTraversalExperiment::RayTraversalExperiment(ref<Device> d, const Properties& props) : RenderPass(d)
{
    for (const auto& [key, value] : props)
    {
        if (key == "enabled")
            mEnabled = value;
        else if (key == "algorithm")
            setAlgorithm(value);
        else if (key == "cellSize")
            setCellSize(value);
        else if (key == "globalResolution") mGlobalResolution = value;
        else if (key == "globalStrict") mGlobalStrict = value;
        else if (key == "globalIntervalFix") mGlobalIntervalFix = value;
        else if (key == "globalManualInterpolation") mGlobalManualInterpolation = value;
        else if (key == "omega")
            setOmega(value);
        else if (key == "paddingCells")
            mPadding = value;
        else if (key == "romaAngular")
            mRomaAngular = value;
        else if (key == "romaResolution")
            mRomaResolution = value;
        else if (key == "packedFullLevels")
            mPackedFull = value;
        else if (key == "anyHit")
            mAnyHit = value;
        else if (key == "synchronousTiming")
            mTiming = value;
#if FALCOR_NATIVE_BRIXELIZER
        else if (key == "nativeCascades") mNativeConfig.cascades = value;
        else if (key == "nativeStartCascade") mNativeConfig.startCascade = value;
        else if (key == "nativeEndCascade") mNativeConfig.endCascade = value;
        else if (key == "nativeMaxReferences") mNativeConfig.maxReferences = value;
        else if (key == "nativeTriangleSwapBytes") mNativeConfig.triangleSwapBytes = value;
        else if (key == "nativeMaxBricksPerBake") mNativeConfig.maxBricks = value;
        else if (key == "nativeSolveEpsilon") mNativeConfig.solveEpsilon = value;
#endif
        else if (key == "snapValidation") mSnapValidation = value;
        else if (key == "snapOptimization") setSnapOptimization(value);
        else if (key == "skipVisualization") mSkipVisualization = value;
        else if (key == "memoryLimitMiB")
            mMemoryLimitMiB = value;
        else
            FALCOR_THROW("Unknown RayTraversalExperiment property '{}'", key);
    }
    FALCOR_CHECK(mPadding >= 1 && mPadding <= 32, "paddingCells must be in [1,32]");
    FALCOR_CHECK(mRomaAngular == 4 || mRomaAngular == 8, "romaAngular must be 4 or 8");
    FALCOR_CHECK(mRomaResolution <= 2048, "romaResolution must be zero or at most 2048");
}
Properties RayTraversalExperiment::getProperties() const
{
    Properties p;
    p["enabled"] = mEnabled;
    p["algorithm"] = getAlgorithm();
    p["cellSize"] = mCellSize;
    p["omega"] = mOmega;
    p["globalResolution"] = mGlobalResolution;
    p["globalStrict"] = mGlobalStrict;
    p["globalIntervalFix"] = mGlobalIntervalFix;
    p["globalManualInterpolation"] = mGlobalManualInterpolation;
    p["paddingCells"] = mPadding;
    p["romaAngular"] = mRomaAngular;
    p["romaResolution"] = mRomaResolution;
    p["packedFullLevels"] = mPackedFull;
    p["anyHit"] = mAnyHit;
    p["synchronousTiming"] = mTiming;
    p["snapOptimization"] = mSnapOptimization;
    p["skipVisualization"] = mSkipVisualization;
#if FALCOR_NATIVE_BRIXELIZER
    p["nativeCascades"] = mNativeConfig.cascades;
    p["nativeStartCascade"] = mNativeConfig.startCascade;
    p["nativeEndCascade"] = mNativeConfig.endCascade;
    p["nativeSolveEpsilon"] = mNativeConfig.solveEpsilon;
    p["nativeMaxReferences"] = mNativeConfig.maxReferences;
    p["nativeTriangleSwapBytes"] = mNativeConfig.triangleSwapBytes;
    p["nativeMaxBricksPerBake"] = mNativeConfig.maxBricks;
#endif
    p["memoryLimitMiB"] = mMemoryLimitMiB;
    return p;
}
RenderPassReflection RayTraversalExperiment::reflect(const CompileData&)
{
    RenderPassReflection r;
    r.addOutput("result", "Independent (world distance, visits, hit, flags)")
        .format(ResourceFormat::RGBA32Float)
        .bindFlags(ResourceBindFlags::UnorderedAccess);
    r.addOutput("color", "Independent depth/step visualization")
        .format(ResourceFormat::RGBA8Unorm)
        .bindFlags(ResourceBindFlags::UnorderedAccess);
    return r;
}
void RayTraversalExperiment::setScene(RenderContext*, const ref<Scene>& scene)
{
    releaseData();
    mPrograms.clear();
    mpTrace = nullptr;
    mpScene = scene;
}
void RayTraversalExperiment::setEnabled(bool value)
{
    mEnabled = value;
    if (!value)
    {
        releaseData();
        mStatus = "Disabled";
    }
}
std::string RayTraversalExperiment::getAlgorithm() const
{
    for (const auto& algorithm : kAlgorithms)
        if (algorithm.id == mAlgorithm) return algorithm.name;
    FALCOR_THROW("Invalid traversal algorithm ID {}", mAlgorithm);
}
void RayTraversalExperiment::setAlgorithm(const std::string& s)
{
    // Stable IDs/kernels; retain old scene/config names as input aliases.
    std::string name = s;
    std::transform(name.begin(), name.end(), name.begin(), [](unsigned char c) { return char(std::tolower(c)); });
    std::replace(name.begin(), name.end(), ' ', '-');
    if (name == "hdda") name = "gvdb-hdda";
    if (name == "hdda-packed") name = "godot-hdda";
    for (const auto& algorithm : kAlgorithms)
        if (name == algorithm.name)
        {
            const uint32_t i = algorithm.id;
            if (mAlgorithm != i)
            {
                if (mAlgorithm == 15 || mAlgorithm == 16 || i == 15 || i == 16 || ((mAlgorithm >= 20) != (i >= 20))) releaseData();
                mAlgorithm = i;
                mpTrace = nullptr;
            }
            return;
        }
    FALCOR_THROW("Unknown traversal algorithm '{}'", s);
}
void RayTraversalExperiment::setCellSize(float v)
{
    FALCOR_CHECK(std::isfinite(v) && v > 0, "cellSize must be finite and positive");
    if (v != mCellSize)
    {
        mCellSize = v;
        rebuild();
    }
}
void RayTraversalExperiment::setOmega(float v)
{
    FALCOR_CHECK(std::isfinite(v) && v >= 1 && v < 2, "omega must be in [1,2)");
    mOmega = v;
    mpTrace = nullptr;
}
void RayTraversalExperiment::clearWorkloadBindings(bool clearCounters, bool clearRays)
{
    mWorkloadCaptureValid=false;mWorkloadCaptureElements=0;
    mpTrace=nullptr;mTracePrograms.clear();
#if FALCOR_NATIVE_BRIXELIZER
    if(mpNative) mpNative->clearDiagnosticBindings();
#endif
    if(clearCounters) mpWorkload=nullptr;
    if(clearRays) { mExternalSecondary=false;mPrograms.erase("workload-rays");mpWorkloadRays=nullptr; }
}
void RayTraversalExperiment::setSnapOptimization(uint32_t v)
{
    FALCOR_CHECK(v <= 15, "snapOptimization must be a 4-bit mask");
    if(v == mSnapOptimization) return;
    mSnapOptimization = v;
    mpTrace = nullptr;
    mWorkloadCaptureValid = false;
}
void RayTraversalExperiment::setWorkloadDiagnostic(bool v)
{
    if(v==mWorkloadDiagnostic)return;
    mWorkloadDiagnostic=v;clearWorkloadBindings(!v,!mWorkloadDiffuse);
}
void RayTraversalExperiment::setWorkloadDiffuse(bool v)
{
    if(v==mWorkloadDiffuse)return;
    mWorkloadDiffuse=v;clearWorkloadBindings(!mWorkloadDiagnostic,!v);
}
void RayTraversalExperiment::releaseData()
{
    clearWorkloadBindings(true,true);
#if FALCOR_NATIVE_BRIXELIZER
    mpNative.reset();
#endif
    if (mpOccupancy || mpField || mpViews || mpSnapMasks)
        mRetireFrames = 4;
    mpSnapMasks = nullptr;
    mpSnapBases = nullptr;
    mSnapPayload = mSnapMetadata = mSnapScratch = 0;
    mSnapReferences = mSnapAtlasWidth = 0;
    mpOccupancy = nullptr;
    mpInstances = nullptr;
    mpHierarchy = nullptr;
    mpPacked = nullptr;
    mpVVGIMasks = nullptr;
    mVVGIMs = 0;
    mpGVDBNodes = nullptr;
    mpGVDBMasks = nullptr;
    mpGVDBChildren = nullptr;
    mpGVDBActive = nullptr;
    mGVDBBytes = 0;
    mGVDBBuildMs = 0;
    mpGodotBlocks = nullptr;
    mpGodotRegions = nullptr;
    mGodotMs = 0;
    mpViews = nullptr;
    mpBrixBricks = nullptr;
    mpBrixMiddle = nullptr;
    mpBrixTop = nullptr;
    mBrixBytes = 0;
    mBrixActive = 0;
    mBrixMs = 0;
    mpField = nullptr;
    mpGlobalSDF = nullptr; mpGlobalBDF = nullptr;
    mGlobalCorrected = mGlobalMissing = 0; mGlobalHalfError = mGlobalBuildMs = 0;
    mpSampler = nullptr;
    for (auto& b : mpRoma)
        b = nullptr;
    // Compute vars own resource references too; discard cached build/trace vars.
    mPrograms.clear();
    mTracePrograms.clear();
    mpTrace = nullptr;
    mpVisualize = nullptr;
    mpLastResult = nullptr;
    mDirty = true;
    mVoxelCount = 0;
    mRomaBytes = 0;
    mScratchFrames = 0;
}
void RayTraversalExperiment::checkAllocation(uint64_t bytes, const char* stage)
{
    FALCOR_CHECK(bytes < mMemoryLimitMiB * 1024ull * 1024, "{} exceeds memoryLimitMiB", stage);
#if defined(_WIN32) && FALCOR_HAS_D3D12
    if (mpDevice->getType() == Device::D3D12)
    {
        Microsoft::WRL::ComPtr<IDXGIFactory4> factory;
        Microsoft::WRL::ComPtr<IDXGIAdapter3> adapter;
        auto device = mpDevice->getNativeHandle().as<ID3D12Device*>();
        if (SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))) &&
            SUCCEEDED(factory->EnumAdapterByLuid(device->GetAdapterLuid(), IID_PPV_ARGS(&adapter))))
        {
            DXGI_QUERY_VIDEO_MEMORY_INFO info{};
            if (SUCCEEDED(adapter->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &info)))
            {
                mGpuBudgetBytes = info.Budget;
                mGpuUsageBytes = info.CurrentUsage;
                uint64_t available = info.Budget > info.CurrentUsage ? info.Budget - info.CurrentUsage : 0;
                FALCOR_CHECK(
                    bytes + 64ull * 1024 * 1024 < available,
                    "{} needs {:.0f} MiB, GPU budget has {:.0f} MiB free. Increase cellSize or reduce ROMA "
                    "resolution/directions.",
                    stage,
                    double(bytes) / (1024 * 1024),
                    double(available) / (1024 * 1024)
                );
            }
        }
    }
#endif
}
void RayTraversalExperiment::rebuild()
{
    releaseData();
}
ref<ComputePass> RayTraversalExperiment::program(const std::string& file, const std::string& entry, bool scene)
{
    scene = scene || file == "Build.cs.slang";
    std::string key = file + ":" + entry;
    if (!mPrograms.count(key))
    {
        ProgramDesc desc;
        if (scene)
        {
            desc.addShaderModules(mpScene->getShaderModules());
            desc.addTypeConformances(mpScene->getTypeConformances());
        }
        desc.addShaderLibrary((kShaderDir / file).string()).csEntry(entry);
        mPrograms[key] = ComputePass::create(mpDevice, desc, scene ? mpScene->getSceneDefines() : DefineList{}, true);
    }
    return mPrograms[key];
}
void RayTraversalExperiment::bindBuild(const ShaderVar& v)
{
    auto cb = v["BuildCB"];
    cb["gDims"] = mDims;
    cb["gCell"] = mCellSize;
    cb["gLo"] = mLo;
    cb["gTriangleCount"] = mTriangleCount;
    cb["gInstanceCount"] = mInstanceCount;
    bufferIfPresent(v, "gOcc", mpOccupancy);
}
void RayTraversalExperiment::bindGrid(const ShaderVar& v, uint2 dim)
{
    auto cb = v["GridCB"];
    cb["gDims"] = mDims;
    cb["gCell"] = mAlgorithm>=20 ? mGlobalCell : mCellSize;
    cb["gLo"] = mLo;
    cb["gFrameDim"] = dim;
    cb["gLevelCount"] = mLevelCount;
    cb["gRomaAngular"] = mRomaAngular;
    cb["gRomaSplit"] = mRomaSplit;
    cb["gLevelInfo"].setBlob(mLevelInfo, sizeof(mLevelInfo));
    cb["gPackedOffsets"] = mPackedOffsets;
    bufferIfPresent(v, "occupied", mpOccupancy);
    bufferIfPresent(v, "hierarchy", mpHierarchy);
    bufferIfPresent(v, "packed", mpPacked);
    bufferIfPresent(v, "vvgiMasks", mpVVGIMasks);
    auto vvgiCB = v.findMember("VVGICB");
    if (vvgiCB.isValid()) vvgiCB["gVVGILevelInfo"].setBlob(mVVGILevelInfo, sizeof(mVVGILevelInfo));
    auto godotBlocks = v.findMember("godotBlocks");
    if (godotBlocks.isValid()) godotBlocks = mpGodotBlocks;
    auto godotRegions = v.findMember("godotRegions");
    if (godotRegions.isValid()) godotRegions = mpGodotRegions;
    bufferIfPresent(v, "views", mpViews);
    bufferIfPresent(v, "atlas0", mpRoma[0]);
    bufferIfPresent(v, "atlas1", mpRoma[1]);
    bufferIfPresent(v, "atlas2", mpRoma[2]);
    bufferIfPresent(v, "brixBricks", mpBrixBricks);
    bufferIfPresent(v, "brixMiddle", mpBrixMiddle);
    bufferIfPresent(v, "brixTop", mpBrixTop);
    auto sm = v.findMember("snapMasks");
    if (sm.isValid()) sm = mpSnapMasks;
    bufferIfPresent(v, "snapBases", mpSnapBases);
    auto f = v.findMember("field");
    if (f.isValid())
        f = mpField;
    auto sampler = v.findMember("field_sampler");
    if (sampler.isValid())
        sampler = mpSampler;
}
void RayTraversalExperiment::linearDispatch(RenderContext* c, const ref<ComputePass>& p, uint64_t count)
{
    uint32_t groups = uint32_t((count + 255) / 256);
    p->execute(c, uint3(std::min(groups, 65535u) * 256, (groups + 65534) / 65535, 1));
}
double RayTraversalExperiment::measure(RenderContext* c, const std::function<void()>& f)
{
    if (!mTiming)
    {
        f();
        return 0;
    }
    auto t = GpuTimer::create(mpDevice);
    t->begin();
    f();
    t->end();
    t->resolve();
    c->submit(true);
    return t->getElapsedTime();
}
void RayTraversalExperiment::buildGlobalField(RenderContext* c)
{
    releaseData();
    FALCOR_CHECK(mGlobalResolution >= 16 && mGlobalResolution <= 256, "globalResolution must be 16..256");
    const uint64_t count = uint64_t(mGlobalResolution)*mGlobalResolution*mGlobalResolution;
    checkAllocation(count*16, "Global fields and CPU construction scratch");
    std::vector<uint4> instances; uint64_t nt=0;
    for(uint32_t i=0;i<mpScene->getGeometryInstanceCount();i++) {
        auto inst=mpScene->getGeometryInstance(i);
        FALCOR_CHECK(inst.getType()==Scene::GeometryType::TriangleMesh, "Global fields only support triangle meshes");
        uint32_t n=mpScene->getMesh(MeshID(inst.geometryID)).getTriangleCount();
        if(n){instances.push_back(uint4(i,uint32_t(nt),n,0));nt+=n;}
    }
    FALCOR_CHECK(nt>0 && nt<=20000, "Global field first implementation supports 1..20000 triangles");
    // Bounded n<=256, nt<=20000 and instance count<=nt make all products checked in uint64.
    const uint64_t gpuPeak=count*4+nt*48+uint64_t(instances.size())*16;
    // Deliberate upper planning estimate, not an exact allocator/heap measurement:
    // dual fields + float/sign scratch, readback/export, triangles, BVH and std::map topology overhead.
    const uint64_t cpuEstimate=count*10+nt*4096+uint64_t(instances.size())*64;
    FALCOR_CHECK(mMemoryLimitMiB<=std::numeric_limits<uint64_t>::max()/(1024ull*1024), "memoryLimitMiB overflow");
    FALCOR_CHECK(cpuEstimate<=mMemoryLimitMiB*1024ull*1024, "Estimated CPU global construction scratch exceeds memoryLimitMiB");
    checkAllocation(gpuPeak,"Global fields plus geometry export GPU peak");
    mTriangleCount=uint32_t(nt);mInstanceCount=uint32_t(instances.size());
    mpInstances=mpDevice->createStructuredBuffer(16,mInstanceCount,ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,instances.data());
    auto geometry=mpDevice->createStructuredBuffer(48,mTriangleCount);
    auto pass=program("ExportGlobalGeometry.cs.slang","main",true);auto v=pass->getRootVar();
    v["ExportCB"]["triangleCount"]=mTriangleCount;v["ExportCB"]["instanceCount"]=mInstanceCount;
    v["instanceList"]=mpInstances;v["geometry"]=geometry;mpScene->bindShaderDataForRaytracing(c,v["gScene"]);
    uint32_t groups=(mTriangleCount+63)/64;pass->execute(c,uint3(std::min(groups,65535u)*64,(groups+65534)/65535,1));c->uavBarrier(geometry.get());
    struct Exported {float4 a,b,c;};auto raw=geometry->getElements<Exported>();
    std::vector<GlobalBDF::Triangle> tris;tris.reserve(raw.size());
    auto cv=[](float4 p){return GlobalBDF::V{p.x,p.y,p.z};};
    for(auto&t:raw)tris.push_back({cv(t.a),cv(t.b),cv(t.c),{}});
    auto begin=std::chrono::steady_clock::now();GlobalBDF::Mesh mesh(std::move(tris));GlobalBDF::Field field(mesh,mGlobalResolution);
    mGlobalBuildMs=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
    mDims=uint3(field.n);mGlobalCell=float(field.h);mLo=float3(float(field.lo.x),float(field.lo.y),float(field.lo.z));mVoxelCount=count;
    if (!mBunnyDiagnosticDirectory.empty())
    {
        const std::filesystem::path dir(mBunnyDiagnosticDirectory);
        FALCOR_CHECK(!std::filesystem::exists(dir), "Bunny diagnostic directory must be new");
        std::filesystem::create_directories(dir);
        auto write = [&](const char* name, const void* data, size_t bytes) {
            std::ofstream f(dir/name, std::ios::binary); f.write(static_cast<const char*>(data), std::streamsize(bytes));
            FALCOR_CHECK(f.good(), "Bunny diagnostic write failed");
        };
        write("world-triangles-float4x3.bin", raw.data(), raw.size()*sizeof(Exported));
        write("cpu-upload-sdf-half.bin", field.sdf.data(), field.sdf.size()*2);
        write("cpu-upload-bdf-half.bin", field.bdf.data(), field.bdf.size()*2);
        const double grid[] = {field.lo.x,field.lo.y,field.lo.z,field.h,double(field.n)};
        write("cpu-upload-grid-f64.bin", grid, sizeof(grid));
    }
    mGlobalCorrected=field.corrected;mGlobalMissing=field.missing;mGlobalHalfError=field.maxHalfError;
    mpGlobalSDF=mpDevice->createTexture3D(field.n,field.n,field.n,ResourceFormat::R16Float,1,field.sdf.data(),ResourceBindFlags::ShaderResource);
    mpGlobalBDF=mpDevice->createTexture3D(field.n,field.n,field.n,ResourceFormat::R16Float,1,field.bdf.data(),ResourceBindFlags::ShaderResource);
    Sampler::Desc sd;sd.setFilterMode(TextureFilteringMode::Linear,TextureFilteringMode::Linear,TextureFilteringMode::Point);
    sd.setAddressingMode(TextureAddressingMode::Clamp,TextureAddressingMode::Clamp,TextureAddressingMode::Clamp);mpSampler=mpDevice->createSampler(sd);
    mDirty=false;mBuildCount++;
}
void RayTraversalExperiment::buildBase(RenderContext* c)
{
    releaseData();
    mBaseBuildCount++;
    // Rebuilds are explicit/heavy. Finish old frame fences before allocating a
    // second dense field; endFrame alone may leave deferred releases pending.
    mpDevice->wait();
    mpDevice->wait();
    auto bounds = mpScene->getSceneBounds();
    mLo = bounds.minPoint - float(mPadding) * mCellSize;
    mDims = uint3(ceil((bounds.maxPoint + float(mPadding) * mCellSize - mLo) / mCellSize)) + uint3(1);
    mVoxelCount = volume(mDims);
    FALCOR_CHECK(mVoxelCount > 0 && mVoxelCount < 0xffffffffull, "Grid exceeds 32-bit indexing; increase cellSize");
    FALCOR_CHECK((mVoxelCount + 31) / 32 * 4 < mMemoryLimitMiB * 1024ull * 1024, "Occupancy exceeds memoryLimitMiB");
    checkAllocation((mVoxelCount + 31) / 32 * 4, "Occupancy");
    std::vector<uint4> instances;
    uint64_t triangles = 0;
    for (uint32_t i = 0; i < mpScene->getGeometryInstanceCount(); i++)
    {
        auto instance = mpScene->getGeometryInstance(i);
        if (instance.getType() != Scene::GeometryType::TriangleMesh)
            continue;
        auto count = mpScene->getMesh(MeshID(instance.geometryID)).getTriangleCount();
        if (count)
        {
            instances.push_back(uint4(i, uint32_t(triangles), count, 0));
            triangles += count;
        }
    }
    FALCOR_CHECK(triangles > 0 && triangles < 0xffffffffull, "Experiment requires triangle meshes with 32-bit triangle addressing");
    mTriangleCount = uint32_t(triangles);
    mInstanceCount = uint32_t(instances.size());
    mpInstances = mpDevice->createStructuredBuffer(
        sizeof(uint4), mInstanceCount, ResourceBindFlags::ShaderResource, MemoryType::DeviceLocal, instances.data()
    );
    mpOccupancy = mpDevice->createStructuredBuffer(4, uint32_t((mVoxelCount + 31) / 32));
    auto pass = program("Build.cs.slang", "voxelize", true);
    auto v = pass->getRootVar();
    bindBuild(v);
    v["gInstances"] = mpInstances;
    mpScene->bindShaderData(v["gScene"]);
    mVoxelMs = measure(
        c,
        [&]()
        {
            c->clearUAV(mpOccupancy->getUAV().get(), uint4(0));
            pass->execute(c, uint3(std::min(mTriangleCount, 65535u) * 8, ((mTriangleCount + 65534) / 65535) * 8, 1));
            c->uavBarrier(mpOccupancy.get());
        }
    );
    mDirty = false;
    mBuildCount++;
    mFieldMs = 0;
    mStructureMs = 0;
    mBinaryMs = 0;
    mPackedMs = 0;
    mRomaMs = 0;
}
void RayTraversalExperiment::buildSDF(RenderContext* c)
{
    if (mpField)
        return;
    checkAllocation(mVoxelCount * 9, "SDF field and JFA scratch");
    uint32_t split = uint32_t((mVoxelCount + 1) / 2), second = uint32_t(mVoxelCount - split);
    ref<Buffer> seeds[2][2];
    for (auto& pair : seeds)
    {
        pair[0] = mpDevice->createStructuredBuffer(4, split);
        pair[1] = mpDevice->createStructuredBuffer(4, std::max(1u, second));
    }
    mpField = mpDevice->createTexture3D(
        mDims.x,
        mDims.y,
        mDims.z,
        ResourceFormat::R8Unorm,
        1,
        nullptr,
        ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess
    );
    auto init = program("Build.cs.slang", "initialize"), jump = program("Build.cs.slang", "jump"),
         store = program("Build.cs.slang", "store");
    for (auto p : {init, jump, store})
    {
        auto v = p->getRootVar();
        bindBuild(v);
        v["BuildCB"]["gSeedSplit"] = split;
    }
    auto vi = init->getRootVar();
    vi["gSeedOut"] = seeds[0][0];
    vi["gSeedOut1"] = seeds[0][1];
    uint32_t current = 0;
    mFieldMs = measure(
        c,
        [&]()
        {
            init->execute(c, mDims);
            c->uavBarrier(seeds[0][0].get());
            c->uavBarrier(seeds[0][1].get());
            uint32_t step = 1;
            while (step < std::max({mDims.x, mDims.y, mDims.z}))
                step *= 2;
            std::vector<uint32_t> steps;
            for (step /= 2; step; step /= 2)
                steps.push_back(step);
            steps.push_back(1);
            for (auto s : steps)
            {
                auto v = jump->getRootVar();
                v["BuildCB"]["gStep"] = s;
                v["gSeedIn"] = seeds[current][0];
                v["gSeedIn1"] = seeds[current][1];
                v["gSeedOut"] = seeds[1 - current][0];
                v["gSeedOut1"] = seeds[1 - current][1];
                jump->execute(c, mDims);
                current = 1 - current;
                c->uavBarrier(seeds[current][0].get());
                c->uavBarrier(seeds[current][1].get());
            }
            auto v = store->getRootVar();
            v["gSeedIn"] = seeds[current][0];
            v["gSeedIn1"] = seeds[current][1];
            v["gField"] = mpField;
            store->execute(c, mDims);
        }
    );
    for (auto p : {init, jump, store})
        for (const char* name : {"gSeedIn", "gSeedIn1", "gSeedOut", "gSeedOut1"})
            bufferIfPresent(p->getRootVar(), name, nullptr);
    // GFX may retain specialized root shader objects containing old bindings.
    // Drop the whole scratch dispatch vars, not just their current buffer fields.
    mPrograms.erase("Build.cs.slang:initialize");
    mPrograms.erase("Build.cs.slang:jump");
    mPrograms.erase("Build.cs.slang:store");
    Sampler::Desc desc;
    desc.setFilterMode(TextureFilteringMode::Linear, TextureFilteringMode::Linear, TextureFilteringMode::Point);
    desc.setAddressingMode(TextureAddressingMode::Clamp, TextureAddressingMode::Clamp, TextureAddressingMode::Clamp);
    mpSampler = mpDevice->createSampler(desc);
    mScratchFrames = 4;
}
void RayTraversalExperiment::buildBinary(RenderContext* c)
{
    if (mpHierarchy)
        return;
    uint3 shape = mDims;
    uint32_t offset = 0;
    mLevelCount = 0;
    do
    {
        shape = divided(shape, 2);
        mLevelInfo[mLevelCount++] = uint4(shape, offset);
        offset += uint32_t(volume(shape));
    } while (mLevelCount < 6 && any(shape > uint3(1)));
    checkAllocation(uint64_t(offset) * 4, "HDDA hierarchy");
    mpHierarchy = mpDevice->createStructuredBuffer(4, offset);
    auto p = program("Build.cs.slang", "reduceBinary");
    auto v = p->getRootVar();
    bindBuild(v);
    v["gTree"] = mpHierarchy;
    mStructureMs = measure(
        c,
        [&]()
        {
            uint3 previous = mDims;
            uint32_t src = 0;
            for (uint32_t l = 0; l < mLevelCount; l++)
            {
                uint4 info = mLevelInfo[l];
                auto cb = v["BuildCB"];
                cb["gSourceShape"] = previous;
                cb["gDestinationShape"] = uint3(info.x, info.y, info.z);
                cb["gSourceOffset"] = src;
                cb["gDestinationOffset"] = info.w;
                cb["gSourceEdge"] = l ? 2u : 1u;
                linearDispatch(c, p, volume(uint3(info.x, info.y, info.z)));
                c->uavBarrier(mpHierarchy.get());
                previous = uint3(info.x, info.y, info.z);
                src = info.w;
            }
        }
    );
    mBinaryMs = mStructureMs;
}
void RayTraversalExperiment::bindGVDBSource(const ShaderVar& v)
{
    auto cb = v["GVDBSourceCB"];
    cb["gGVDBDims"] = mDims;
    cb["gGVDBTopLevel"] = mGVDBTopLevel;
    cb["gGVDBEpsilon"] = .001f;
    cb["gGVDBWatchdogLimit"] = 1u << 20;
    cb["gGVDBLevelInfo"].setBlob(mGVDBLevelInfo, sizeof(mGVDBLevelInfo));
    bufferIfPresent(v, "gOcc", mpOccupancy);
    bufferIfPresent(v, "gGVDBNodes", mpGVDBNodes);
    bufferIfPresent(v, "gGVDBMasks", mpGVDBMasks);
    bufferIfPresent(v, "gGVDBChildren", mpGVDBChildren);
    bufferIfPresent(v, "gGVDBActive", mpGVDBActive);
}
void RayTraversalExperiment::buildGVDBSource(RenderContext* c)
{
    if (mpGVDBNodes) return;
    uint64_t count = 0, leafCount = 0;
    uint32_t span = 8;
    for (uint32_t level = 0; level < 5; ++level)
    {
        uint3 shape = divided(mDims, span);
        FALCOR_CHECK(count + volume(shape) < (1ull << 31), "GVDB source node index overflow");
        mGVDBLevelInfo[level] = uint4(shape, uint32_t(count));
        count += volume(shape);
        if (level == 0) leafCount = count;
        if (level >= 1 && all(shape == uint3(1))) { mGVDBTopLevel = level; break; }
        FALCOR_CHECK(level < 4, "GVDB source exceeds upstream MAXLEV=5");
        span *= 8;
    }
    const uint64_t children = (count - leafCount) * 512;
    FALCOR_CHECK(count * 16 < (1ull << 32) && children < (1ull << 31), "GVDB source buffer index overflow");
    mGVDBBytes = count * (16 + 16 * 4 + 4) + children * 4;
    checkAllocation(mGVDBBytes, "GVDB source node pool");
    mpGVDBNodes = mpDevice->createStructuredBuffer(16, uint32_t(count));
    mpGVDBMasks = mpDevice->createStructuredBuffer(4, uint32_t(count * 16));
    mpGVDBChildren = mpDevice->createStructuredBuffer(4, uint32_t(children));
    mpGVDBActive = mpDevice->createStructuredBuffer(4, uint32_t(count));
    auto leaf = program("BuildGVDBSource.cs.slang", "buildGVDBLeaves");
    auto internal = program("BuildGVDBSource.cs.slang", "buildGVDBInternal");
    mGVDBBuildMs = measure(c, [&]() {
        for (uint32_t level = 0; level <= mGVDBTopLevel; ++level)
        {
            auto pass = level == 0 ? leaf : internal;
            auto v = pass->getRootVar();
            bindGVDBSource(v);
            v["GVDBSourceCB"]["gGVDBBuildLevel"] = level;
            const uint4 info = mGVDBLevelInfo[level];
            const uint64_t nodes = volume(uint3(info.x, info.y, info.z));
            FALCOR_CHECK(nodes <= 65535ull * 64, "GVDB source builder exceeds 1D dispatch capacity");
            pass->execute(c, uint3(uint32_t(nodes), 1, 1));
            c->uavBarrier(mpGVDBNodes.get());
            c->uavBarrier(mpGVDBMasks.get());
            c->uavBarrier(mpGVDBChildren.get());
            c->uavBarrier(mpGVDBActive.get());
        }
    });
}
void RayTraversalExperiment::buildVVGI(RenderContext* c)
{
    if (mpVVGIMasks) return;
    uint64_t words = 0;
    for (uint32_t level = 0, edge = 4; level < 4; ++level, edge *= 4)
    {
        uint3 shape = divided(mDims, edge);
        FALCOR_CHECK(words + volume(shape) * 2 < (1ull << 31), "VVGI mask address overflow");
        mVVGILevelInfo[level] = uint4(shape, uint32_t(words));
        words += volume(shape) * 2;
    }
    checkAllocation(words * 4, "VVGI four-level masks");
    mpVVGIMasks = mpDevice->createStructuredBuffer(4, uint32_t(words));
    auto pass = program("BuildVVGI.cs.slang", "buildVVGIMasks");
    auto v = pass->getRootVar();
    v["gOcc"] = mpOccupancy;
    v["gMasks"] = mpVVGIMasks;
    mVVGIMs = measure(c, [&]() {
        for (uint32_t level = 0; level < 4; ++level)
        {
            auto cb = v["VVGIBuildCB"];
            const auto info = mVVGILevelInfo[level];
            cb["gDims"] = mDims;
            cb["gBuildLevel"] = level;
            cb["gGroupShape"] = uint3(info.x, info.y, info.z);
            cb["gDestinationOffset"] = info.w;
            const auto source = mVVGILevelInfo[level ? level - 1 : 0];
            cb["gSourceShape"] = uint3(source.x, source.y, source.z);
            cb["gSourceOffset"] = source.w;
            linearDispatch(c, pass, volume(uint3(info.x, info.y, info.z)));
            c->uavBarrier(mpVVGIMasks.get());
        }
    });
    mStructureMs = mVVGIMs;
}
void RayTraversalExperiment::buildPacked(RenderContext* c)
{
    if (mpPacked)
        return;
    uint32_t offset = uint32_t(volume(divided(mDims, 4))) * 2;
    for (uint32_t l = 0, edge = 8; l < 4; l++, edge *= 2)
    {
        mPackedOffsets[l] = offset;
        offset += uint32_t((volume(divided(mDims, edge)) + 31) / 32);
    }
    checkAllocation(uint64_t(offset) * 4, "Packed HDDA hierarchy");
    mpPacked = mpDevice->createStructuredBuffer(4, offset);
    auto leaf = program("Build.cs.slang", "packLeaves"), reduce = program("Build.cs.slang", "reducePacked");
    for (auto p : {leaf, reduce})
    {
        auto v = p->getRootVar();
        bindBuild(v);
        v["gTree"] = mpPacked;
    }
    mStructureMs = measure(
        c,
        [&]()
        {
            auto v = leaf->getRootVar();
            v["BuildCB"]["gDestinationShape"] = divided(mDims, 4);
            linearDispatch(c, leaf, volume(divided(mDims, 4)));
            c->uavBarrier(mpPacked.get());
            for (uint32_t l = 0, edge = 8; l < 4; l++, edge *= 2)
            {
                v = reduce->getRootVar();
                auto cb = v["BuildCB"];
                cb["gSourceShape"] = divided(mDims, edge / 2);
                cb["gDestinationShape"] = divided(mDims, edge);
                cb["gSourceEdge"] = edge / 2;
                cb["gSourceOffset"] = l ? mPackedOffsets[l - 1] : 0;
                cb["gDestinationOffset"] = mPackedOffsets[l];
                linearDispatch(c, reduce, (volume(divided(mDims, edge)) + 31) / 32);
                c->uavBarrier(mpPacked.get());
            }
        }
    );
    mPackedMs = mStructureMs;
}
void RayTraversalExperiment::buildGodotPacked(RenderContext* c)
{
    if (mpGodotBlocks) return;
    FALCOR_CHECK(all(mDims < uint3(1u << 20)), "Godot 10-bit positions exceed signed integer range");
    uint3 blocks = divided(mDims, 4), regions = divided(mDims, 8);
    checkAllocation(volume(blocks) * 8 + volume(regions), "Godot block/region textures");
    mpGodotBlocks = mpDevice->createTexture3D(blocks.x, blocks.y, blocks.z, ResourceFormat::RG32Uint, 1, nullptr,
        ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
    mpGodotRegions = mpDevice->createTexture3D(regions.x, regions.y, regions.z, ResourceFormat::R8Uint, 1, nullptr,
        ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
    auto leaf = program("BuildGodot.cs.slang", "packGodotBlocks");
    auto reduce = program("BuildGodot.cs.slang", "reduceGodotRegions");
    for (auto p : {leaf, reduce})
    {
        auto v = p->getRootVar();
        v["BuildGodotCB"]["gDims"] = mDims;
        v["BuildGodotCB"]["gPattern"] = 0u;
        bufferIfPresent(v, "gOcc", mpOccupancy);
        auto b = v.findMember("gGodotBlocks"); if (b.isValid()) b = mpGodotBlocks;
        auto r = v.findMember("gGodotRegions"); if (r.isValid()) r = mpGodotRegions;
    }
    mGodotMs = measure(c, [&]() {
        leaf->execute(c, blocks);
        c->uavBarrier(mpGodotBlocks.get());
        reduce->execute(c, regions);
    });
}
void RayTraversalExperiment::buildROMA(RenderContext* c)
{
    if (mpViews)
        return;
    struct Record
    {
        float4 right, up, forward, lo;
        uint4 shape;
    };
    static_assert(sizeof(Record) == 80);
    std::vector<Record> records;
    uint64_t offset = 0;
    mRomaMaxWords = 0;
    for (uint32_t i = 0; i < mRomaAngular * mRomaAngular; i++)
    {
        const float* data = mRomaAngular == 4 ? kRoma4[i] : kRoma8[i];
        Record r{};
        r.right = float4(data[0], data[1], data[2], 1);
        r.up = float4(data[3], data[4], data[5], 1);
        r.forward = float4(data[6], data[7], data[8], 1);
        const float3 basis[3] = {
            float3(r.right.x, r.right.y, r.right.z), float3(r.up.x, r.up.y, r.up.z), float3(r.forward.x, r.forward.y, r.forward.z)
        };
        uint3 shape;
        for (uint32_t axis = 0; axis < 3; axis++)
        {
            double extent = 0;
            for (uint32_t a = 0; a < 3; a++)
                extent += std::abs(double(basis[axis][a])) * double(mDims[a]) * .5;
            r.lo[axis] = float(std::floor(-extent)) - 1;
            shape[axis] = uint32_t(std::ceil(extent) - double(r.lo[axis]) + 1);
        }
        if (mRomaResolution)
        {
            r.right.w = float(shape.x) / mRomaResolution;
            r.up.w = float(shape.y) / mRomaResolution;
            r.forward.w = float(shape.z) / mRomaResolution;
            shape = uint3(mRomaResolution);
        }
        uint64_t words = uint64_t(shape.x) * shape.y * ((shape.z + 31) / 32);
        FALCOR_CHECK(offset + words < 0xffffffffull, "ROMA exceeds 32-bit addressing");
        r.shape = uint4(shape, uint32_t(offset));
        records.push_back(r);
        offset += words;
        mRomaMaxWords = std::max(mRomaMaxWords, uint32_t(words));
    }
    mRomaBytes = offset * 4 + records.size() * sizeof(Record);
    FALCOR_CHECK(mRomaBytes < mMemoryLimitMiB * 1024ull * 1024, "ROMA exceeds memoryLimitMiB; increase cellSize or set romaResolution");
    checkAllocation(mRomaBytes, "ROMA atlas");
    mRomaSplit = uint32_t(std::min(offset, 536870880ull));
    FALCOR_CHECK(offset <= uint64_t(mRomaSplit) * 3, "ROMA exceeds three 2GiB buffers");
    for (uint32_t i = 0; i < 3; i++)
    {
        uint64_t start = uint64_t(i) * mRomaSplit;
        uint32_t count = offset > start ? uint32_t(std::min(uint64_t(mRomaSplit), offset - start)) : 1;
        mpRoma[i] = mpDevice->createStructuredBuffer(4, count);
    }
    mpViews = mpDevice->createStructuredBuffer(
        sizeof(Record), uint32_t(records.size()), ResourceBindFlags::ShaderResource, MemoryType::DeviceLocal, records.data()
    );
    auto p = program("BuildROMA.cs.slang", "main");
    auto v = p->getRootVar();
    v["RomaCB"]["gDims"] = mDims;
    v["RomaCB"]["gSplit"] = mRomaSplit;
    v["occupied"] = mpOccupancy;
    v["views"] = mpViews;
    v["atlas0"] = mpRoma[0];
    v["atlas1"] = mpRoma[1];
    v["atlas2"] = mpRoma[2];
    uint32_t groups = (mRomaMaxWords + 255) / 256;
    mStructureMs =
        measure(c, [&]() { p->execute(c, uint3(std::min(groups, 65535u) * 256, (groups + 65534) / 65535, uint32_t(records.size()))); });
    mRomaMs = mStructureMs;
}
void RayTraversalExperiment::buildBrickRoma(RenderContext* c)
{
    releaseData(); mpDevice->wait(); mpDevice->wait();
    auto bounds = mpScene->getSceneBounds();
    mLo = bounds.minPoint - float(mPadding) * mCellSize;
    uint3 bd = uint3(ceil((bounds.maxPoint + float(mPadding) * mCellSize - mLo) / (7.f*mCellSize)));
    bd = max(bd, uint3(1)); mDims = bd*7u+uint3(1);
    FALCOR_CHECK(volume(bd)<0xffffffffull, "Snap brick grid exceeds indexing");
    std::vector<uint4> list; uint64_t nt=0;
    for(uint32_t i=0;i<mpScene->getGeometryInstanceCount();i++) {
        auto inst=mpScene->getGeometryInstance(i); if(inst.getType()!=Scene::GeometryType::TriangleMesh) continue;
        uint32_t n=mpScene->getMesh(MeshID(inst.geometryID)).getTriangleCount();
        if(n){list.push_back(uint4(i,uint32_t(nt),n,0));nt+=n;}
    }
    FALCOR_CHECK(nt>0 && nt<0xffffffffull, "Snap requires 32-bit triangle geometry");
    mTriangleCount=uint32_t(nt);mInstanceCount=uint32_t(list.size());
    uint32_t capacity=uint32_t(std::min<uint64_t>(33554432, std::max<uint64_t>(1024,nt*16)));
    uint3 md=divided(bd,4),td=divided(bd,16);
    mSnapMetadata=volume(bd)*8+volume(md)*4+volume(td)*32+16*48;
    mSnapScratch=nt*48+volume(bd)*4+uint64_t(capacity)*8+list.size()*16+12;
    checkAllocation(mSnapMetadata+mSnapScratch,"Snap bins and geometry");
    auto geom=mpDevice->createStructuredBuffer(48,mTriangleCount), heads=mpDevice->createStructuredBuffer(4,uint32_t(volume(bd))), refs=mpDevice->createStructuredBuffer(8,capacity), counter=mpDevice->createStructuredBuffer(4,3);
    mpInstances=mpDevice->createStructuredBuffer(16,mInstanceCount,ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,list.data());
    mpBrixBricks=mpDevice->createStructuredBuffer(8,uint32_t(volume(bd)));mpBrixMiddle=mpDevice->createStructuredBuffer(4,uint32_t(volume(md)));mpBrixTop=mpDevice->createStructuredBuffer(32,uint32_t(volume(td)));
    struct Basis{float4 right,up,forward;}; std::vector<Basis> bases;
    for(uint32_t i=0;i<16;i++){const float* p=kRoma4[i];Basis b{float4(p[0],p[1],p[2],0),float4(p[3],p[4],p[5],0),float4(p[6],p[7],p[8],0)};
        for(auto v:{&b.right,&b.up,&b.forward})v->w=std::abs(v->x)+std::abs(v->y)+std::abs(v->z);
        bases.push_back(b);}
    mpSnapBases=mpDevice->createStructuredBuffer(48,16,ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,bases.data());
    auto setup=[&](ref<ComputePass> pass){auto v=pass->getRootVar();auto cb=v["SnapCB"];cb["dims"]=mDims;cb["cell"]=mCellSize;cb["lo"]=mLo;cb["triangles"]=mTriangleCount;cb["instances"]=mInstanceCount;cb["capacity"]=capacity;cb["atlasWidth"]=mSnapAtlasWidth;cb["active"]=mBrixActive;
        bufferIfPresent(v,"instanceList",mpInstances);bufferIfPresent(v,"geometry",geom);bufferIfPresent(v,"heads",heads);bufferIfPresent(v,"references",refs);bufferIfPresent(v,"counters",counter);bufferIfPresent(v,"bricks",mpBrixBricks);bufferIfPresent(v,"bases",mpSnapBases);
        auto a=v.findMember("masks");if(a.isValid())a=mpSnapMasks;};
    auto bin=program("BuildBrickRoma.cs.slang","bin",true), compact=program("BuildBrickRoma.cs.slang","compact",true);setup(bin);setup(compact);mpScene->bindShaderData(bin->getRootVar()["gScene"]);
    mVoxelMs=measure(c,[&](){c->clearUAV(heads->getUAV().get(),uint4(0xffffffffu));c->clearUAV(counter->getUAV().get(),uint4(0));uint32_t groups=(mTriangleCount+63)/64;bin->execute(c,uint3(std::min(groups,65535u)*64,(groups+65534)/65535,1));c->uavBarrier(heads.get());linearDispatch(c,compact,volume(bd));});
    auto counts=counter->getElements<uint32_t>();FALCOR_CHECK(counts[1]==0,"Snap triangle reference pool overflow ({} / {})",counts[0],capacity);mSnapReferences=counts[0];mBrixActive=counts[2];
    mSnapAtlasWidth=8192;uint64_t tiles=uint64_t(std::max(1u,mBrixActive))*16;uint32_t height=uint32_t((tiles+1023)/1024)*8;
    FALCOR_CHECK(height<=16384,"Snap atlas exceeds 2D texture limit");mSnapPayload=uint64_t(mSnapAtlasWidth)*height;
    checkAllocation(mSnapMetadata+mSnapScratch+mSnapPayload,"Snap atlas and peak build");
    mpSnapMasks=mpDevice->createTexture2D(mSnapAtlasWidth,height,ResourceFormat::R8Uint,1,1,nullptr,ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess);
    auto fill=program("BuildBrickRoma.cs.slang","fill",true);setup(fill);
    auto middle=program("BuildBrickRomaHierarchy.cs.slang","build_middle"),top=program("BuildBrickRomaHierarchy.cs.slang","build_top");
    for(auto p:{middle,top}){auto v=p->getRootVar();v["BrickRomaHierarchyCB"]["gDims"]=mDims;bufferIfPresent(v,"bricks",mpBrixBricks);bufferIfPresent(v,"middle",mpBrixMiddle);bufferIfPresent(v,"top",mpBrixTop);}
    mBrixMs=measure(c,[&](){uint32_t n=uint32_t(volume(bd));fill->execute(c,uint3(std::min(n,65535u)*8,((n+65534)/65535)*8,16));middle->execute(c,md);top->execute(c,td);});
    mBrixBytes=mSnapPayload+mSnapMetadata;mFieldMs=0;mDirty=false;mBuildCount++;
    // Drop all build vars, which otherwise retain the large bin/reference scratch.
    mPrograms.clear();mpInstances=nullptr;mScratchFrames=4;
}

void RayTraversalExperiment::execute(RenderContext* c, const RenderData& data)
{
    mWorkloadCaptureValid=false;
    if (!mEnabled)
        return;
    if (!mpScene)
    {
        mStatus = "No scene";
        return;
    }
    if (mRetireFrames)
    {
        mRetireFrames--;
        mStatus = "Retiring previous experiment resources";
        return;
    }
    if (mScratchFrames)
        mScratchFrames--;
    auto updates = mpScene->getUpdates();
    if (is_set(updates, IScene::UpdateFlags::GeometryChanged) || is_set(updates, IScene::UpdateFlags::GeometryMoved) ||
        is_set(updates, IScene::UpdateFlags::MeshesChanged))
        mDirty = true;
    if (is_set(updates, IScene::UpdateFlags::RecompileNeeded))
    {
        releaseData();
        mDirty = true;
    }
    if (mAlgorithm != 15 && mDirty && (mpOccupancy || mpSnapMasks || mpGlobalBDF))
    {
        releaseData();
        mStatus = "Retiring outdated scene grid";
        return;
    }
    try
    {
        auto result = data.getTexture("result"), color = data.getTexture("color");
        if (!result)
            return;
        uint2 dim(result->getWidth(), result->getHeight());
        // Structure creation calls releaseData(); do it before allocating diagnostic resources.
#if FALCOR_NATIVE_BRIXELIZER
        if(mAlgorithm==15 && !mpNative) { releaseData();mNativeConfig.brickSize=mCellSize*7.f;mpNative=std::make_shared<NativeBrixelizer>(mpDevice,mNativeConfig); }
#endif
        if(mAlgorithm==16 && mDirty) buildBrickRoma(c);
        if(mAlgorithm>=20 && mDirty) buildGlobalField(c);
        mWorkloadCaptureValid=false;
        const uint64_t pixels=uint64_t(dim.x)*dim.y;
        if(mExternalSecondary) {
            FALCOR_CHECK(mWorkloadDiffuse && pixels>0 && pixels<=uint64_t(0xffffffffu)/3 &&
                mpWorkloadRays && mpWorkloadRays->getElementCount()==pixels*3,
                "External secondary ray dimensions changed: reload the fixture for the current output dimensions");
        }
        if(mWorkloadDiagnostic) {
            FALCOR_CHECK(mAlgorithm==15 || mAlgorithm==16,"Workload diagnostics only support native and Snap16");
            FALCOR_CHECK(pixels>0 && pixels<=uint64_t(0xffffffffu)/24,"Workload counter dimensions overflow");
            uint32_t n=uint32_t(pixels*24);
            if(!mpWorkload || mpWorkload->getElementCount()!=n) mpWorkload=mpDevice->createStructuredBuffer(4,n);
        }
        if(mWorkloadDiffuse && !mExternalSecondary) {
            FALCOR_CHECK((mAlgorithm==15 || mAlgorithm==16) && pixels>0 && pixels<=uint64_t(0xffffffffu)/2,"Invalid diffuse workload dimensions or algorithm");
            uint32_t n=uint32_t(pixels*2);
            if(!mpWorkloadRays || mpWorkloadRays->getElementCount()!=n) mpWorkloadRays=mpDevice->createStructuredBuffer(16,n);
            ProgramDesc desc;desc.addShaderModules(mpScene->getShaderModules());desc.addTypeConformances(mpScene->getTypeConformances());
            desc.addShaderLibrary((kShaderDir/"WorkloadRays.cs.slang").string()).csEntry("main");
            auto key=std::string("workload-rays");
            if(!mPrograms.count(key)) mPrograms[key]=ComputePass::create(mpDevice,desc,mpScene->getSceneDefines(),true);
            auto pass=mPrograms[key];auto v=pass->getRootVar();v["RayCB"]["cameraData"].setBlob(mpScene->getCamera()->getData());v["RayCB"]["frameDim"]=dim;v["rays"]=mpWorkloadRays;
            mpScene->bindShaderDataForRaytracing(c,v["gScene"]);pass->execute(c,uint3(dim,1));c->uavBarrier(mpWorkloadRays.get());
        }
        if (mAlgorithm == 15)
        {
#if FALCOR_NATIVE_BRIXELIZER
            mNativeUpdateMs = mNativeFreeze ? 0 : measure(c, [&]() { mpNative->update(c, mpScene); });
            mTraceMs = measure(c, [&]() {
                if(mWorkloadDiagnostic || mWorkloadDiffuse) mpNative->traceDiagnostic(c,mpScene,result,mWorkloadDiagnostic?6:0,mpWorkload,mpWorkloadRays,mWorkloadDiffuse,mExternalSecondary);
                else if(mNativeDiagnostic < 0) mpNative->trace(c, mpScene, result);
                else mpNative->traceDiagnostic(c, mpScene, result, uint32_t(mNativeDiagnostic));
            });
            mTraceCount++; mpLastResult = result; mDirty = false;
#else
            FALCOR_THROW("Rebuild with --native-sdk to enable native Brixelizer");
#endif
        }
        else
        {
        if (mAlgorithm != 8 && mAlgorithm != 16 && mDirty)
        {
            buildBase(c);
            // The base dispatch replaces the previous heavy compute root.
            // Retire that binding before allocating another dense JFA field.
            mRetireFrames = 4;
            mStatus = "Retiring old bindings after base voxelization";
            return;
        }
        if (mAlgorithm <= 1)
            buildSDF(c);
        else if (mAlgorithm == 3)
            buildBinary(c);
        else if (mAlgorithm == 19)
            buildGVDBSource(c);
        else if (mAlgorithm == 4 && !mPackedFull)
            buildGodotPacked(c);
        else if (mAlgorithm == 17)
            buildVVGI(c);
        else if (mAlgorithm == 4 || mAlgorithm == 5 || mAlgorithm == 18)
            buildPacked(c);
        else if (mAlgorithm == 6 || mAlgorithm == 7)
        {
            if (!mpViews && mScratchFrames)
            {
                mStatus = "Retiring JFA scratch before ROMA allocation";
                return;
            }
            buildROMA(c);
        }
        if (!mpTrace)
        {
            const std::string key = std::to_string(mAlgorithm) + ":" + std::to_string(mOmega) + ":" + std::to_string(mPackedFull) + ":" +
                                    std::to_string(mAnyHit) + ":snap=" + std::to_string(mSnapOptimization) +
                                    (mAlgorithm>=20 ? ":globalInterval="+std::to_string(mGlobalIntervalFix)+":globalManual="+std::to_string(mGlobalManualInterpolation) : "");
            if (mTracePrograms.count(key))
                mpTrace = mTracePrograms[key];
            else
            {
                ProgramDesc desc;
                if (mAlgorithm == 8)
                {
                    desc.addShaderModules(mpScene->getShaderModules());
                    desc.addTypeConformances(mpScene->getTypeConformances());
                }
                desc.addShaderLibrary((kShaderDir / "Trace.cs.slang").string()).csEntry("main");
                DefineList defs;
                if (mAlgorithm == 8)
                    defs.add(mpScene->getSceneDefines());
                if (mSnapValidation) defs.add("SNAP_VALIDATE", "1");
                defs.add("SNAP_OPTIMIZATION", std::to_string(mSnapOptimization));
                if (mWorkloadDiagnostic) defs.add("WORKLOAD_DIAGNOSTIC", "1");
                defs.add("SNAP_ATLAS_WIDTH", std::to_string(mSnapAtlasWidth));
                defs.add("ALGORITHM", std::to_string(mAlgorithm));
                defs.add("SDF_OMEGA", std::to_string(mOmega));
                defs.add("PACKED_FULL_LEVELS", mPackedFull ? "true" : "false");
                defs.add("ROMA_ANY_HIT", mAnyHit ? "true" : "false");
                if(mAlgorithm>=20){
                    defs.add("GLOBAL_INTERVAL_FIX",mGlobalIntervalFix?"1":"0");
                    defs.add("GLOBAL_MANUAL_INTERPOLATION",mGlobalManualInterpolation?"1":"0");
                }
                mpTrace = ComputePass::create(mpDevice, desc, defs, true);
                mTracePrograms[key] = mpTrace;
            }
        }
        auto v = mpTrace->getRootVar();
        if(mAlgorithm>=20) mpField=mAlgorithm==20?mpGlobalBDF:mpGlobalSDF;
        bindGrid(v, dim);
        if(mAlgorithm>=20) v["GlobalFieldCB"]["globalStrict"]=mGlobalStrict?1u:0u;
        if (mAlgorithm == 19) bindGVDBSource(v);
        v["CameraCB"]["gCameraData"].setBlob(mpScene->getCamera()->getData());
        v["gResult"] = result;
        if(mWorkloadDiagnostic) v["gWorkload"]=mpWorkload;
        v["WorkloadRayCB"]["gWorkloadDiffuse"]=mWorkloadDiffuse?1u:0u;
        v["WorkloadRayCB"]["gExternalSecondary"]=mExternalSecondary?1u:0u;
        v["gWorkloadRays"]=mpWorkloadRays;
        if (mAlgorithm == 8)
            mpScene->bindShaderDataForRaytracing(c, v["gScene"]);
        mTraceMs = measure(c, [&]() { mpTrace->execute(c, uint3(dim, 1)); });
        mTraceCount++;
        mpLastResult = result;
        }
        mVisualizeMs = 0;
        if (color && !mSkipVisualization)
        {
            if (!mpVisualize)
                mpVisualize = program("Visualize.cs.slang", "main");
            auto vis = mpVisualize->getRootVar();
            vis["DisplayCB"]["gFrameDim"] = dim;
            vis["DisplayCB"]["gDisplay"] = mDisplay;
            vis["DisplayCB"]["gAlgorithm"] = mAlgorithm;
            vis["DisplayCB"]["gDepthScale"] = mDepthScale;
            vis["gResult"] = result;
            vis["gColor"] = color;
            mVisualizeMs = measure(c, [&]() { mpVisualize->execute(c, uint3(dim, 1)); });
        }
        mTotalMs = mTraceMs + mVisualizeMs;
#if FALCOR_NATIVE_BRIXELIZER
        if (mAlgorithm == 15) mTotalMs += mNativeUpdateMs;
#endif
        mStatus = "Ready";
        if(mWorkloadDiagnostic) { mWorkloadCaptureElements=pixels*24;mWorkloadCaptureValid=true; }
    }
    catch (const std::exception& e)
    {
        logError("RayTraversalExperiment: {}", e.what());
        mStatus = std::string(e.what()).substr(0, std::string(e.what()).find('\n'));
        releaseData();
        mEnabled = false;
        // Fail closed; no scene or upstream resources have been modified.
    }
}
Properties RayTraversalExperiment::getStatistics() const
{
    Properties p = getProperties();
    p["status"] = mStatus;
    p["workloadCaptureValid"]=mWorkloadCaptureValid;
    p["workloadCounterElements"]=mpWorkload?uint64_t(mpWorkload->getElementCount()):0ull;
    p["workloadRayElements"]=mpWorkloadRays?uint64_t(mpWorkloadRays->getElementCount()):0ull;
    p["workloadTraceCachedPasses"]=uint32_t(mTracePrograms.size());
    p["workloadRayGeneratorCached"]=mPrograms.count("workload-rays")!=0;
    p["dimensions"] = mDims;
    p["fieldLo"] = mLo;
    p["globalActualCell"] = mGlobalCell;
    p["globalCorrectedNodes"] = mGlobalCorrected;
    p["globalMissingBackfaces"] = mGlobalMissing;
    p["globalMaxHalfError"] = mGlobalHalfError;
    p["globalCpuBuildMs"] = mGlobalBuildMs;
    p["globalFieldBytes"] = mpGlobalBDF ? mVoxelCount*4 : 0ull;
    p["triangles"] = mTriangleCount;
    double structure = mAlgorithm == 3
                           ? mBinaryMs
                           : ((mAlgorithm == 4 && !mPackedFull) ? mGodotMs :
                              (mAlgorithm == 17 ? mVVGIMs : ((mAlgorithm == 4 || mAlgorithm == 5 || mAlgorithm == 18) ? mPackedMs : ((mAlgorithm == 6 || mAlgorithm == 7) ? mRomaMs : 0.))));
    if (mAlgorithm == 16)
        structure = mBrixMs;
#if FALCOR_NATIVE_BRIXELIZER
    p["nativeUpdateMs"] = mNativeUpdateMs;
    if (mpNative) p["native"] = mpNative->statistics();
#endif
    if (mAlgorithm == 19) structure = mGVDBBuildMs;
    p["gvdbSourceBuildMs"] = mGVDBBuildMs;
    p["gvdbSourceBytes"] = mGVDBBytes;
    p["gvdbSourceTopLevel"] = mGVDBTopLevel;
    p["brixelizerBuildMs"] = mBrixMs;
    p["brixelizerBytes"] = mBrixBytes;
    p["brixelizerActiveBricks"] = mBrixActive;
    p["voxelizationMs"] = mVoxelMs;
    p["jfaAndEncodingMs"] = mFieldMs;
    p["structureMs"] = structure;
    p["traceMs"] = mTraceMs;
    p["visualizeMs"] = mVisualizeMs;
    p["steadyPassMs"] = mTotalMs;
    p["prepareGpuMs"] =
        mAlgorithm == 8 ? 0. : (mVoxelMs + (mAlgorithm <= 1 ? mFieldMs : structure));
    if (mAlgorithm == 16) p["prepareGpuMs"] = mVoxelMs + structure;
#if FALCOR_NATIVE_BRIXELIZER
    if (mAlgorithm == 15) p["prepareGpuMs"] = mNativeUpdateMs;
#endif
    p["buildCount"] = mBuildCount;
    p["traceCount"] = mTraceCount;
    p["romaBytes"] = mRomaBytes;
    p["hasOccupancy"] = bool(mpOccupancy);
    p["hasDenseSdf"] = bool(mpField);
    p["baseBuildCount"] = mBaseBuildCount;
    p["snapPayloadAllocatedBytes"] = mSnapPayload;
    p["snapMetadataBytes"] = mSnapMetadata;
    p["snapBuildScratchBytes"] = mSnapScratch;
    p["snapReferences"] = mSnapReferences;
    p["snapAtlasWidth"] = mSnapAtlasWidth;
    p["snapAtlasFormat"] = std::string("R8Uint");
    p["gpuBudgetMiB"] = double(mGpuBudgetBytes) / (1024 * 1024);
    p["gpuUsageBeforeAllocationMiB"] = double(mGpuUsageBytes) / (1024 * 1024);
    return p;
}
void RayTraversalExperiment::generateSecondaryFixture(const std::string& directory,uint32_t seed,float offset)
{
    FALCOR_CHECK(mpScene && mpLastResult && offset>=0 && offset<=.3f,"Invalid fixture request");
    auto dim=uint2(mpLastResult->getWidth(),mpLastResult->getHeight());uint64_t pixels=uint64_t(dim.x)*dim.y;
    FALCOR_CHECK(pixels<=0xffffffffu/16,"Fixture dimensions overflow");
    auto fixture=mpDevice->createStructuredBuffer(16,uint32_t(pixels*16));auto rays=mpDevice->createStructuredBuffer(16,uint32_t(pixels*3));
    ProgramDesc d;d.addShaderModules(mpScene->getShaderModules());d.addTypeConformances(mpScene->getTypeConformances());d.addShaderLibrary((kShaderDir/"SecondaryFixture.cs.slang").string()).csEntry("main");
    auto pass=ComputePass::create(mpDevice,d,mpScene->getSceneDefines(),true);auto v=pass->getRootVar();v["FixtureCB"]["cameraData"].setBlob(mpScene->getCamera()->getData());v["FixtureCB"]["frameDim"]=dim;v["FixtureCB"]["seed"]=seed;v["FixtureCB"]["offset"]=offset;v["fixture"]=fixture;v["rays"]=rays;
    auto c=mpDevice->getRenderContext();mpScene->bindShaderDataForRaytracing(c,v["gScene"]);pass->execute(c,uint3(dim,1));
    for(auto pair:{std::make_pair(fixture,"fixture.bin"),std::make_pair(rays,"rays.bin")}) { auto values=pair.first->getElements<float4>();std::ofstream f(std::filesystem::path(directory)/pair.second,std::ios::binary);f.write(reinterpret_cast<const char*>(values.data()),values.size()*sizeof(float4));FALCOR_CHECK(f.good(),"Fixture write failed"); }
}
void RayTraversalExperiment::loadSecondaryRays(const std::string& filename)
{
    FALCOR_CHECK(mpLastResult,"Load secondary after primary field is ready");
    uint64_t n=uint64_t(mpLastResult->getWidth())*mpLastResult->getHeight()*3;
    FALCOR_CHECK(n<=0xffffffffu,"External ray dimensions overflow");
    std::ifstream f(filename,std::ios::binary|std::ios::ate);FALCOR_CHECK(f && uint64_t(f.tellg())==n*16,"External ray size mismatch");f.seekg(0);std::vector<float4> values(n);f.read(reinterpret_cast<char*>(values.data()),n*16);FALCOR_CHECK(f.good(),"External ray read failed");
    setWorkloadDiffuse(true);mExternalSecondary=true;mpWorkloadRays=mpDevice->createStructuredBuffer(16,uint32_t(n),ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,values.data());
    auto copy=mpWorkloadRays->getElements<float4>();std::ofstream out(filename+".upload-readback",std::ios::binary);out.write(reinterpret_cast<const char*>(copy.data()),copy.size()*16);FALCOR_CHECK(out.good(),"External ray readback failed");
}
void RayTraversalExperiment::saveWorkload(const std::string& filename)
{
    FALCOR_CHECK(mEnabled && mWorkloadDiagnostic && mWorkloadCaptureValid && mpWorkload &&
        mpWorkload->getElementCount()==mWorkloadCaptureElements,"No completed workload diagnostic capture");
    auto values=mpWorkload->getElements<uint32_t>();
    std::ofstream f(filename,std::ios::binary);
    f.write(reinterpret_cast<const char*>(values.data()),std::streamsize(values.size()*4));
    FALCOR_CHECK(f.good(),"Failed writing workload output");
}
void RayTraversalExperiment::saveResults(const std::string& filename)
{
    FALCOR_CHECK(mEnabled && mpLastResult, "No active experiment output to save");
    auto bytes = mpDevice->getRenderContext()->readTextureSubresource(mpLastResult.get(), 0);
    std::ofstream f(filename, std::ios::binary);
    FALCOR_CHECK(f.good(), "Can't write '{}'", filename);
    f.write(reinterpret_cast<const char*>(bytes.data()), std::streamsize(bytes.size()));
    FALCOR_CHECK(f.good(), "Failed writing '{}'", filename);
}
void RayTraversalExperiment::captureBunnyDiagnostic(const std::string& directory)
{
    FALCOR_CHECK(mEnabled && mpScene && mpLastResult && mpGlobalSDF && mpGlobalBDF && mAlgorithm>=20, "Bunny capture requires an active global result");
    FALCOR_CHECK(mpLastResult->getWidth()==1920 && mpLastResult->getHeight()==1080, "Bunny capture requires 1080p");
    const std::filesystem::path dir(directory);
    FALCOR_CHECK(std::filesystem::is_directory(dir), "Bunny capture directory must contain build upload evidence");
    const std::string prefix=mAlgorithm==20?"bdf":"sdf";
    FALCOR_CHECK(!std::filesystem::exists(dir/(prefix+"-original-result.bin")) && !std::filesystem::exists(dir/(prefix+"-capture.bin")), "Bunny capture refuses to overwrite");
    auto c=mpDevice->getRenderContext();
    auto write=[&](const std::string& name,const void* data,size_t bytes) { std::ofstream f(dir/name,std::ios::binary);f.write(static_cast<const char*>(data),std::streamsize(bytes));FALCOR_CHECK(f.good(),"Bunny capture write failed"); };
    auto original=c->readTextureSubresource(mpLastResult.get(),0);
    write(prefix+"-original-result.bin",original.data(),original.size());
    const uint2 pixels[]={uint2(748,333),uint2(988,465),uint2(898,834),uint2(1009,381)};
    const float4 expectedB[]={float4(8.579436302185059f,70,1,0),float4(7.805471897125244f,126,1,0),float4(0,144,0,0),float4(0,6,0,16)};
    const float4 expectedS[]={float4(0,96,0,0),float4(0,229,0,0),float4(7.446590900421143f,71,1,0),float4(0,7,0,0)};
    FALCOR_CHECK(original.size()==size_t(1920)*1080*16,"Unexpected original result packing");
    for(uint32_t i=0;i<4;i++) {
        const size_t offset=(size_t(pixels[i].y)*1920+pixels[i].x)*16;
        const float4& expected=mAlgorithm==20?expectedB[i]:expectedS[i];
        FALCOR_CHECK(std::memcmp(original.data()+offset,&expected,16)==0,"Bunny original result differs from frozen r1 at pixel {} {} (saved; capture stopped)",pixels[i].x,pixels[i].y);
    }
    // Read actual native R16Float textures, not a re-encoded float32 export.
    for(auto pair:{std::make_pair("sdf",mpGlobalSDF),std::make_pair("bdf",mpGlobalBDF)}) {
        auto bytes=c->readTextureSubresource(pair.second.get(),0);
        FALCOR_CHECK(bytes.size()==volume(mDims)*2, "Unexpected packed R16Float readback size");
        write(prefix+"-gpu-readback-"+pair.first+"-half.bin",bytes.data(),bytes.size());
    }
    checkAllocation(4ull*128*16,"Bunny four-ray diagnostic");
    auto output=mpDevice->createStructuredBuffer(16,4*128);
    auto pass=program("BunnyDiagnostic.cs.slang","main");auto v=pass->getRootVar();
    v["CameraCB"]["gCameraData"].setBlob(mpScene->getCamera()->getData());
    v["DiagnosticCB"]["gLo"]=mLo;v["DiagnosticCB"]["gCell"]=mGlobalCell;
    v["DiagnosticCB"]["gFrameDim"]=uint2(1920,1080);v["DiagnosticCB"]["gDims"]=mDims;
    v["sdfField"]=mpGlobalSDF;v["bdfField"]=mpGlobalBDF;v["diagnosticSampler"]=mpSampler;
    v["originalResult"]=mpLastResult;v["capture"]=output;
    pass->execute(c,uint3(4,1,1));c->uavBarrier(output.get());
    auto data=output->getElements<float4>();write(prefix+"-capture.bin",data.data(),data.size()*sizeof(float4));
}
void RayTraversalExperiment::runGVDBQA(const std::string& directory)
{
    FALCOR_CHECK(mpScene, "runGVDBQA requires a scene-bound pass");
    auto c=mpDevice->getRenderContext();
    // Synthetic test resources are local; production grids and cameras are untouched.
    for(const auto& file:std::filesystem::directory_iterator(directory))
    {
        if(file.path().extension()!=".input") continue;
        std::ifstream f(file.path(),std::ios::binary);
        uint3 dims; uint32_t count; float cell; float3 lo;
        auto read=[&](void* data,size_t n) { f.read(static_cast<char*>(data),std::streamsize(n)); FALCOR_CHECK(f.good(),"Invalid GVDB QA fixture"); };
        read(&dims,12);read(&count,4);read(&cell,4);read(&lo,12);
        FALCOR_CHECK(all(dims>uint3(0)) && volume(dims)<10000000 && count>0 && count<65536 && cell>0,"Invalid QA dimensions");
        struct Ray { float4 origin,direction; };
        std::vector<Ray> rays(count);read(rays.data(),rays.size()*sizeof(Ray));
        std::vector<uint32_t> bits((volume(dims)+31)/32);read(bits.data(),bits.size()*4);
        auto occ=mpDevice->createStructuredBuffer(4,uint32_t(bits.size()),ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess,MemoryType::DeviceLocal,bits.data());
        auto rb=mpDevice->createStructuredBuffer(sizeof(Ray),count,ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,rays.data());
        uint4 info[6]{};uint3 shape=dims;uint32_t levels=0,offset=0;
        do {shape=divided(shape,2);info[levels++]=uint4(shape,offset);offset+=uint32_t(volume(shape));} while(levels<6 && any(shape>uint3(1)));
        auto tree=mpDevice->createStructuredBuffer(4,offset);
        auto reduce=program("Build.cs.slang","reduceBinary");auto v=reduce->getRootVar();
        v["gOcc"]=occ;v["gTree"]=tree;
        uint3 previous=dims;uint32_t src=0;
        for(uint32_t l=0;l<levels;l++) {
            auto cb=v["BuildCB"];cb["gDims"]=dims;cb["gSourceShape"]=previous;
            cb["gDestinationShape"]=uint3(info[l].x,info[l].y,info[l].z);cb["gSourceOffset"]=src;
            cb["gDestinationOffset"]=info[l].w;cb["gSourceEdge"]=l?2u:1u;
            linearDispatch(c,reduce,volume(uint3(info[l].x,info[l].y,info[l].z)));c->uavBarrier(tree.get());
            previous=uint3(info[l].x,info[l].y,info[l].z);src=info[l].w;
        }
        auto output=mpDevice->createTexture2D(count,1,ResourceFormat::RGBA32Float,1,1,nullptr,ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess);
        auto trace=program("GVDBHDDAQA.cs.slang","main");v=trace->getRootVar();auto cb=v["GridCB"];
        cb["gDims"]=dims;cb["gCell"]=cell;cb["gLo"]=lo;cb["gLevelCount"]=levels;cb["gLevelInfo"].setBlob(info,sizeof(info));
        v["QACB"]["count"]=count;v["occupied"]=occ;v["hierarchy"]=tree;v["qaRays"]=rb;v["qaResult"]=output;
        trace->execute(c,uint3(count,1,1));auto bytes=c->readTextureSubresource(output.get(),0);
        auto target=file.path();target.replace_extension(".output");std::ofstream out(target,std::ios::binary);
        out.write(reinterpret_cast<const char*>(bytes.data()),std::streamsize(bytes.size()));FALCOR_CHECK(out.good(),"Can't write GVDB QA results");
    }
}
void RayTraversalExperiment::runGVDBSourceQA(const std::string& directory)
{
    FALCOR_CHECK(!mEnabled, "GVDB source QA requires a disabled pass");
    const auto savedCell = mCellSize;
    auto c = mpDevice->getRenderContext();
    releaseData();
    for (const auto& file : std::filesystem::directory_iterator(directory))
    {
        if (file.path().extension() != ".input") continue;
        std::ifstream f(file.path(), std::ios::binary);
        uint3 dims; uint32_t count; float cell; float3 lo;
        auto read = [&](void* data, size_t n) { f.read(static_cast<char*>(data), std::streamsize(n)); FALCOR_CHECK(f.good(), "Invalid GVDB source fixture"); };
        read(&dims, 12); read(&count, 4); read(&cell, 4); read(&lo, 12);
        FALCOR_CHECK(all(dims > uint3(0)) && volume(dims) < 10000000 && count > 0 && count < 65536 && std::isfinite(cell) && cell > 0, "Invalid GVDB source fixture dimensions");
        struct Ray { float4 origin, direction; };
        std::vector<Ray> rays(count); read(rays.data(), rays.size() * sizeof(Ray));
        std::vector<uint32_t> bits((volume(dims) + 31) / 32); read(bits.data(), bits.size() * 4);
        releaseData(); mDims = dims; mLo = lo; mCellSize = cell;
        mpOccupancy = mpDevice->createStructuredBuffer(4, uint32_t(bits.size()), ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess, MemoryType::DeviceLocal, bits.data());
        buildGVDBSource(c);
        auto rb = mpDevice->createStructuredBuffer(sizeof(Ray), count, ResourceBindFlags::ShaderResource, MemoryType::DeviceLocal, rays.data());
        auto output = mpDevice->createTexture2D(count, 1, ResourceFormat::RGBA32Float, 1, 1, nullptr, ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
        auto trace = program("GVDBSourceQA.cs.slang", "main"); auto v = trace->getRootVar();
        bindGVDBSource(v); v["GridCB"]["gDims"] = dims; v["GridCB"]["gCell"] = cell; v["GridCB"]["gLo"] = lo;
        v["QACB"]["count"] = count; v["qaRays"] = rb; v["qaResult"] = output;
        trace->execute(c, uint3(count, 1, 1)); auto bytes = c->readTextureSubresource(output.get(), 0);
        auto target = file.path(); target.replace_extension(".source-output"); std::ofstream out(target, std::ios::binary);
        out.write(reinterpret_cast<const char*>(bytes.data()), std::streamsize(bytes.size())); FALCOR_CHECK(out.good(), "Cannot save GVDB source QA output");
    }
    releaseData(); mDims = uint3(0); mCellSize = savedCell; mDirty = true;
}
void RayTraversalExperiment::runVVGIQA(const std::string& directory)
{
    // Explicit synthetic offline QA; no production caches or scene occupancy are changed.
    const auto root = std::filesystem::path(directory);
    auto read = [&](const char* name, void* data, size_t size) {
        std::ifstream f(root/name, std::ios::binary);
        FALCOR_CHECK(f.good(), "Missing VVGI QA input {}", name);
        f.read(reinterpret_cast<char*>(data), std::streamsize(size));
        FALCOR_CHECK(size_t(f.gcount()) == size, "Truncated VVGI QA input {}", name);
    };
    auto save = [&](const char* name, const void* data, size_t size) {
        std::ofstream f(root/name, std::ios::binary);
        FALCOR_CHECK(f.good(), "Cannot write VVGI QA output {}", name);
        f.write(reinterpret_cast<const char*>(data), std::streamsize(size));
    };
    uint32_t header[4]; read("header.bin", header, sizeof(header));
    const uint3 dims(header[0], header[1], header[2]); const uint32_t count = header[3];
    FALCOR_CHECK(all(dims > uint3(0)) && all(dims <= uint3(1024)) && count > 0 && count <= 8192, "Invalid VVGI QA shape");
    std::vector<uint32_t> occ(size_t((volume(dims)+31)/32));
    std::vector<float4> rays(size_t(count)*2);
    read("occupied.bin", occ.data(), occ.size()*4);
    read("rays.bin", rays.data(), rays.size()*sizeof(float4));
    uint4 infos[4]; uint32_t words = 0;
    for (uint32_t level=0, edge=4; level<4; ++level,edge*=4) {
        const auto s=divided(dims,edge); infos[level]=uint4(s,words); words+=uint32_t(volume(s)*2);
    }
    auto c=mpDevice->getRenderContext();
    auto occupancy=mpDevice->createStructuredBuffer(4,uint32_t(occ.size()),ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,occ.data());
    auto masks=mpDevice->createStructuredBuffer(4,words);
    auto rayBuffer=mpDevice->createStructuredBuffer(32,count,ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,rays.data());
    auto result=mpDevice->createTexture2D(count,1,ResourceFormat::RGBA32Float,1,1,nullptr,ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess);
    auto build=program("BuildVVGI.cs.slang","buildVVGIMasks");
    for(uint32_t level=0;level<4;++level) {
        auto v=build->getRootVar(); auto cb=v["VVGIBuildCB"]; auto info=infos[level], src=infos[level?level-1:0];
        cb["gDims"]=dims; cb["gBuildLevel"]=level;
        cb["gGroupShape"]=uint3(info.x,info.y,info.z); cb["gDestinationOffset"]=info.w;
        cb["gSourceShape"]=uint3(src.x,src.y,src.z); cb["gSourceOffset"]=src.w;
        v["gOcc"]=occupancy; v["gMasks"]=masks;
        linearDispatch(c,build,volume(uint3(info.x,info.y,info.z))); c->uavBarrier(masks.get());
    }
    auto trace=program("VVGIHDDAQA.cs.slang","main");auto v=trace->getRootVar();
    v["GridCB"]["gDims"]=dims;v["GridCB"]["gCell"]=1.f;v["GridCB"]["gLo"]=float3(.5f);
    v["VVGICB"]["gVVGILevelInfo"].setBlob(infos,sizeof(infos));v["vvgiMasks"]=masks;
    v["qaRays"]=rayBuffer;v["qaResult"]=result;v["QACB"]["count"]=count;
    trace->execute(c,uint3(count,1,1));
    auto bytes=c->readTextureSubresource(result.get(),0);save("gpu-result.bin",bytes.data(),bytes.size());
    c->submit(true);
    // Buffer::getBlob synchronizes the readback and preserves all mask words.
    std::vector<uint32_t> maskData(words); masks->getBlob(maskData.data(),0,words*4);
    save("gpu-masks.bin",maskData.data(),maskData.size()*4);
}
void RayTraversalExperiment::runGodotQA(const std::string& directory)
{
    // Dedicated synthetic source-semantics test. Does not use scene geometry or
    // modify camera, scene, or production caches. CPU oracle is in Python.
    auto c = mpDevice->getRenderContext();
    std::filesystem::create_directories(directory);
    struct Ray { float4 start, direction; };
    std::vector<Ray> rays;
    const uint3 dims(17, 9, 13);
    uint32_t rng = 20261130;
    auto random = [&]() { rng = rng * 1664525u + 1013904223u; return float(rng >> 8) / 16777216.f; };
    auto append = [&](float3 start, float3 dir) { rays.push_back({float4(start,0), float4(normalize(dir),0)}); };
    for (uint32_t i = 0; i < 2048; i++)
    {
        float3 start(random()*dims.x, random()*dims.y, random()*dims.z);
        float3 dir(random()*2-1, random()*2-1, random()*2-1);
        append(start, dir);
    }
    for (uint32_t axis = 0; axis < 3; axis++) for (float sign : {-1.f,1.f})
    {
        float3 dir(0); dir[axis]=sign;
        append(float3(4,4,4),dir);
        append(float3(0,0,0),dir);
        append(float3(16.999f,8.999f,12.999f),dir);
    }
    append(float3(.99f,.5f,.5f),float3(.003f,.9999955f,0));
    append(float3(8,4,6),float3(-1,-1,-1));
    append(float3(8,4,6),float3(1,1,1));
    for (float x : {1.f/127.f-1e-6f, 1.f/127.f+1e-6f})
        for (float s : {-1.f,1.f}) append(float3(3.999f,4.001f,7.999f),float3(s*x,1.f,0));
    append(float3(3.999f,3.999f,3.999f),float3(1,1,1));
    append(float3(4.001f,4.001f,4.001f),float3(-1,-1,-1));
    auto wrapper = [&](float3 start, float3 dir) { rays.push_back({float4(start,1),float4(normalize(dir),0)}); };
    wrapper(float3(-2,4,6),float3(1,0,0));
    wrapper(float3(20,4,6),float3(-1,0,0));
    wrapper(float3(-2,4,6),float3(-1,0,0));
    wrapper(float3(16.5f,4,6),float3(-1,0,0));
    wrapper(float3(0,0,0),float3(1,1,1));
    auto save = [&](const char* name, const void* data, size_t bytes) {
        std::ofstream f(std::filesystem::path(directory)/name,std::ios::binary);
        FALCOR_CHECK(f.good(),"Can't write Godot QA output");
        f.write(reinterpret_cast<const char*>(data),std::streamsize(bytes));
    };
    save("rays.bin",rays.data(),rays.size()*sizeof(Ray));
    auto rayBuffer=mpDevice->createStructuredBuffer(sizeof(Ray),uint32_t(rays.size()),ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,rays.data());
    auto result=mpDevice->createTexture2D(uint32_t(rays.size()),1,ResourceFormat::RGBA32Float,1,1,nullptr,ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess);
    uint3 blocks=divided(dims,4), regions=divided(dims,8);
    auto b=mpDevice->createTexture3D(blocks.x,blocks.y,blocks.z,ResourceFormat::RG32Uint,1,nullptr,ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess);
    auto r=mpDevice->createTexture3D(regions.x,regions.y,regions.z,ResourceFormat::R8Uint,1,nullptr,ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess);
    auto dummy=mpDevice->createStructuredBuffer(4,1);
    auto leaf=program("BuildGodot.cs.slang","packGodotBlocks"), reduce=program("BuildGodot.cs.slang","reduceGodotRegions"), trace=program("GodotHDDAQA.cs.slang","main");
    for(uint32_t pattern=1;pattern<=4;pattern++)
    {
        for(auto p:{leaf,reduce})
        {
            auto v=p->getRootVar(); v["BuildGodotCB"]["gDims"]=dims;v["BuildGodotCB"]["gPattern"]=pattern;
            auto occ=v.findMember("gOcc");if(occ.isValid())occ=dummy;
            auto bm=v.findMember("gGodotBlocks");if(bm.isValid())bm=b;
            auto rm=v.findMember("gGodotRegions");if(rm.isValid())rm=r;
        }
        leaf->execute(c,blocks);c->uavBarrier(b.get());reduce->execute(c,regions);c->uavBarrier(r.get());
        auto v=trace->getRootVar();v["GridCB"]["gDims"]=dims;v["GridCB"]["gCell"]=1.f;v["GridCB"]["gLo"]=float3(0);v["QACB"]["count"]=uint32_t(rays.size());v["testRays"]=rayBuffer;v["qaResult"]=result;v["godotBlocks"]=b;v["godotRegions"]=r;
        trace->execute(c,uint3(uint32_t(rays.size()),1,1));
        auto bytes=c->readTextureSubresource(result.get(),0);
        std::string name="pattern-"+std::to_string(pattern)+".bin";save(name.c_str(),bytes.data(),bytes.size());
        auto blockBytes=c->readTextureSubresource(b.get(),0);name="blocks-"+std::to_string(pattern)+".bin";save(name.c_str(),blockBytes.data(),blockBytes.size());
        auto regionBytes=c->readTextureSubresource(r.get(),0);name="regions-"+std::to_string(pattern)+".bin";save(name.c_str(),regionBytes.data(),regionBytes.size());
    }
}
void RayTraversalExperiment::renderUI(Gui::Widgets& w)
{
    bool enabled = mEnabled;
    if (w.checkbox("Enable experiment", enabled))
        setEnabled(enabled);
    w.text("Independent outputs; scene/camera and upstream rendering are read-only.");
    w.text(mStatus);
    if (!mEnabled)
        return;
    Gui::DropdownList list;
    for (const auto& entry : kAlgorithms)
        list.push_back({entry.id, entry.label ? entry.label : entry.name});
    uint32_t algorithm = mAlgorithm;
    if (w.dropdown("Algorithm", list, algorithm))
        for (const auto& entry : kAlgorithms)
            if (entry.id == algorithm) { setAlgorithm(entry.name); break; }
    float cell = mCellSize;
    if (w.var("Cell size", cell, .001f, 100.f, .01f))
        setCellSize(cell);
    float omega = mOmega;
    if (w.var("SDF omega", omega, 1.f, 1.99f, .01f))
        setOmega(omega);
    if (w.checkbox("Legacy float packed full levels (switches Godot HDDA to legacy)", mPackedFull))
        mpTrace = nullptr;
    if (mAlgorithm == 4)
        w.text(mPackedFull ? "Legacy float 64/32/16/8/4/2/1 (not Godot)" : "Godot debug fixed-point 10-bit 8/4/1; quantized ray");
    if (w.checkbox("ROMA any-hit", mAnyHit))
        mpTrace = nullptr;
    Gui::DropdownList angles = {{4, "16 directions"}, {8, "64 directions"}};
    if (w.dropdown("ROMA angular grid", angles, mRomaAngular))
        rebuild();
    if (w.var("ROMA resolution (0 = same cell)", mRomaResolution, 0u, 2048u))
        rebuild();
    w.checkbox("Synchronous GPU timing (benchmark only)", mTiming);
    if (w.button("Rebuild experiment data"))
        rebuild();
    Gui::DropdownList display = {{0, "Depth"}, {1, "Visits"}};
    w.dropdown("View", display, mDisplay);
    w.text(mStatus);
    w.text(fmt::format("Grid {} x {} x {}; trace {:.4f} ms", mDims.x, mDims.y, mDims.z, mTraceMs));
}
