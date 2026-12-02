/***************************************************************************
 # Copyright (c) 2015-23, NVIDIA CORPORATION. All rights reserved.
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
#include "ComputeContext.h"
#include "GFXAPI.h"
#include "Core/State/ComputeState.h"
#include "Core/Program/ProgramVars.h"
#include "Device.h"
#include "NativeHandleTraits.h"

#if FALCOR_HAS_D3D12
#include <d3d12sdklayers.h>
#endif

namespace Falcor
{
namespace
{
// GFX creates specialized D3D12 PSOs lazily inside dispatchCompute(). Its
// HRESULT alone does not expose DXIL/root-signature validation failures, and
// D3D12's debug output is not automatically forwarded to the Falcor log.
void logComputeDispatchDiagnostics(Device* pDevice)
{
#if FALCOR_HAS_D3D12
    if (pDevice->getType() != Device::Type::D3D12) return;
    auto pNativeDevice = pDevice->getNativeHandle().as<ID3D12Device*>();
    Slang::ComPtr<ID3D12InfoQueue> queue;
    if (FAILED(pNativeDevice->QueryInterface(IID_PPV_ARGS(queue.writeRef()))))
    {
        logError("D3D12 compute dispatch failed; enable --enable-debug-layer to capture PSO/DXIL validation messages.");
        return;
    }
    const UINT64 count = queue->GetNumStoredMessagesAllowedByRetrievalFilter();
    logError("D3D12 compute dispatch failed; {} stored debug-layer message(s) follow (including deferred PSO validation).", count);
    for (UINT64 i = 0; i < count; ++i)
    {
        SIZE_T size = 0;
        if (FAILED(queue->GetMessage(i, nullptr, &size))) continue;
        std::vector<uint8_t> storage(size);
        auto message = reinterpret_cast<D3D12_MESSAGE*>(storage.data());
        if (SUCCEEDED(queue->GetMessage(i, message, &size)))
            logError("D3D12 message id={} severity={}: {}", uint32_t(message->ID), uint32_t(message->Severity), message->pDescription);
    }
#endif
}
} // namespace
ComputeContext::ComputeContext(Device* pDevice, gfx::ICommandQueue* pQueue) : CopyContext(pDevice, pQueue)
{
    bindDescriptorHeaps(); // TODO: Should this be done here?
}

ComputeContext::~ComputeContext() {}

void ComputeContext::dispatch(ComputeState* pState, ProgramVars* pVars, const uint3& dispatchSize)
{
    pVars->prepareDescriptorSets(this);

    auto computeEncoder = mpLowLevelData->getComputeCommandEncoder();
    FALCOR_GFX_CALL(computeEncoder->bindPipelineWithRootObject(pState->getCSO(pVars)->getGfxPipelineState(), pVars->getShaderObject()));
    const auto dispatchResult = computeEncoder->dispatchCompute((int)dispatchSize.x, (int)dispatchSize.y, (int)dispatchSize.z);
    if (SLANG_FAILED(dispatchResult))
    {
        logComputeDispatchDiagnostics(mpDevice);
        gfxReportError("GFX", "computeEncoder->dispatchCompute", dispatchResult);
    }
    mCommandsPending = true;
}

void ComputeContext::dispatchIndirect(ComputeState* pState, ProgramVars* pVars, const Buffer* pArgBuffer, uint64_t argBufferOffset)
{
    pVars->prepareDescriptorSets(this);
    resourceBarrier(pArgBuffer, Resource::State::IndirectArg);

    auto computeEncoder = mpLowLevelData->getComputeCommandEncoder();
    FALCOR_GFX_CALL(computeEncoder->bindPipelineWithRootObject(pState->getCSO(pVars)->getGfxPipelineState(), pVars->getShaderObject()));
    FALCOR_GFX_CALL(computeEncoder->dispatchComputeIndirect(pArgBuffer->getGfxBufferResource(), argBufferOffset));
    mCommandsPending = true;
}

void ComputeContext::clearUAV(const UnorderedAccessView* pUav, const float4& value)
{
    resourceBarrier(pUav->getResource(), Resource::State::UnorderedAccess);

    auto resourceEncoder = mpLowLevelData->getResourceCommandEncoder();
    gfx::ClearValue clearValue = {};
    memcpy(clearValue.color.floatValues, &value, sizeof(float) * 4);
    resourceEncoder->clearResourceView(pUav->getGfxResourceView(), &clearValue, gfx::ClearResourceViewFlags::FloatClearValues);
    mCommandsPending = true;
}

void ComputeContext::clearUAV(const UnorderedAccessView* pUav, const uint4& value)
{
    resourceBarrier(pUav->getResource(), Resource::State::UnorderedAccess);

    auto resourceEncoder = mpLowLevelData->getResourceCommandEncoder();
    gfx::ClearValue clearValue = {};
    memcpy(clearValue.color.uintValues, &value, sizeof(uint32_t) * 4);
    resourceEncoder->clearResourceView(pUav->getGfxResourceView(), &clearValue, gfx::ClearResourceViewFlags::None);
    mCommandsPending = true;
}

void ComputeContext::clearUAVCounter(const ref<Buffer>& pBuffer, uint32_t value)
{
    if (pBuffer->getUAVCounter())
    {
        resourceBarrier(pBuffer->getUAVCounter().get(), Resource::State::UnorderedAccess);

        auto resourceEncoder = mpLowLevelData->getResourceCommandEncoder();
        gfx::ClearValue clearValue = {};
        clearValue.color.uintValues[0] = clearValue.color.uintValues[1] = clearValue.color.uintValues[2] = clearValue.color.uintValues[3] =
            value;
        resourceEncoder->clearResourceView(
            pBuffer->getUAVCounter()->getUAV()->getGfxResourceView(), &clearValue, gfx::ClearResourceViewFlags::None
        );
        mCommandsPending = true;
    }
}

void ComputeContext::submit(bool wait)
{
    CopyContext::submit(wait);
    mpLastBoundComputeVars = nullptr;
}
} // namespace Falcor
