#include "RTXGIDDGI.h"
#include "Core/API/GpuTimer.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <iomanip>
#include <sstream>

namespace
{
std::string replayHash(const std::vector<uint8_t>& bytes)
{
    uint64_t hash = 14695981039346656037ull;
    for (auto byte : bytes) { hash ^= byte; hash *= 1099511628211ull; }
    std::ostringstream text;
    text << std::hex << std::setfill('0') << std::setw(16) << hash;
    return text.str();
}
std::vector<uint8_t> replayRead(const ref<Buffer>& buffer)
{
    std::vector<uint8_t> bytes(buffer->getSize());
    buffer->getBlob(bytes.data(), 0, bytes.size());
    return bytes;
}
}

Properties RTXGIDDGI::benchmarkCacheQueries(uint32_t width, uint32_t height, uint32_t samples, uint32_t sequence,
    uint32_t warmups, uint32_t repetitions, uint32_t batch)
{
    FALCOR_CHECK(!mOptions.worldCacheSplitView, "Query replay only supports single-view keys.");
    FALCOR_CHECK(mpScene && !mOptions.commonScaleEnabled, "Query replay requires a scene and native cache scale.");
    FALCOR_CHECK(!mpScene->hasProceduralGeometry(), "Query replay supports triangle meshes only.");
    const uint32_t backend = mOptions.kajiya ? 2u : (mOptions.sharc ? 1u : 0u);
    FALCOR_CHECK(mOptions.worldCache || mOptions.kajiya || mOptions.sharc, "Query replay requires WC/SHaRC/Kajiya.");
    if (backend == 0u) FALCOR_CHECK(mpWCKeys && mpWCLighting && mWorldCacheFrames && !mWorldCacheReset, "Train WC first.");
    if (backend == 1u) FALCOR_CHECK(mpSharcHash && mpSharcResolved && mWorldCacheFrames && !mWorldCacheReset, "Train SHaRC first.");
    if (backend == 2u) FALCOR_CHECK(mpKjGrid[mKjGridIndex] && mpKjSH && mKjFrames && !mKjReset, "Train Kajiya first.");
    uint64_t count64 = uint64_t(width) * height * samples;
    FALCOR_CHECK(width && height && samples && count64 <= 65535ull * 64ull && warmups <= 1024 && repetitions >= 3 && repetitions <= 1024 && batch && batch <= 1024,
        "Invalid replay dimensions/repetition count (max 16M records).");
    uint32_t count = uint32_t(count64);
    auto context = mpDevice->getRenderContext();
    auto flags = ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess;
    auto records = mpDevice->createStructuredBuffer(64, count, flags);
    auto output = mpDevice->createStructuredBuffer(16, count, flags);
    auto makePass = [&](bool generate)
    {
        ProgramDesc desc;
        desc.addShaderModules(mpScene->getShaderModules());
        desc.addShaderLibrary("RenderPasses/RTXGIDDGI/CacheQueryReplay.cs.slang").csEntry(generate ? "generateQueries" : "replayQueries");
        desc.addTypeConformances(mpScene->getTypeConformances());
        auto defines = mpScene->getSceneDefines();
        defines.add("USE_ANALYTIC_LIGHTS", mpScene->useAnalyticLights() ? "1" : "0");
        defines.add("WC_ADAPTIVE", useAdaptiveLOD(mOptions) ? "1" : "0");
        defines.add("DENSE_CACHE", std::to_string(backend));
        defines.add("DENSE_SHARC_COMPACT", mOptions.sharcCompact ? "1" : "0");
        defines.add("QUERY_GENERATE", generate ? "1" : "0");
        return ComputePass::create(mpDevice, desc, defines, true);
    };
    // Input generation is deliberately outside all timing windows and independent
    // of backend state, update budget and RNG. No cache training/execute call here.
    auto generate = makePass(true);
    auto genRoot = generate->getRootVar();
    mpScene->bindShaderDataForRaytracing(context, genRoot["gScene"], 0);
    genRoot["gQueryWrite"] = records;
    genRoot["EvaluateCB"]["gDim"] = uint2(width, height);
    genRoot["EvaluateCB"]["gSamples"] = samples;
    genRoot["EvaluateCB"]["gSequence"] = sequence;
    generate->execute(context, uint3(width, height, 1));
    context->uavBarrier(records.get());
    auto recordBytes = replayRead(records);
    uint32_t valid = 0;
    for (uint32_t i = 0; i < count; ++i)
    {
        float flag;
        std::memcpy(&flag, recordBytes.data() + size_t(i) * 64 + 12, 4);
        valid += flag != 0.f;
    }
    auto replay = makePass(false);
    auto root = replay->getRootVar();
    root["gQueryRead"] = records; root["gReplayOutput"] = output;
    if (backend == 0u) { root["gKeys"] = mpWCKeys; root["gLighting"] = mpWCLighting; }
    else if (backend == 1u) { root["gSharcHashRead"] = mpSharcHash; root["gSharcResolvedRead"] = mpSharcResolved; }
    else { root["gKjGridRead"] = mpKjGrid[mKjGridIndex]; root["gKjReadyRead"] = mpKjReady; root["gKjSHRead"] = mpKjSH; }
    const float cell = 2.f * mOptions.worldCacheFirstRadius / float(mOptions.worldCacheResolution);
    float3 camera = mpScene->getCamera()->getPosition(), snapped;
    int3 coord;
    for (uint32_t axis = 0; axis < 3; ++axis)
    {
        double c = std::floor(double(camera[axis]) / double(cell));
        coord[axis] = int32_t(uint32_t(int64_t(c))); snapped[axis] = float(c * double(cell));
    }
    auto cb = root["EvaluateCB"];
    cb["gCamera"] = backend == 0u ? mWCCacheOrigin : camera;
    cb["gDistanceScaleSq"] = 4.f / (mOptions.worldCacheFirstRadius * mOptions.worldCacheFirstRadius);
    cb["gSnappedCamera"] = snapped; cb["gSnappedCell"] = coord; cb["gMinCell"] = cell;
    cb["gSize"] = backend == 1u ? uint32_t(mpSharcHash->getElementCount()) : uint32_t(1u << 20);
    cb["gSharcScale"] = mOptions.sharcSceneScale;
    cb["gSharcLevelBias"] = 1.f - std::log2(.025f * mOptions.sharcSceneScale);
    cb["gKjLinearSH"] = uint32_t(mOptions.kajiyaLinearSH);
    for (uint32_t c = 0; c < 12; ++c) cb["gKjOrigin"][c] = int4(mKjOrigin[c], 0);
    root["ReplayCB"]["gQueryCount"] = count;
    Properties result;
    result["backend"] = backend; result["queries"] = count; result["validQueries"] = valid;
    result["width"] = width; result["height"] = height; result["samples"] = samples; result["sequence"] = sequence;
    result["inputChecksum"] = replayHash(recordBytes);
    result["warmups"] = warmups; result["repetitions"] = repetitions; result["batch"] = batch;
    auto dispatch = [&]() { replay->execute(context, uint3(count, 1, 1)); context->uavBarrier(output.get()); };
    for (uint32_t copy = 0; copy < 2; ++copy)
    {
        root["ReplayCB"]["gCopyOnly"] = copy;
        for (uint32_t i = 0; i < warmups; ++i) dispatch();
        context->submit(true);
        std::vector<double> times;
        std::string checksum;
        Properties series;
        uint32_t hits = 0;
        for (uint32_t i = 0; i < repetitions; ++i)
        {
            // Never reuse a GpuTimer: timestamp allocation/state is fresh per sample.
            auto timer = GpuTimer::create(mpDevice);
            timer->begin();
            for (uint32_t b = 0; b < batch; ++b) dispatch();
            timer->end(); timer->resolve(); context->submit(true);
            double elapsed = timer->getElapsedTime() / double(batch);
            FALCOR_CHECK(std::isfinite(elapsed) && elapsed > 0., "Invalid native GPU replay timer result.");
            times.push_back(elapsed); series[std::to_string(i)] = elapsed;
            auto bytes = replayRead(output);
            auto current = replayHash(bytes);
            if (i == 0) checksum = current;
            FALCOR_CHECK(current == checksum, "Fixed-state replay produced non-identical outputs.");
            if (!copy && i == 0)
                for (uint32_t q = 0; q < count; ++q)
                {
                    uint32_t flag; float rgb[3];
                    std::memcpy(rgb, bytes.data() + size_t(q) * 16, 12);
                    std::memcpy(&flag, bytes.data() + size_t(q) * 16 + 12, 4);
                    FALCOR_CHECK(std::isfinite(rgb[0]) && std::isfinite(rgb[1]) && std::isfinite(rgb[2]) && flag <= 1u, "Invalid cache replay output.");
                    hits += flag;
                }
        }
        std::sort(times.begin(), times.end());
        Properties measurement;
        measurement["medianMs"] = times.size() % 2 ? times[times.size()/2] : .5*(times[times.size()/2-1]+times[times.size()/2]);
        measurement["minMs"] = times.front(); measurement["maxMs"] = times.back();
        measurement["samplesMs"] = series; measurement["outputChecksum"] = checksum;
        if (!copy) measurement["hits"] = hits;
        result[copy ? "copyBaseline" : "lookup"] = measurement;
    }
    const bool inputUnchanged = replayHash(replayRead(records)) == replayHash(recordBytes);
    result["inputUnchanged"] = inputUnchanged;
    FALCOR_CHECK(inputUnchanged, "Replay modified shared inputs.");
    return result;
}
