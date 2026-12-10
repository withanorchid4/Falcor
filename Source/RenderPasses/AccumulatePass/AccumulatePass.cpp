/***************************************************************************
 # Copyright (c) 2015-24, NVIDIA CORPORATION. All rights reserved.
 #
 # Redistribution and use in source and binary forms, with or without
 # modification, are permitted provided that the following conditions
 # are met:
 #  * Redistributions of source code must retain the above copyright
 #    notice, this list of conditions and the following disclaimer.
 #  * Redistributions in binary form must reproduce the above copyright
 #    notice, this list of conditions and the following disclaimer in the
 #    documentation and/or other materials provided with the distribution.
 #  * Neither the name of NVIDIA CORPORATION nor the names of its
 #    contributors may be used to endorse or promote products derived
 #    from this software without specific prior written permission.
 #
 # THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS "AS IS" AND ANY
 # EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 # IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
 # PURPOSE ARE DISCLAIMED.  IN NO EVENT SHALL THE COPYRIGHT OWNER OR
 # CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
 # EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
 # PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
 # PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY
 # OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
 # (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
 # OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
 **************************************************************************/
#include "AccumulatePass.h"
#include "RenderGraph/RenderPassStandardFlags.h"

static void regAccumulatePass(pybind11::module& m)
{
    pybind11::class_<AccumulatePass, RenderPass, ref<AccumulatePass>> pass(m, "AccumulatePass");
    pass.def_property("enabled", &AccumulatePass::isEnabled, &AccumulatePass::setEnabled);
    pass.def("reset", &AccumulatePass::reset);
    pass.def_property_readonly("accumulatedFrameCount", &AccumulatePass::getAccumulatedFrameCount);
}

extern "C" FALCOR_API_EXPORT void registerPlugin(Falcor::PluginRegistry& registry)
{
    registry.registerClass<RenderPass, AccumulatePass>();
    ScriptBindings::registerBinding(regAccumulatePass);
}

namespace
{
const char kShaderFile[] = "RenderPasses/AccumulatePass/Accumulate.cs.slang";

const char kInputChannel[] = "input";
const char kOutputChannel[] = "output";

// Serialized parameters
const char kEnabled[] = "enabled";
const char kOutputFormat[] = "outputFormat";
const char kOutputSize[] = "outputSize";
const char kFixedOutputSize[] = "fixedOutputSize";
const char kAutoReset[] = "autoReset";
const char kPrecisionMode[] = "precisionMode";
const char kMaxFrameCount[] = "maxFrameCount";
const char kOverflowMode[] = "overflowMode";
} // namespace

AccumulatePass::AccumulatePass(ref<Device> pDevice, const Properties& props) : RenderPass(pDevice)
{
    // Deserialize pass from dictionary.
    for (const auto& [key, value] : props)
    {
        if (key == "resetEpochDictionaryKey")
            mResetEpochDictionaryKey = value.operator std::string();
        else if (key == "temporalReprojection") mTemporalReprojection = value;
        else if (key == "reprojectionDictionaryKey") mReprojectionDictionaryKey = value.operator std::string();
        else if (key == "reprojectionHistoryLength") mReprojectionHistoryLength = value;
        else if (key == "bypassDictionaryKey")
            mBypassDictionaryKey = value.operator std::string();
        else if (key == kEnabled)
            mEnabled = value;
        else if (key == kOutputFormat)
            mOutputFormat = value;
        else if (key == kOutputSize)
            mOutputSizeSelection = value;
        else if (key == kFixedOutputSize)
            mFixedOutputSize = value;
        else if (key == kAutoReset)
            mAutoReset = value;
        else if (key == kPrecisionMode)
            mPrecisionMode = value;
        else if (key == kMaxFrameCount)
            mMaxFrameCount = value;
        else if (key == kOverflowMode)
            mOverflowMode = value;
        else
            logWarning("Unknown property '{}' in AccumulatePass properties.", key);
    }

    if (props.has("enableAccumulation"))
    {
        logWarning("'enableAccumulation' is deprecated. Use 'enabled' instead.");
        if (!props.has(kEnabled))
            mEnabled = props["enableAccumulation"];
    }

    mpState = ComputeState::create(mpDevice);
    FALCOR_CHECK(mReprojectionHistoryLength >= 2 && mReprojectionHistoryLength <= 64, "Reprojection history length must be 2..64.");
}

