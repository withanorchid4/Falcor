// Port of Embark kajiya ircache at 9fdec0f074f9f822d395f9cfd041b58749e32303.
// Copyright (c) 2019 Embark Studios. MIT; full notice: external/kajiya/LICENSE-MIT.
// Native layout: RGB L1 SH, 16 reservoirs, four float4 planes per entry.
#ifndef FALCOR_KAJIYA_CACHE
#define FALCOR_KAJIYA_CACHE
#include "CommonScaleDiagnostics.slangh"
#ifndef KAJIYA_DIAGNOSTICS
#define KAJIYA_DIAGNOSTICS 0
#endif
static const uint KJ_CAPACITY = 65536;
static const uint KJ_RECYCLED = 0x08000001u;
RWByteAddressBuffer gKjMeta; // byte offsets 0 frozen active, 8 high water, 12 allocated
RWByteAddressBuffer gKjGrid;
RWStructuredBuffer<uint> gKjCell, gKjLife, gKjPool, gKjVotes, gKjActive, gKjReady;
RWStructuredBuffer<float4> gKjSpatial, gKjProposal, gKjSH, gKjAux;
RWStructuredBuffer<uint> gKjStats; // queries, ready hits, alloc failures, nonfinite, ready count, access, validation, fresh
cbuffer KajiyaCB
{
    float3 gKjCenter;
    uint gKjFrame;
    uint gKjLinearSH;
    uint gKjMutationEnabled;
    uint gKjCommonScale;
    float gKjMinCell;
    float gKjFirstRadius;
    uint gKjUpdateStride;
    uint gKjFreshSamples;
    uint gKjValidationSamples;
    int4 gKjOrigin[12];
    int4 gKjScroll[12];
}
uint kjHash(uint x)
{
    x += x << 10u; x ^= x >> 6u; x += x << 3u; x ^= x >> 11u; x += x << 15u; return x;
}
uint kjNext(inout uint r) { uint v = r; r = kjHash(r); return v; }
float kjRandom(inout uint r) { return asfloat((kjNext(r) & 0x007fffffu) | 0x3f800000u) - 1.f; }
float kjDiameter(uint c) { return gKjMinCell * (1u << c); }
bool kjUpdateSelected(uint entry) { return entry % gKjUpdateStride == gKjFrame % gKjUpdateStride; }
uint kjCascade(float3 p)
{
    if (gKjCommonScale != 0u)
        return uint(max(0.f, floor(log2(max(2.f*distance(p,gKjCenter)/gKjFirstRadius,1e-30f)))));
    float3 q = abs((p - gKjCenter) / .02f);
    return uint(clamp(ceil(max(0.f, log2(max(q.x, max(q.y, q.z)) / 15.f))), 0.f, 11.f));
}
uint kjCellIndex(uint3 p, uint c) { return p.x + 32u * p.y + 1024u * p.z + 32768u * c; }
uint kjCoord(float3 p, float3 n, out uint c, out uint3 coord)
{
    c = kjCascade(p);
    commonScaleRecord(c);
    coord = 0u;
    if (gKjCommonScale != 0u && c >= 12u) return 0xffffffffu;
    int3 local = int3(floor((p + n * kjDiameter(c) * .5f) / kjDiameter(c))) - gKjOrigin[c].xyz;
    // Never alias an out-of-range shared-scale query onto a border cell.
    if (gKjCommonScale != 0u && (any(local < 0) || any(local > 31))) return 0xffffffffu;
    coord = uint3(clamp(local, int3(0), int3(31)));
    return kjCellIndex(coord, c);
}
float4 kjPack(float3 p, float3 n)
{
    uint3 q = uint3(saturate(n * .5f + .5f) * float3(2047,1023,2047) + .5f);
    return float4(p, asfloat(q.x | (q.y << 11u) | (q.z << 21u)));
}
float3 kjNormal(float4 p)
{
    uint q = asuint(p.w);
    // Official unpack_vertex intentionally does not renormalize the packed normal.
    return float3(q & 2047u, (q >> 11u) & 1023u, q >> 21u) * float3(2.f/2047.f,2.f/1023.f,2.f/2047.f) - 1.f;
}
uint kjSample(uint entry, uint sample, uint frame, uint samplesPerFrame)
{
    uint period = 16u / samplesPerFrame;
    uint xy = sample * period + frame % period;
    xy ^= (xy & 4u) >> 2u;
    return xy + ((frame << 16u) ^ entry) * 16u;
}
float3 kjDirection(uint payload)
{
    uint bin = payload % 16u;
    uint r = kjHash(payload >> 4u) % 1024u;
    float2 uv = (float2(bin % 4u, bin / 4u) + frac(float2(1.f/1.324717957244746f,1.f/(1.324717957244746f*1.324717957244746f)) * float(r) + .5f)) / 4.f;
    float2 f = uv * 2.f - 1.f;
    float3 n = float3(f, 1.f - abs(f.x) - abs(f.y));
    float t = saturate(-n.z);
    n.xy -= (step(0.f, n.xy) * 2.f - 1.f) * t;
    return normalize(n);
}
struct KjReservoir
{
    uint payload;
    float M, W;
};
KjReservoir kjReservoir(float4 raw)
{
    uint2 u = asuint(raw.xy);
    KjReservoir r; r.payload = u.x; r.M = f16tof32(u.y & 65535u); r.W = f16tof32(u.y >> 16u); return r;
}
void kjStoreReservoir(uint i, KjReservoir r)
{
    gKjAux[i].xy = asfloat(uint2(r.payload, f32tof16(r.M) | (f32tof16(max(0.f,r.W)) << 16u)));
}
float kjLuminance(float3 v) { return dot(v,float3(.2126f,.7152f,.0722f)); }
float kjEvalSH(float4 sh, float3 n)
{
    // Linear SH cosine convolution, matching Messiah's active lookup branch.
    // Stored coefficients already use the native 4*Y convention; no extra /pi.
    if (gKjLinearSH != 0u) return dot(sh, float4(.8862f, 1.0233f * n));
    // Geomerics nonlinear L1 reconstruction; guard the native zero/constant limit.
    float R0 = sh.x; float3 R1 = .5f * sh.yzw; float lenR1 = length(R1);
    if (!(R0 > 0.f)) return 0.f;
    if (lenR1 < 1e-8f) return R0;
    float q = .5f * (1.f + dot(R1 / lenR1, n));
    float ratio = lenR1 / R0;
    float p = 1.f + 2.f * ratio;
    float a = (1.f - ratio) / (1.f + ratio);
    return R0 * (a + (1.f-a)*(p+1.f)*pow(max(0.f,q),p));
}
// Query side effects are intentionally live UAV operations, not a snapshot.
// rank1 screen B, rank+1 recursive hit; just-scrolled cells delay indirect allocation.
bool kjLookup(float3 from, float3 p, float3 n, uint rank, bool precise, inout uint rng, out float3 value)
{
#if KAJIYA_DIAGNOSTICS
    InterlockedAdd(gKjStats[0],1u);
#endif
    value = 0.f;
    uint cascade; uint3 coord;
    uint cell = kjCoord(p,n,cascade,coord);
    if (cell == 0xffffffffu)
    {
#if KAJIYA_DIAGNOSTICS
        InterlockedAdd(gKjStats[8],1u); // bounded clipmap miss, not pool overflow
#endif
        return false;
    }
    uint2 meta = gKjGrid.Load2(cell * 8u);
    int3 scroll = gKjScroll[cascade].xyz;
    bool3 scrolled = (scroll > 0) & (int3(coord) + scroll >= 32) | (scroll <= 0) & (int3(coord) < -scroll);
    bool skip = rank >= 3u || (any(scrolled) && rank > 0u);
    bool ours = false;
    if (gKjMutationEnabled != 0u && !skip && (meta.y & 1u) == 0u)
    {
        uint prev;
        gKjGrid.InterlockedOr(cell*8u+4u,3u,prev);
        if ((prev & 1u) == 0u)
        {
            uint alloc;
            gKjMeta.InterlockedAdd(12u,1u,alloc);
            if (alloc >= KJ_CAPACITY)
            {
                gKjMeta.InterlockedAdd(12u,0xffffffffu);
                gKjGrid.InterlockedAnd(cell*8u+4u,~3u);
#if KAJIYA_DIAGNOSTICS
                InterlockedAdd(gKjStats[2],1u);
#endif
                return false;
            }
            uint entry = gKjPool[alloc];
            gKjMeta.InterlockedMax(8u,entry+1u);
            gKjLife[entry] = rank * 4u;
            gKjCell[entry] = cell;
            gKjReady[entry] = 0u;
            gKjGrid.Store(cell*8u,entry);
            ours = true;
        }
    }
    meta = gKjGrid.Load2(cell*8u);
    if ((meta.y & 1u) == 0u) return false;
    uint e = meta.x;
    float3 offset = from - p;
    float diameter = kjDiameter(cascade);
    offset *= diameter / max(diameter / .5f,length(offset));
    float4 proposal = kjPack(p + offset,n);
    if (gKjMutationEnabled != 0u && ours) gKjProposal[e] = proposal;
    // JUST_ALLOCATED avoids native unpublished-index races and uninitialized samples.
    if ((meta.y & 2u) != 0u) return false;
    if (precise)
    {
        float sumCos = 0.f;
        for (uint b=0u;b<16u;++b)
        {
            uint i=e*64u+b;
            KjReservoir r=kjReservoir(gKjAux[i]);
            float w=dot(kjDirection(r.payload),n);
            if (w>0.f) { float4 v=gKjAux[i+16u]; value+=v.rgb*w*v.w; sumCos+=w; }
        }
        value/=max(1.f,sumCos);
    }
    else
    {
        value=float3(kjEvalSH(gKjSH[e*3u],n),kjEvalSH(gKjSH[e*3u+1u],n),kjEvalSH(gKjSH[e*3u+2u],n));
    }
    value=max(0.f,value);
    uint life=gKjLife[e];
    if (gKjMutationEnabled != 0u && life<0x08000000u)
    {
        if (rank*4u<life) InterlockedMin(gKjLife[e],rank*4u);
        if (rank<=life/4u)
        {
            uint votes; InterlockedAdd(gKjVotes[e],1u,votes);
            if (kjRandom(rng)<=1.f/(float(votes)+1.f)) gKjProposal[e]=proposal;
        }
    }
    // Unlike the native numerical-zero sentinel, explicit readiness preserves valid black.
    bool ready = gKjReady[e] != 0u;
    if (!all(isfinite(value)))
    {
#if KAJIYA_DIAGNOSTICS
        InterlockedAdd(gKjStats[3],1u);
#endif
        value=0.f; return false;
    }
#if KAJIYA_DIAGNOSTICS
    if (ready) InterlockedAdd(gKjStats[1],1u);
#endif
    return ready;
}
#endif
