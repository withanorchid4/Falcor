#include "LumenWorldCache.slang"
#ifndef CACHE_INDIRECT_ONLY
#define CACHE_INDIRECT_ONLY 0
#endif
#ifndef WC_STORE_INCIDENT
#define WC_STORE_INCIDENT 0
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
    uint3 cell = origin + uint3(wcCellOffset(uint(key), origin));
    return wcSlot(wcPackKey(cell >> 1u, level + 1u, uint(key) >> 29u), false);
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
#if WC_ADAPTIVE
// The first 16 vertices per bin contribute the first and second log-light moments.
// One atomic add suffices: 16*255 fits in 12 bits, 16*255^2 in 20.
void wcRecordVariance(uint slot, uint index, uint2 coord, float3 indirect, bool child)
{
    if (index >= 16u || (child && gWCMixedVariance == 0.f)) return;
    float3 direct = max(gWCDirect[coord] - gWCEmissive[coord], 0.f) / gWCViewPreExposure;
    float light = log2(1.f + dot(direct, float3(.2126f,.7152f,.0722f)));
    uint q = uint(min(round(light * 24.f),255.f));
    InterlockedAdd(gWCAdaptiveMoments[slot], q | ((q * q) << 12));

    // The atomic sample count elects just one writer per slot. Keep one geometry
    // observation per update and a running indirect estimate for rare mixed hits.
    if (index != 0u) return;
    if (!child)
    {
        uint oct = gWCSortKey[coord];
        float3 normal = wcUnpackDirection(((oct & 255u) << 8) | ((oct & 0xff00u) << 16) | 0x00800080u);
        uint old = gWCAdaptiveHistory[slot].y;
        float3 mean = float3((old >> uint3(0,10,20)) & 1023u) / 511.f - 1.f;
        mean = old == 0u ? normal : lerp(mean, normal, .0625f);
        uint3 n = uint3(round(saturate(mean * .5f + .5f) * 1022.f));
        gWCAdaptiveHistory[slot].y = n.x | (n.y << 10) | (n.z << 20);
    }
#if !WC_NEAR_HIT
    // Explicit near-hit mode already accumulates all indirect samples.
    if (gWCMixedVariance > 0.f)
    {
        uint age = min((gWCState[slot] >> 8u) + 1u, gWCHistory);
        float3 sample = indirect * (gWCCachePreExposure / gWCViewPreExposure);
        if (age > 1u) sample = lerp(gWCIndirectLighting[slot].rgb, sample, 1.f / float(age));
        float random = float(wcPCG2D16(uint2(slot, gWCFrame)).x) / 65536.f;
        gWCIndirectLighting[slot] = float4(wcQuantize(sample, random), 0.f);
    }
#endif
}

uint wcUpdateVariance(uint slot, uint previousFlags, uint count, bool child, bool fresh, uint distanceLOD)
{
    if (child && gWCMixedVariance == 0.f) return 0u;
    uint batch = gWCAdaptiveMoments[slot];
    gWCAdaptiveMoments[slot] = 0u;
    float samples = float(min(count,16u));
    float light = float(batch & 4095u) / (24.f * samples);
    float within = max(float(batch >> 12) / (576.f * samples) - light * light, 0.f);

    // Merge each batch's internal variance and the shift in its mean.
    uint2 old = gWCAdaptiveHistory[slot];
    float mean = f16tof32(old.x & 65535u);
    float variance = f16tof32(old.x >> 16);
    float weight = fresh ? 1.f : .0625f;
    float delta = light - mean;
    mean += weight * delta;
    variance = (1.f - weight) * (variance + weight * delta * delta) + weight * within;
    gWCAdaptiveHistory[slot].x = f32tof16(mean) | (f32tof16(variance) << 16);

    uint prevDepth = previousFlags & kWCDepthMask;
    float mixedThreshold = gWCMixedVariance * ((previousFlags & kWCMixed) != 0u ? .75f : 1.f);
    uint mixed = mixedThreshold > 0.f && variance > mixedThreshold ? kWCMixed : 0u;
    if (child) return mixed;
    uint maxDepth = min(gWCAdaptiveLevels, uint(max(0, gWCBaseReduction + int(distanceLOD))));
    if (maxDepth == 0u) return 0u;
    float3 meanNormal = float3((old.y >> uint3(0,10,20)) & 1023u) / 511.f - 1.f;
    float2 v = float2(variance, saturate(1.f - dot(meanNormal,meanNormal)));
    float2 hysteresis = float2(prevDepth >= min(3u,maxDepth) ? .35f : 1.f, prevDepth > 0u ? .35f : 1.f);
    bool2 split = (gWCVarianceThreshold > 0.f) & (v > gWCVarianceThreshold * hysteresis);
    if (split.x)
    {
        // Moderate contrast rarely justifies the full number of sparse cells.
        // The lower return threshold avoids switching depth around an edge.
        float strong = gWCVarianceThreshold.x * (prevDepth == maxDepth ? 4.f : 6.f);
        uint depth = variance > strong ? maxDepth : min(3u,maxDepth);
        return depth | mixed;
    }
    return split.y ? min(maxDepth, 2u) : 0u;
}