Properties AccumulatePass::getProperties() const
{
    Properties props;
    props[kEnabled] = mEnabled;
    props["bypassDictionaryKey"] = mBypassDictionaryKey;
    props["resetEpochDictionaryKey"] = mResetEpochDictionaryKey;
    props["temporalReprojection"] = mTemporalReprojection;
    props["reprojectionDictionaryKey"] = mReprojectionDictionaryKey;
    props["reprojectionHistoryLength"] = mReprojectionHistoryLength;
    if (mOutputFormat != ResourceFormat::Unknown)
        props[kOutputFormat] = mOutputFormat;
    props[kOutputSize] = mOutputSizeSelection;
    if (mOutputSizeSelection == RenderPassHelpers::IOSize::Fixed)
        props[kFixedOutputSize] = mFixedOutputSize;
    props[kAutoReset] = mAutoReset;
    props[kPrecisionMode] = mPrecisionMode;
    props[kMaxFrameCount] = mMaxFrameCount;
    props[kOverflowMode] = mOverflowMode;
    return props;
}

RenderPassReflection AccumulatePass::reflect(const CompileData& compileData)
{
    RenderPassReflection reflector;
    const uint2 sz = RenderPassHelpers::calculateIOSize(mOutputSizeSelection, mFixedOutputSize, compileData.defaultTexDims);
    const auto fmt = mOutputFormat != ResourceFormat::Unknown ? mOutputFormat : ResourceFormat::RGBA32Float;

    reflector.addInput(kInputChannel, "Input data to be temporally accumulated").bindFlags(ResourceBindFlags::ShaderResource);
    for (const char* name : {"motionVectors", "depth", "normal"})
        reflector.addInput(name, "Optional full-resolution reprojection guide").flags(RenderPassReflection::Field::Flags::Optional)
            .bindFlags(ResourceBindFlags::ShaderResource);
    reflector.addOutput("historyLength", "Accepted per-pixel temporal history, zero outside reprojection mode")
        .flags(RenderPassReflection::Field::Flags::Optional).format(ResourceFormat::R16Float).texture2D(sz.x, sz.y)
        .bindFlags(ResourceBindFlags::UnorderedAccess | ResourceBindFlags::ShaderResource);
    reflector.addOutput(kOutputChannel, "Output data that is temporally accumulated")
        .bindFlags(ResourceBindFlags::RenderTarget | ResourceBindFlags::UnorderedAccess | ResourceBindFlags::ShaderResource)
        .format(fmt)
        .texture2D(sz.x, sz.y);
    return reflector;
}

