// UE ue5-main f914da43 World Cache diffuse adaptation. Scene units are meters.
// Keep official packed keys, fixed-point accumulation and in-place history update.
#ifndef FALCOR_WORLD_CACHE
#define FALCOR_WORLD_CACHE
#ifndef WC_SPLIT_VIEW
#define WC_SPLIT_VIEW 0
#endif
#ifndef WC_NEAR_HIT
#define WC_NEAR_HIT 0
#endif
#include "CommonScaleDiagnostics.slangh"
#ifndef WC_DEBUG_STATS
#define WC_DEBUG_STATS 0
#endif
cbuffer WorldCacheCB
{
    uint gWCSize;
    uint gWCDownsample;
    uint gWCBounces;
    uint gWCHistory;
    uint gWCMaxAge;
    uint gWCFilter;
    float gWCMinCell;
    float gWCMaxIntensity;
    float3 gWCCamera; // cache origin (held while frozen)
    float gWCDistanceScaleSq;
    float3 gWCSnappedCamera;
    uint gWCFrame;
    int3 gWCSnappedCell;
    uint gWCMaxCellOffset;
    uint2 gWCPathDim;
    uint gWCMaxVertices;
    float gWCContinueProbability;
    float gWCViewPreExposure;
    float gWCCachePreExposure;
    float gWCTraceDistance;
#if WC_SPLIT_VIEW
    float3 gWCCameraB; // Frozen cache anchor, independent of the live secondary eye.
    float3 gWCViewB;
    float3 gWCForwardB;
#endif
#if WC_NEAR_HIT
    float gWCNearHitDistance;
#endif
};
#if WC_NEAR_HIT
RWBuffer<float4> gWCIndirectLighting;
RWStructuredBuffer<uint3> gWCIndirectSum;
#endif
#if WC_SPLIT_VIEW
typedef uint64_t WCKey;
#else
typedef uint WCKey;
#endif
RWStructuredBuffer<WCKey> gWCKeys;
RWBuffer<uint> gWCState; // R16_UINT: low8 unused frames, high8 accumulated frames
RWBuffer<float4> gWCLighting; // typed R11G11B10; fixed cache pre-exposure, no history in w
RWStructuredBuffer<uint4> gWCAccumulation; // RGB fixed-point (scale 1000), sample count
RWStructuredBuffer<uint> gWCStats;
Texture2D<float4> gWCBlueNoise;
TextureCube<float4> gWCSkyCube;
SamplerState gWCSkySampler;
static const uint WC_INVALID = 0xffffffffu;
uint wcHash(uint key)
{
    uint h = key + 374761393u;
    h = 668265263u * ((h << 17) | (h >> 15));
    h = 2246822519u * (h ^ (h >> 15));
    h = 3266489917u * (h ^ (h >> 13));
    return h ^ (h >> 16);
}
#if WC_SPLIT_VIEW
// Two disjoint windows cannot safely unwrap the same 8-bit coordinates.
// Use signed 18-bit cells and reject out-of-domain coordinates instead of wrapping.
WCKey wcPackKey(int3 cell, uint level, uint face)
{
    if (any(cell < -131072) || any(cell > 131071)) return WCKey(0);
    uint3 bits = uint3(cell) & 0x3ffffu;
    return WCKey(bits.x) | (WCKey(bits.y) << 18) | (WCKey(bits.z) << 36)
        | (WCKey(level) << 54) | (WCKey(face) << 59);
}
int3 wcCell(WCKey key)
{
    return int3(uint(key), uint(key >> 18), uint(key >> 36)) << 14 >> 14;
}
uint wcLevel(WCKey key) { return uint(key >> 54) & 31u; }
#else
uint wcPackKey(uint3 cell, uint level, uint face)
{
    return (cell.x & 255u) | ((cell.y & 255u) << 8) | ((cell.z & 255u) << 16) | (level << 24) | (face << 29);
}
uint3 wcCell(uint key) { return uint3(key, key >> 8, key >> 16) & 255u; }
uint wcLevel(uint key) { return (key >> 24) & 31u; }
#endif
WCKey wcKey(float3 p, float3 n)
{
    float3 biased = p + float3(.0001f);
    float3 relative = biased - gWCCamera;
    float distanceSq = dot(relative, relative);
#if WC_SPLIT_VIEW
    float3 other = biased - gWCCameraB;
    distanceSq = min(distanceSq, dot(other, other));
#endif
    uint level = uint(clamp(.5f * log2(max(distanceSq * gWCDistanceScaleSq, 1e-30f)), 0.f, 23.f));
    commonScaleRecord(level);
#if !WC_SPLIT_VIEW
    uint3 finest = uint3(gWCSnappedCell) + uint3(int3(floor((biased - gWCSnappedCamera) / gWCMinCell)));
#endif
    float3 a = abs(n);
    uint axis = a.x >= a.y && a.x >= a.z ? 0u : (a.y >= a.z ? 1u : 2u);
    uint face = axis * 2u + (n[axis] < 0.f ? 2u : 1u);
#if WC_SPLIT_VIEW
    return wcPackKey(int3(floor(biased / (gWCMinCell * float(1u << level)))), level, face);
#else
    return wcPackKey(finest >> level, level, face);
#endif
}
uint wcSlot(WCKey key, bool insert)
{
#if WC_SPLIT_VIEW
    if (!key) return WC_INVALID;
    uint index = wcHash(uint(key) ^ wcHash(uint(key >> 32))) >> 12;
#else
    uint index = wcHash(key) >> 12; // official high-bit mapping, 2^20 entries
#endif
    for (uint i = 0; i < 4; ++i)
    {
        uint slot = (index + i) & (gWCSize - 1u);
        if (gWCKeys[slot] == key) return slot;
    }
    if (insert)
    {
        for (uint i = 0; i < 4; ++i)
        {
            uint slot = (index + i) & (gWCSize - 1u);
            WCKey old;
            InterlockedCompareExchange(gWCKeys[slot], WCKey(0), key, old);
            if (old == 0u || old == key) return slot;
        }
#if WC_DEBUG_STATS
        InterlockedAdd(gWCStats[2], 1u);
#endif
    }
    return WC_INVALID;
}
float3 wcLoadLighting(uint slot) { return gWCLighting[slot].rgb / gWCCachePreExposure; }
bool wcLookupValid(float3 p, float3 n, out float3 radiance)
{
#if WC_DEBUG_STATS
    InterlockedAdd(gWCStats[0], 1u);
#endif
    uint slot = wcSlot(wcKey(p, n), false);
    radiance = float3(0.f);
    if (slot == WC_INVALID) return false;
#if WC_DEBUG_STATS
    InterlockedAdd(gWCStats[1], 1u);
#endif
    radiance = wcLoadLighting(slot);
    return true; // Official validity is key existence, including new or black entries.
}
float3 wcLookup(float3 p, float3 n)
{
    float3 result;
    wcLookupValid(p, n, result);
    return result;
}
bool wcLookupFiltered(float3 p, float3 n, float2 random, out float3 radiance)
{
    float width = gWCMinCell * exp2(float(wcLevel(wcKey(p, n))));
    float3 t = normalize(cross(abs(n.z) < .999f ? float3(0,0,1) : float3(0,1,0), n));
    float3 offset = (t * (random.x - .5f) + cross(n,t) * (random.y - .5f)) * width;
    if (wcLookupValid(p + offset, n, radiance)) return true;
    return wcLookupValid(p, n, radiance);
}
float3 wcClampRadiance(float3 value)
{
    float peak = max(value.x, max(value.y, value.z));
    return peak > gWCMaxIntensity ? value * (gWCMaxIntensity / peak) : value;
}
void wcAccumulate(uint slot, float3 value, uint count)
{
    if (slot == WC_INVALID) return;
    uint3 q = uint3(max(value * 1000.f + .5f, float3(0.f)));
    if (q.x != 0u) InterlockedAdd(gWCAccumulation[slot].x, q.x);
    if (q.y != 0u) InterlockedAdd(gWCAccumulation[slot].y, q.y);
    if (q.z != 0u) InterlockedAdd(gWCAccumulation[slot].z, q.z);
    InterlockedAdd(gWCAccumulation[slot].w, count);
}
uint3 wcPCG16(uint3 v)
{
    v = v * 1664525u + 1013904223u;
    v.x += v.y*v.z; v.y += v.z*v.x; v.z += v.x*v.y;
    v.x += v.y*v.z; v.y += v.z*v.x; v.z += v.x*v.y;
    return v >> 16u;
}
uint3 wcPCG32(uint3 v)
{
    v = v * 1664525u + 1013904223u;
    v.x += v.y*v.z; v.y += v.z*v.x; v.z += v.x*v.y;
    v ^= v >> 16u;
    v.x += v.y*v.z; v.y += v.z*v.x; v.z += v.x*v.y;
    return v;
}
float3 wcRandom16(uint2 path, uint vertex, uint dimension)
{
    return float3(wcPCG16(uint3(path, (gWCFrame * gWCBounces + vertex) * 5u + dimension))) / 65536.f;
}
float3 wcRandom32(uint2 path, uint vertex, uint dimension)
{
    return float3(wcPCG32(uint3(path, (gWCFrame * gWCBounces + vertex) * 5u + dimension)) >> 8u) * (1.f/16777216.f);
}
// Official per-vertex SoA layout. y is stacked using the active path height.
RWStructuredBuffer<uint> gWCLightGridCount;
RWStructuredBuffer<uint> gWCLightGridIndices;
cbuffer WorldCacheLightGridCB { float3 gWCLightGridOrigin; };
uint wcLightCell(float3 position)
{
    float3 relative=position-gWCLightGridOrigin;
    float distance=max(abs(relative.x),max(abs(relative.y),abs(relative.z)));
    uint level=distance<=16.f?0u:uint(ceil(log2(distance/16.f)));
    if(level>=8u) return WC_INVALID;
    float extent=16.f*exp2(float(level));
    uint3 cell=uint3(clamp(floor(16.f*(relative+extent)/(2.f*extent)),0.f,15.f));
    return cell.x+16u*(cell.y+16u*(cell.z+16u*level));
}
RWTexture2D<float> gWCHitT;
RWTexture2D<uint> gWCSortKey;
RWTexture2D<uint4> gWCHitRay;
RWTexture2D<float3> gWCContinuation;
RWTexture2D<uint> gWCEntry;
RWTexture2D<float3> gWCAlbedo;
RWTexture2D<uint> gWCNormal;
RWTexture2D<float3> gWCEmissive;
RWTexture2D<float3> gWCDirect;
RWTexture2D<uint4> gWCLastRay;
RWTexture2D<uint> gWCLastVertex;
uint2 wcVertexCoord(uint2 path, uint vertex) { return path + uint2(0, vertex * gWCPathDim.y); }
uint wcPackDirection(float3 n)
{
    n /= abs(n.x) + abs(n.y) + abs(n.z);
    float2 v = n.xy;
    if (n.z < 0.f) v = (1.f - abs(v.yx)) * float2(v.x >= 0.f ? 1.f : -1.f, v.y >= 0.f ? 1.f : -1.f);
    uint2 q = uint2(round(clamp(v, -1.f, 1.f) * 32767.f) + 32767.f);
    return q.x | (q.y << 16);
}
float3 wcUnpackDirection(uint q)
{
    float2 v = (float2(q & 65535u, q >> 16u) - 32767.f) / 32767.f;
    float3 n = float3(v, 1.f - abs(v.x) - abs(v.y));
    float t = max(-n.z, 0.f);
    n.xy += float2(n.x >= 0.f ? -t : t, n.y >= 0.f ? -t : t);
    return normalize(n);
}
uint4 wcPackRay(float3 origin, float3 direction) { return uint4(asuint(origin), wcPackDirection(direction)); }
float3 wcRayOrigin(uint4 ray) { return asfloat(ray.xyz); }
float3 wcBiasedOrigin(float3 p, float3 n, float3 d, float2 bias)
{
    return p + n * (1.f - saturate(dot(n,d))) * bias.y + d * bias.x;
}
#endif