// Only one vertex per touched slot survives the election in backprop. Reuse
// the path textures as a sparse work list, so the full-table pass stays cheap.
void wcRefineSlot(uint slot, bool child)
{
    if (slot == WC_INVALID) return;
    WCKey key = gWCKeys[slot];
    uint flags = uint(key >> 56);
    uint history = gWCState[slot] >> 8u;
    uint next = wcUpdateVariance(slot, flags, gWCAccumulation[slot].w, child, history == 0u, wcLevel(uint(key)));
    if (child && history + 1u >= min(3u,gWCHistory)) next |= kWCReady;
    if (flags != next) gWCKeys[slot] = ((key << 8u) >> 8u) | (WCKey(next) << 56u);
}
[numthreads(8, 8, 1)]
void refine(uint3 id : SV_DispatchThreadID)
{
    if (id.x >= gWCPathDim.x || id.y >= gWCPathDim.y * gWCMaxVertices) return;
    if (gWCSortKey[id.xy] == 65535u) return;
    // Separate parent and child waves. Each lane handles at most one slot.
    bool child = id.z != 0u;
    wcRefineSlot(child ? gWCChildEntry[id.xy] : gWCEntry[id.xy], child);
}
#endif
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
    bool outOfRange = any(abs(wcCellOffset(uint(key), origin)) > int(gWCMaxCellOffset));
#endif
#if WC_ADAPTIVE
    bool child = (uint(key >> 32) & kWCChildMask) != 0;
    uint flags = uint(key >> 56);
#endif
    if (sum.w > 0u && !outOfRange)
    {
        float3 lighting = float3(sum.xyz) / (float(sum.w) * 1000.f * gWCViewPreExposure);
        uint historySlot = slot;
        if (history == 0u
#if WC_ADAPTIVE
            && !child // Coarse histories are precisely the signal we are trying to separate.
#endif
        )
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
#if WC_ADAPTIVE
        gWCAdaptiveHistory[slot] = uint2(0u);
#endif
        gWCKeys[slot] = 0u;
        gWCState[slot] = 0u;
        gWCLighting[slot] = float4(0.f);
#if WC_NEAR_HIT || WC_ADAPTIVE
        gWCIndirectLighting[slot] = float4(0.f);
#endif
    }
    else
    {
        gWCState[slot] = unused | (history << 8u);
#if WC_ADAPTIVE
        if (gWCAdaptiveStats != 0u)
        {
            InterlockedAdd(gWCStats[child ? 2u : 0u], 1u);
            if (!child && (flags & kWCDepthMask) != 0u) InterlockedAdd(gWCStats[1], 1u);
        }
#endif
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
#if WC_ADAPTIVE
                uint nextChild = gWCChildEntry[next];
                if ((nextChild & kWCUnready) == 0u) nextEntry = nextChild;
#endif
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
        float3 incident = wcClampRadiance(incoming);
        float3 indirect = gWCAlbedo[coord] * incident;
        float3 sample = indirect;
#if WC_NEAR_HIT
        // The auxiliary channel complements the main one. An indirect-only main
        // cache needs the direct term for reflections without local shading.
#if CACHE_INDIRECT_ONLY
        float3 secondary = wcClampRadiance(gWCDirect[coord]);
#elif WC_STORE_INCIDENT
        // UE hit lighting applies the actual hit material after lookup.
        float3 secondary = incident;
#else
        // Legacy near hits use outgoing diffuse radiance, including the cached albedo.
        float3 secondary = sample;
#endif
        uint3 q = uint3(max(secondary * 1000.f + .5f, float3(0.f)));
        if (q.x != 0u) InterlockedAdd(gWCIndirectSum[entry].x, q.x);
        if (q.y != 0u) InterlockedAdd(gWCIndirectSum[entry].y, q.y);
        if (q.z != 0u) InterlockedAdd(gWCIndirectSum[entry].z, q.z);
#endif
#if !CACHE_INDIRECT_ONLY
        sample += wcClampRadiance(gWCDirect[coord]);
#endif
        uint index = wcAccumulate(entry, sample);
#if WC_ADAPTIVE
        // A path is owned by one thread. Once this vertex has supplied its
        // incoming estimate to the previous vertex, its index can be recycled.
        gWCEntry[coord] = index == 0u ? entry : WC_INVALID;
        wcRecordVariance(entry, index, coord, indirect, false);
        uint child = gWCChildEntry[coord];
        if (child != WC_INVALID)
        {
            child &= ~kWCUnready;
            uint childIndex = wcAccumulate(child, sample);
            gWCChildEntry[coord] = childIndex == 0u ? child : WC_INVALID;
            wcRecordVariance(child, childIndex, coord, indirect, true);
#if WC_NEAR_HIT
            if (q.x != 0u) InterlockedAdd(gWCIndirectSum[child].x, q.x);
            if (q.y != 0u) InterlockedAdd(gWCIndirectSum[child].y, q.y);
            if (q.z != 0u) InterlockedAdd(gWCIndirectSum[child].z, q.z);
#endif
        }
#endif
    }
}