void AccumulatePass::execute(RenderContext* pRenderContext, const RenderData& renderData)
{
    if (!mResetEpochDictionaryKey.empty())
    {
        const uint64_t epoch = renderData.getDictionary().getValue(mResetEpochDictionaryKey, uint64_t(0));
        if (epoch != mLastResetEpoch) reset(); // Also when autoReset=false or accumulation is stopped.
        mLastResetEpoch = epoch;
    }
    const bool bypass = !mBypassDictionaryKey.empty() && renderData.getDictionary().getValue(mBypassDictionaryKey, false);
    if (bypass != mWasBypassed) reset(); // Independent of autoReset and max-frame Stop.
    mWasBypassed = bypass;
    const bool reprojecting = mpScene && mEnabled && !bypass && mTemporalReprojection &&
        (mReprojectionDictionaryKey.empty() || renderData.getDictionary().getValue(mReprojectionDictionaryKey, false));
    if (reprojecting != mWasReprojecting) reset();
    mWasReprojecting = reprojecting;
    if (!reprojecting) releaseReprojection();
    if (auto history = renderData.getTexture("historyLength"))
        pRenderContext->clearUAV(history->getUAV().get(), float4(0.f));
    if (bypass)
    {
        auto source = renderData.getTexture(kInputChannel);
        auto output = renderData.getTexture(kOutputChannel);
        pRenderContext->blit(source->getSRV(0, 1, 0, 1), output->getRTV(0, 0, 1));
        mUpdateFlags = IScene::UpdateFlags::None;
        return;
    }
    if (mAutoReset)
    {
        // Query refresh flags passed down from the application and other passes.
        auto& dict = renderData.getDictionary();
        auto refreshFlags = dict.getValue(kRenderPassRefreshFlags, RenderPassRefreshFlags::None);

        // If any refresh flag is set, we reset frame accumulation.
        if (refreshFlags != RenderPassRefreshFlags::None)
            reset();

        // Reset accumulation upon all scene changes, except camera jitter and history changes.
        // TODO: Add UI options to select which changes should trigger reset
        if (mUpdateFlags != IScene::UpdateFlags::None)
        {
            auto excludedUpdates = IScene::UpdateFlags::CameraPropertiesChanged;
            if (reprojecting) excludedUpdates |= IScene::UpdateFlags::CameraMoved;
            if ((mUpdateFlags & ~excludedUpdates) != IScene::UpdateFlags::None)
            {
                reset();
            }
            if (is_set(mUpdateFlags, IScene::UpdateFlags::CameraPropertiesChanged))
            {
                auto excluded = Camera::Changes::Jitter | Camera::Changes::History;
                if (reprojecting) excluded |= Camera::Changes::Movement;
                auto cameraChanges = mpScene ? mpScene->getCamera()->getChanges() : Camera::Changes::None;
                if ((cameraChanges & ~excluded) != Camera::Changes::None)
                    reset();
            }
        }
    }

    // Grab our input/output buffers before Stop can return: resizing replaces
    // the output texture, so a stopped history must first be invalidated.

    ref<Texture> pSrc = renderData.getTexture(kInputChannel);
    ref<Texture> pDst = renderData.getTexture(kOutputChannel);
    FALCOR_ASSERT(pSrc && pDst);

    const uint2 resolution = uint2(pSrc->getWidth(), pSrc->getHeight());
    const bool resolutionMatch = pDst->getWidth() == resolution.x && pDst->getHeight() == resolution.y;

    // Reset accumulation when resolution changes.
    if (any(resolution != mFrameDim))
    {
        mFrameDim = resolution;
        reset();
    }

    if (reprojecting)
    {
        FALCOR_CHECK(resolutionMatch && !isIntegerFormat(pSrc->getFormat()), "Reprojection requires matching floating-point I/O.");
        FALCOR_CHECK(mpScene, "Reprojection requires a scene camera.");
        for (const char* name : {"motionVectors", "depth", "normal"})
        {
            auto guide = renderData.getTexture(name);
            FALCOR_CHECK(guide && guide->getWidth() == resolution.x && guide->getHeight() == resolution.y,
                "Reprojection requires a full-resolution '{}' input.", name);
        }
        reproject(pRenderContext, renderData);
        mUpdateFlags = IScene::UpdateFlags::None;
        return; // Finite per-pixel history keeps updating; legacy Stop applies to progressive sums only.
    }

    // Check the frame limit only after detecting a resized input/output.
    if (mMaxFrameCount > 0 && mFrameCount == mMaxFrameCount)
    {
        switch (mOverflowMode)
        {
        case OverflowMode::Stop:
            return;
        case OverflowMode::Reset:
            reset();
            break;
        case OverflowMode::EMA:
            break;
        }
    }

    // Verify that output is non-integer format. It shouldn't be since reflect() requests a floating-point format.
    if (isIntegerFormat(pDst->getFormat()))
        FALCOR_THROW("AccumulatePass: Output to integer format is not supported");

    // Issue error and disable pass if unsupported I/O size. The user can hit continue and fix the config or abort.
    if (mEnabled && !resolutionMatch)
    {
        logError("AccumulatePass I/O sizes don't match. The pass will be disabled.");
        mEnabled = false;
    }

    // Decide action based on current configuration:
    // - The accumulation pass supports integer input but requires matching I/O size.
    // - Blit supports mismatching size but requires non-integer format.
    // - As a fallback, issue warning and clear the output.

    if (!mEnabled && !isIntegerFormat(pSrc->getFormat()))
    {
        // Only blit mip 0 and array slice 0, because that's what the accumulation uses otherwise.
        pRenderContext->blit(pSrc->getSRV(0, 1, 0, 1), pDst->getRTV(0, 0, 1));
    }
    else if (resolutionMatch)
    {
        accumulate(pRenderContext, pSrc, pDst);
    }
    else
    {
        logWarning("AccumulatePass unsupported I/O configuration. The output will be cleared.");
        pRenderContext->clearUAV(pDst->getUAV().get(), uint4(0));
    }

    mUpdateFlags = IScene::UpdateFlags::None;
}

