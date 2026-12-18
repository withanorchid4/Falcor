#include "LumenWorldCache.slang"
#ifndef CACHE_INDIRECT_ONLY
#define CACHE_INDIRECT_ONLY 0
#endif
#if !WC_SPLIT_VIEW
int3 wcCellOffset(uint key, uint3 origin)
{
    int3 offset = int3((wcCell(key) - origin) & 255u);
    return int3(offset.x >= 128 ? offset.x - 256 : offset.x,
                offset.y >= 128 ? offset.y - 256 : offset.y,
                offset.z >= 128 ? offset.z - 256 : offset.z);
}
#endif
uint wcParent(WCKey key)
{
    uint level = wcLevel(key);
    if (level >= 23u) return WC_INVALID;
#if WC_SPLIT_VIEW
    return wcSlot(wcPackKey(wcCell(key) >> 1, level + 1u, uint(key >> 59)), false);
#else
    uint3 origin = uint3(gWCSnappedCell) >> level;
    uint3 cell = origin + uint3(wcCellOffset(key, origin));
    return wcSlot(wcPackKey(cell >> 1u, level + 1u, key >> 29u), false);
#endif
}
uint2 wcPCG2D16(uint2 p)
{
    uint2 v = p * 1664525u + 1013904223u;
    v.x += v.y * 1664525u; v.y += v.x * 1664525u;
    v ^= v >> 16u;
    v.x += v.y * 1664525u; v.y += v.x * 1664525u;
    return v >> 16u;
}
float3 wcQuantize(float3 value, float random)
{
    float3 error = value * float3(1.f/64.f, 1.f/64.f, 1.f/32.f);
    error = asfloat(asuint(error) & ~0x007fffffu);
    return value + error * random;
}
// Official in-place Update: parent reads and eviction remain in this dispatch.
[numthreads(64, 1, 1)]
void resolve(uint3 id : SV_DispatchThreadID)
{
    uint slot = id.x;
    if (slot >= gWCSize) return;
    WCKey key = gWCKeys[slot];
    if (key == 0u) return;
    uint state = gWCState[slot];
    uint unused = state & 255u;
    uint history = (state >> 8u) & 255u;
    uint4 sum = gWCAccumulation[slot];
#if WC_SPLIT_VIEW
    float width = gWCMinCell * float(1u << wcLevel(key));
    int3 cell = wcCell(key);
    bool inA = all(abs(cell - int3(floor(gWCCamera / width))) <= int(gWCMaxCellOffset));
    bool inB = all(abs(cell - int3(floor(gWCCameraB / width))) <= int(gWCMaxCellOffset));
    bool outOfRange = !inA && !inB;
#else
    uint3 origin = uint3(gWCSnappedCell) >> wcLevel(key);
    bool outOfRange = any(abs(wcCellOffset(key, origin)) > int(gWCMaxCellOffset));
#endif
    if (sum.w > 0u && !outOfRange)
    {
        float3 lighting = float3(sum.xyz) / (float(sum.w) * 1000.f * gWCViewPreExposure);
        uint historySlot = slot;
        if (history == 0u)
        {
            uint parent = wcParent(key);
            if (parent != WC_INVALID)
            {
                uint parentHistory = (gWCState[parent] >> 8u) & 255u;
                if (parentHistory > 0u) { historySlot = parent; history = parentHistory; }
            }
        }
        history = min(history + 1u, gWCHistory);
        if (history > 1u) lighting = lerp(lighting, wcLoadLighting(historySlot), 1.f - 1.f/float(history));
        float random = float(wcPCG2D16(uint2(slot, gWCFrame)).x) / 65536.f;
        gWCLighting[slot] = float4(wcQuantize(lighting * gWCCachePreExposure, random), 0.f);
#if WC_NEAR_HIT
        // Share the key, sample count and history with the full radiance.
        float3 indirect = float3(gWCIndirectSum[slot]) / (float(sum.w) * 1000.f * gWCViewPreExposure);
        if (history > 1u) indirect = lerp(indirect, gWCIndirectLighting[historySlot].rgb / gWCCachePreExposure, 1.f - 1.f/float(history));
        gWCIndirectLighting[slot] = float4(wcQuantize(indirect * gWCCachePreExposure, random), 0.f);
#endif
    }
    unused = sum.w > 0u ? 0u : min(unused + 1u, 255u);
    if (outOfRange || unused >= gWCMaxAge)
    {
        gWCKeys[slot] = 0u;
        gWCState[slot] = 0u;
        gWCLighting[slot] = float4(0.f);
#if WC_NEAR_HIT
        gWCIndirectLighting[slot] = float4(0.f);
#endif
    }
    else
    {
        gWCState[slot] = unused | (history << 8u);
#if WC_SPLIT_VIEW
        if (wcLevel(key) == 0u && history > 0u)
        {
            if (inA) InterlockedAdd(gWCStats[0], 1u);
            if (inB) InterlockedAdd(gWCStats[1], 1u);
            if (inA && inB) InterlockedAdd(gWCStats[2], 1u);
            if (history > 1u) InterlockedAdd(gWCStats[3], 1u);
        }
#endif
#if WC_DEBUG_STATS
        InterlockedAdd(gWCStats[3], 1u);
#endif
    }
    if (sum.w > 0u) gWCAccumulation[slot] = uint4(0u);
#if WC_NEAR_HIT
    if (sum.w > 0u) gWCIndirectSum[slot] = uint3(0u);
#endif
}
[numthreads(8, 8, 1)]
void backprop(uint3 id : SV_DispatchThreadID)
{
    uint2 path = id.xy;
    if (any(path >= gWCPathDim)) return;
    for (uint i = 0; i < gWCMaxVertices; ++i)
    {
        uint2 coord = wcVertexCoord(path, i);
        if (gWCSortKey[coord] == 65535u) break;
        uint entry = gWCEntry[coord];
        if (entry == WC_INVALID) continue;
        float3 incoming = gWCContinuation[coord];
        if (i + 1u < gWCMaxVertices)
        {
            uint2 next = wcVertexCoord(path, i + 1u);
            if (gWCSortKey[next] != 65535u)
            {
                incoming = float3(0.f);
                uint nextEntry = gWCEntry[next];
#if CACHE_INDIRECT_ONLY
                // Direct at the next vertex is indirect here, even on a cache miss.
                incoming = gWCDirect[next];
                if (nextEntry != WC_INVALID) incoming += wcLoadLighting(nextEntry) * gWCViewPreExposure;
#else
                if (nextEntry != WC_INVALID)
                {
                    incoming = wcLoadLighting(nextEntry) * gWCViewPreExposure;
                    if (!any(incoming > 0.f)) incoming = gWCDirect[next];
                }
#endif
            }
        }
        float3 sample = gWCAlbedo[coord] * wcClampRadiance(incoming);
#if WC_NEAR_HIT
        // Save the indirect component before adding this vertex's local lighting.
        uint3 q = uint3(max(sample * 1000.f + .5f, float3(0.f)));
        if (q.x != 0u) InterlockedAdd(gWCIndirectSum[entry].x, q.x);
        if (q.y != 0u) InterlockedAdd(gWCIndirectSum[entry].y, q.y);
        if (q.z != 0u) InterlockedAdd(gWCIndirectSum[entry].z, q.z);
#endif
#if !CACHE_INDIRECT_ONLY
        sample += wcClampRadiance(gWCDirect[coord]);
#endif
        wcAccumulate(entry, sample, 1u);
    }
}
