// This software contains source code provided by NVIDIA Corporation.
// SDK remains unmodified and is deployed by CMake from a pinned release.
#ifndef FALCOR_SHARC_CACHE
#define FALCOR_SHARC_CACHE
#include "CommonScaleDiagnostics.slangh"
#define SHARC_MATERIAL_DEMODULATION 1
// The SDK propagates this field to previous vertices (also on resampling)
// without depositing it in the current voxel. Queries add local light in FG.
#if SHARC_UPDATE && defined(CACHE_INDIRECT_ONLY) && CACHE_INDIRECT_ONLY
#define SHARC_SEPARATE_EMISSIVE 1
#else
#define SHARC_SEPARATE_EMISSIVE 0
#endif
#define SHARC_ENABLE_RESPONSIVE_LIGHTING 0
#define SHARC_ENABLE_GLSL 0
#include "SHARC/SharcCommon.h"
cbuffer SharcCB
{
    uint gSharcSize;
    uint gSharcDownsample;
    uint gSharcBounces;
    uint gSharcHistory;
    uint gSharcFrame;
    float gSharcScale;
    float gSharcLevelBias;
    float2 gSharcPixelOffset;
    float3 gSharcCamera;
    float3 gSharcPreviousCamera;
};
RWStructuredBuffer<HashGridKey> gSharcHash;
RWStructuredBuffer<SharcAccumulationData> gSharcAccum;
RWStructuredBuffer<SharcPackedData> gSharcResolved;
RWStructuredBuffer<uint> gSharcStats; // queries, hits, occupied, nonfinite
SharcParameters sharcParameters()
{
    SharcParameters p;
    p.hashGridParameters.cameraPosition = gSharcCamera;
    p.hashGridParameters.logarithmBase = 2.f;
    p.hashGridParameters.sceneScale = gSharcScale;
    // SDK level>=1: bias=2-log2(first), scale=first/(2*min) gives
    // min*2^max(0,floor(log2(2*r/first))). SDK position bias stays native.
    p.hashGridParameters.levelBias = gSharcLevelBias;
    p.hashGridData.capacity = gSharcSize;
    p.hashGridData.hashEntriesBuffer = gSharcHash;
    p.accumulationBuffer = gSharcAccum;
    p.resolvedBuffer = gSharcResolved;
    p.radianceScale = 1000.f;
    return p;
}
SharcHitData sharcHit(float3 p, float3 n, float3 diffuseAlbedo)
{
    SharcHitData h;
    h.positionWorld = p; h.normalWorld = n;
#if SHARC_SEPARATE_EMISSIVE
    h.emissive = float3(0.f);
#endif
    // RTXGI sample demodulation for Lambert (specular F0=0):
    // max(diffuse,.05) + max(F0,.02)*luma(F0+(1-F0)/21).
    h.materialDemodulation = max(diffuseAlbedo, .05f) + .02f / 21.f;
    return h;
}
bool sharcLookup(SharcHitData hitData, out float3 radiance)
{
    uint nativeLevel = HashGridGetLevel(hitData.positionWorld + float3(1e-4f), sharcParameters().hashGridParameters);
    commonScaleRecord(nativeLevel-1u);
    InterlockedAdd(gSharcStats[0], 1u);
    bool hit = SharcGetCachedRadiance(sharcParameters(), hitData, radiance, false);
    if (hit) InterlockedAdd(gSharcStats[1], 1u);
    return hit;
}
#endif