void AccumulatePass::accumulate(RenderContext* pRenderContext, const ref<Texture>& pSrc, const ref<Texture>& pDst)
{
    FALCOR_ASSERT(pSrc && pDst);
    FALCOR_ASSERT(pSrc->getWidth() == mFrameDim.x && pSrc->getHeight() == mFrameDim.y);
    FALCOR_ASSERT(pDst->getWidth() == mFrameDim.x && pDst->getHeight() == mFrameDim.y);
    const FormatType srcType = getFormatType(pSrc->getFormat());

    // If for the first time, or if the input format type has changed, (re)compile the programs.
    if (mpProgram.empty() || srcType != mSrcType)
    {
        DefineList defines;
        switch (srcType)
        {
        case FormatType::Uint:
            defines.add("_INPUT_FORMAT", "INPUT_FORMAT_UINT");
            break;
        case FormatType::Sint:
            defines.add("_INPUT_FORMAT", "INPUT_FORMAT_SINT");
            break;
        default:
            defines.add("_INPUT_FORMAT", "INPUT_FORMAT_FLOAT");
            break;
        }
        // Create accumulation programs.
        // Note only compensated summation needs precise floating-point mode.
        mpProgram[Precision::Double] =
            Program::createCompute(mpDevice, kShaderFile, "accumulateDouble", defines, SlangCompilerFlags::TreatWarningsAsErrors);
        mpProgram[Precision::Single] =
            Program::createCompute(mpDevice, kShaderFile, "accumulateSingle", defines, SlangCompilerFlags::TreatWarningsAsErrors);
        mpProgram[Precision::SingleCompensated] = Program::createCompute(
            mpDevice,
            kShaderFile,
            "accumulateSingleCompensated",
            defines,
            SlangCompilerFlags::FloatingPointModePrecise | SlangCompilerFlags::TreatWarningsAsErrors
        );
        mpVars = ProgramVars::create(mpDevice, mpProgram[mPrecisionMode]->getReflector());

        mSrcType = srcType;
    }

    if (!mpVars) mpVars = ProgramVars::create(mpDevice, mpProgram[mPrecisionMode]->getReflector());
    // Setup accumulation.
    prepareAccumulation(pRenderContext, mFrameDim.x, mFrameDim.y);

    // Set shader parameters.
    auto var = mpVars->getRootVar();
    var["PerFrameCB"]["gResolution"] = mFrameDim;
    var["PerFrameCB"]["gAccumCount"] = mFrameCount;
    var["PerFrameCB"]["gAccumulate"] = mEnabled;
    var["PerFrameCB"]["gMovingAverageMode"] = (mMaxFrameCount > 0);
    var["gCurFrame"] = pSrc;
    var["gOutputFrame"] = pDst;

    // Bind accumulation buffers. Some of these may be nullptr's.
    var["gLastFrameSum"] = mpLastFrameSum;
    var["gLastFrameCorr"] = mpLastFrameCorr;
    var["gLastFrameSumLo"] = mpLastFrameSumLo;
    var["gLastFrameSumHi"] = mpLastFrameSumHi;

    // Update the frame count.
    // The accumulation limit (mMaxFrameCount) has a special value of 0 (no limit) and is not supported in the SingleCompensated mode.
    if (mMaxFrameCount == 0 || mPrecisionMode == Precision::SingleCompensated || mFrameCount < mMaxFrameCount)
    {
        mFrameCount++;
    }

    // Run the accumulation program.
    auto pProgram = mpProgram[mPrecisionMode];
    FALCOR_ASSERT(pProgram);
    uint3 numGroups = div_round_up(uint3(mFrameDim.x, mFrameDim.y, 1u), pProgram->getReflector()->getThreadGroupSize());
    mpState->setProgram(pProgram);
    pRenderContext->dispatch(mpState.get(), mpVars.get(), numGroups);
}

