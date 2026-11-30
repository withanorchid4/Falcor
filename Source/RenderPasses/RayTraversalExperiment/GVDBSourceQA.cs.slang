// NVIDIA(R) GVDB VOXELS
// Copyright 2017 NVIDIA Corporation
// SPDX-License-Identifier: Apache-2.0
// Source-core QA: rays use world coordinates, exactly as production Trace.
#include "Common.slang"
#include "GVDBSource.slang"
struct GVDBSourceQARay { float4 origin; float4 direction; };
StructuredBuffer<GVDBSourceQARay> qaRays;
RWTexture2D<float4> qaResult;
cbuffer QACB { uint count; };
[numthreads(64, 1, 1)]
void main(uint3 id : SV_DispatchThreadID)
{
    if (id.x < count)
        qaResult[uint2(id.x, 0)] = gvdbSourceTraverse(qaRays[id.x].origin.xyz, qaRays[id.x].direction.xyz);
}