void AccumulatePass::renderUI(Gui::Widgets& widget)
{
    // Controls for output size.
    // When output size requirements change, we'll trigger a graph recompile to update the render pass I/O sizes.
    if (widget.dropdown("Output size", mOutputSizeSelection))
        requestRecompile();
    if (mOutputSizeSelection == RenderPassHelpers::IOSize::Fixed)
    {
        if (widget.var("Size in pixels", mFixedOutputSize, 32u, 16384u))
            requestRecompile();
    }

    if (bool enabled = isEnabled(); widget.checkbox("Enabled", enabled))
        setEnabled(enabled);

    if (mEnabled)
    {
        if (widget.button("Reset", true))
            reset();

        widget.checkbox("Auto Reset", mAutoReset);
        widget.tooltip("Reset accumulation automatically upon scene changes and refresh flags.");
        if (widget.checkbox("Temporal reprojection", mTemporalReprojection)) reset();
        if (mTemporalReprojection)
        {
            if (widget.var("Reprojection history frames", mReprojectionHistoryLength, 2u, 64u)) reset();
            widget.text(mWasReprojecting ? (mWasStationary ? "Stationary: progressive accumulation." : "Moving: bounded reprojected history.") :
                "Reprojection inactive for this producer mode.");
        }

        if (!mWasReprojecting && widget.dropdown("Mode", mPrecisionMode))
        {
            // Reset accumulation when mode changes.
            reset();
        }

        if (!mWasReprojecting && mPrecisionMode != Precision::SingleCompensated)
        {
            // When mMaxFrameCount is nonzero, the accumulate pass will only compute the average of
            // up to that number of frames. Further frames will be accumulated in the exponential moving
            // average fashion, i.e. every next frame is blended with the history using the same weight.
            if (widget.var("Max Frames", mMaxFrameCount, 0u))
            {
                reset();
            }
            widget.tooltip("Maximum number of frames to accumulate before triggering overflow. 0 means infinite accumulation.");

            if (widget.dropdown("Overflow Mode", mOverflowMode))
            {
                reset();
            }
            widget.tooltip(
                "What to do after maximum number of frames are accumulated:\n"
                "  Stop: Stop accumulation and retain accumulated image.\n"
                "  Reset: Reset accumulation.\n"
                "  EMA: Switch to exponential moving average accumulation.\n"
            );
        }

        const std::string text = std::string("Frames accumulated ") + std::to_string(mFrameCount);
        widget.text(text);
    }
}

void AccumulatePass::setIScene(RenderContext* pRenderContext, const ref<IScene>& pScene)
{
    mUpdateFlagsConnection = {};
    mUpdateFlags = IScene::UpdateFlags::None;

    mpScene = std::move(pScene);
    if (mpScene) mUpdateFlagsConnection = mpScene->getUpdateFlagsSignal().connect([&](IScene::UpdateFlags flags) { mUpdateFlags |= flags; });
    releaseReprojection();

    // Reset accumulation when the scene changes.
    reset();
}

void AccumulatePass::setScene(RenderContext* pRenderContext, const ref<Scene>& pScene)
{
    setIScene(pRenderContext, ref<IScene>(pScene));
}

void AccumulatePass::onHotReload(HotReloadFlags reloaded)
{
    // Reset accumulation if programs changed.
    if (is_set(reloaded, HotReloadFlags::Program))
        reset();
}

void AccumulatePass::setEnabled(bool enabled)
{
    if (enabled != mEnabled)
    {
        mEnabled = enabled;
        reset();
    }
}

void AccumulatePass::reset()
{
    mFrameCount = 0;
    mHistoryValid = false;
    mWasStationary = false;
}

void AccumulatePass::releaseReprojection()
{
    mpReprojectionPass = nullptr; // Also releases the resources retained by shader bindings.
    for (uint32_t i = 0; i < 2; ++i) mpHistoryColor[i] = mpHistoryGeometry[i] = nullptr;
    mHistoryValid = false;
    mWasStationary = false;
}

void AccumulatePass::reproject(RenderContext* context, const RenderData& data)
{
    FALCOR_PROFILE(context, "TemporalReprojection");
    // Reuse the single-precision sum for static convergence. Moving history is
    // compact FP16, but it must never quantize or cap the stationary running sum.
    mpVars = nullptr;
    mpLastFrameCorr = mpLastFrameSumLo = mpLastFrameSumHi = nullptr;
    auto length = data.getTexture("historyLength");
    if (!mpReprojectionPass) mpReprojectionPass = ComputePass::create(mpDevice, "RenderPasses/AccumulatePass/Reproject.cs.slang", "main",
        DefineList{{"OUTPUT_HISTORY_LENGTH", length ? "1" : "0"}});
    if (mpReprojectionPass->getProgram()->addDefine("OUTPUT_HISTORY_LENGTH", length ? "1" : "0"))
        mpReprojectionPass->setVars(nullptr);
    if (!mpHistoryColor[0] || mpHistoryColor[0]->getWidth() != mFrameDim.x || mpHistoryColor[0]->getHeight() != mFrameDim.y)
    {
        for (uint32_t i = 0; i < 2; ++i)
        {
            const auto flags = ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess;
            mpHistoryColor[i] = mpDevice->createTexture2D(mFrameDim.x, mFrameDim.y, ResourceFormat::RGBA16Float, 1, 1, nullptr, flags);
            mpHistoryGeometry[i] = mpDevice->createTexture2D(mFrameDim.x, mFrameDim.y, ResourceFormat::RG32Uint, 1, 1, nullptr, flags);
        }
        mHistoryValid = false;
    }
    if (!mpLastFrameSum || mpLastFrameSum->getWidth() != mFrameDim.x || mpLastFrameSum->getHeight() != mFrameDim.y)
    {
        mpLastFrameSum = mpDevice->createTexture2D(mFrameDim.x, mFrameDim.y, ResourceFormat::RGBA32Float, 1, 1, nullptr,
            ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
        mWasStationary = false;
    }
    const uint32_t write = mHistoryRead ^ 1u;
    auto camera = mpScene->getCamera();
    const auto viewProjection = camera->getViewProjMatrixNoJitter();
    const bool stationary = !mHistoryValid || viewProjection == mHistoryViewProjection;
    auto root = mpReprojectionPass->getRootVar();
    root["PerFrameCB"]["gResolution"] = mFrameDim;
    root["PerFrameCB"]["gHistoryValid"] = mHistoryValid;
    root["PerFrameCB"]["gHistoryLimit"] = mReprojectionHistoryLength;
    root["PerFrameCB"]["gStationary"] = stationary;
    root["PerFrameCB"]["gStaticHistoryValid"] = mWasStationary && mHistoryValid;
    root["PerFrameCB"]["gInverseProjection"] = mul(camera->getViewMatrix(), inverse(camera->getViewProjMatrixNoJitter()));
    root["PerFrameCB"]["gPreviousFromCurrentView"] = mul(camera->getPrevViewMatrix(), inverse(camera->getViewMatrix()));
    root["gCurrent"] = data.getTexture(kInputChannel);
    root["gMotion"] = data.getTexture("motionVectors");
    root["gDepth"] = data.getTexture("depth");
    root["gNormal"] = data.getTexture("normal");
    root["gHistoryColor"] = mpHistoryColor[mHistoryRead];
    root["gHistoryGeometry"] = mpHistoryGeometry[mHistoryRead];
    root["gNextColor"] = mpHistoryColor[write];
    root["gNextGeometry"] = mpHistoryGeometry[write];
    root["gOutput"] = data.getTexture(kOutputChannel);
    root["gStaticSum"] = mpLastFrameSum;
    if (length) root["gHistoryLength"] = length;
    mpReprojectionPass->execute(context, uint3(mFrameDim, 1));
    mHistoryRead = write;
    mHistoryValid = true;
    mHistoryViewProjection = viewProjection;
    mWasStationary = stationary;
    mFrameCount = stationary ? mFrameCount + 1u : std::min(mFrameCount + 1u, mReprojectionHistoryLength);
}

void AccumulatePass::prepareAccumulation(RenderContext* pRenderContext, uint32_t width, uint32_t height)
{
    // Allocate/resize/clear buffers for intermedate data. These are different depending on accumulation mode.
    // Buffers that are not used in the current mode are released.
    auto prepareBuffer = [&](ref<Texture>& pBuf, ResourceFormat format, bool bufUsed)
    {
        if (!bufUsed)
        {
            pBuf = nullptr;
            return;
        }
        // (Re-)create buffer if needed.
        if (!pBuf || pBuf->getWidth() != width || pBuf->getHeight() != height)
        {
            pBuf = mpDevice->createTexture2D(
                width, height, format, 1, 1, nullptr, ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess
            );
            FALCOR_ASSERT(pBuf);
            reset();
        }
        // Clear data if accumulation has been reset (either above or somewhere else).
        if (mFrameCount == 0)
        {
            if (getFormatType(format) == FormatType::Float)
                pRenderContext->clearUAV(pBuf->getUAV().get(), float4(0.f));
            else
                pRenderContext->clearUAV(pBuf->getUAV().get(), uint4(0));
        }
    };

    prepareBuffer(
        mpLastFrameSum, ResourceFormat::RGBA32Float, mPrecisionMode == Precision::Single || mPrecisionMode == Precision::SingleCompensated
    );
    prepareBuffer(mpLastFrameCorr, ResourceFormat::RGBA32Float, mPrecisionMode == Precision::SingleCompensated);
    prepareBuffer(mpLastFrameSumLo, ResourceFormat::RGBA32Uint, mPrecisionMode == Precision::Double);
    prepareBuffer(mpLastFrameSumHi, ResourceFormat::RGBA32Uint, mPrecisionMode == Precision::Double);
}
