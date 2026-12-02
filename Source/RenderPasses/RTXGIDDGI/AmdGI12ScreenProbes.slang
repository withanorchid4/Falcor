/**********************************************************************
Copyright (c) 2025 Advanced Micro Devices, Inc. All rights reserved.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.  IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
********************************************************************/

#ifndef SCREEN_PROBES_HLSL
#define SCREEN_PROBES_HLSL

#include "AmdGI12Shared.slangh"


// Native math is local-prefixed to avoid collisions with Falcor imports.
float ScreenProbes_squared(float x) { return x*x; }
float ScreenProbes_luminance(float3 x) { return dot(x,float3(0.2126f,0.7152f,0.0722f)); }
uint2 ScreenProbes_packHalf4(float4 v) { return uint2(f32tof16(v.x)|(f32tof16(v.y)<<16),f32tof16(v.z)|(f32tof16(v.w)<<16)); }
float4 ScreenProbes_unpackHalf4(uint2 v) { return float4(f16tof32(v.x&65535u),f16tof32(v.x>>16),f16tof32(v.y&65535u),f16tof32(v.y>>16)); }
uint2 ScreenProbes_packHalf3(float3 v) { return ScreenProbes_packHalf4(float4(v,0)); }
float3 ScreenProbes_unpackHalf3(uint2 v) { return ScreenProbes_unpackHalf4(v).xyz; }
uint ScreenProbes_packNormal(float3 v) { uint3 p=uint3(int3(clamp(v,-1.f,1.f)*511.f+0.5f*sign(v)))&1023u; return p.x|(p.y<<10)|(p.z<<20); }
float3 ScreenProbes_unpackNormal(uint p) { return float3(int(p<<22)>>22,int(p<<12)>>22,int(p<<2)>>22)/511.f; }
float3 ScreenProbes_transformPointProjection(float3 p,float4x4 m) { float4 h=mul(m,float4(p,1)); return h.xyz/h.w; }
float3 ScreenProbes_transformPointProjection(float2 uv,float z,float4x4 m) { return ScreenProbes_transformPointProjection(float3(2.f*uv.x-1.f,1.f-2.f*uv.y,z),m); }
// Falcor Scene bridge stores forward D3D z/w (near=0, far=1).
// Unlike the reference reverse-Z helper, linearize that actual input convention.
float ScreenProbes_toLinearDepth(float z,float2 nf) { return nf.x*nf.y/(nf.y-z*(nf.y-nf.x)); }
float3 ScreenProbes_RemoveNaNs(float3 x) { return float3(isfinite(x.x)?x.x:0.f,isfinite(x.y)?x.y:0.f,isfinite(x.z)?x.z:0.f); }
float3 ScreenProbes_mapToHemiOctahedron(float2 samples)
{
    // Transform from [0,1] to [-1,1]
    float2 st = 2.0f.xx * samples - 1.0f.xx;

    // Transform from unit square to diamond corresponding to +hemisphere
    st = float2(st.x + st.y, st.x - st.y) * 0.5f;

    float2 absMapped = abs(st);
    float distance = 1.0f - (absMapped.x + absMapped.y);
    float radius = 1.0f - abs(distance);

    float phi = (radius == 0.0f) ? 0.0f : 0.7853981633974483f * ((absMapped.y - absMapped.x) / radius + 1.0f);
    float radiusSqr = radius * radius;
    float sinTheta = radius * sqrt(2.0f - radiusSqr);
    float sinPhi, cosPhi;
    sincos(phi, sinPhi, cosPhi);
    float x = sinTheta * sign(st.x) * cosPhi;
    float y = sinTheta * sign(st.y) * sinPhi;
    float z = sign(distance) * (1.0f - radiusSqr);

    return float3(x, y, z);
}

/**
 * Transforms a 3D vector to a position in the unit square.
 * @param direction The input direction (must be normalised).
 * @return The 2D mapped value [0, 1).
 */
float2 ScreenProbes_mapToHemiOctahedronInverse(float3 direction)
{
    // Modified version of "Fast Equal-Area Mapping of the (Hemi)Sphere using SIMD" - Clarberg
    float3 absDir = abs(direction);

    float radius = sqrt(1.0f - absDir.z);
    float a = max(absDir.x,absDir.y);
    float b = min(absDir.x,absDir.y);
    b = a == 0.0f ? 0.0f : b / a;

    float phi = atan(b) * 0.6366197723675813f;
    phi = (absDir.x >= absDir.y) ? phi : 1.0f - phi;

    float t = phi * radius;
    float s = radius - t;
    float2 st = float2(s, t);
    st *= sign(direction).xy;

    // Since we only care about the hemisphere above the surface we rescale and center the output
    //   value range to the it occupies the whole unit square
    st = float2(st.x + st.y, st.x - st.y);

    // Transform from [-1,1] to [0,1]
    st = 0.5f.xx * st + 0.5f.xx;

    return st;
}

void ScreenProbes_GetOrthoVectors(in float3 n, out float3 b1, out float3 b2)
{
    bool sel = abs(n.z) > 0;
    float3 p2 = sel ? n : n.zyx;
    float k = 1.0f / sqrt(ScreenProbes_squared(p2.z) + ScreenProbes_squared(n.y));
    b1 = float3(0.0f, -p2.z * k, n.y * k);
    b1 = sel ? b1 : b1.zyx;
    b2 = cross(n, b1);
}
float3x3 ScreenProbes_CreateTBN(in float3 n)
{
    float3 u, v;
    ScreenProbes_GetOrthoVectors(n, u, v);

    float3x3 TBN;
    TBN[0] = u;
    TBN[1] = v;
    TBN[2] = n;

    return transpose(TBN);
}
void ScreenProbes_SH_GetCoefficients(in float3 direction, out float coefficients[9])
{
    float fC0, fC1, fS0, fS1, fTmpA, fTmpB, fTmpC;
    float pz2 = direction.z * direction.z;
    coefficients[0] = 0.2820947917738781f;
    coefficients[2] = 0.4886025119029199f * direction.z;
    coefficients[6] = 0.9461746957575601f * pz2 + -0.3153915652525201f;
    fC0 = direction.x;
    fS0 = direction.y;
    fTmpA = -0.48860251190292f;
    coefficients[3] = fTmpA * fC0;
    coefficients[1] = fTmpA * fS0;
    fTmpB = -1.092548430592079f * direction.z;
    coefficients[7] = fTmpB * fC0;
    coefficients[5] = fTmpB * fS0;
    fC1 = direction.x * fC0 - direction.y * fS0;
    fS1 = direction.x * fS0 + direction.y * fC0;
    fTmpC = 0.5462742152960395f;
    coefficients[8] = fTmpC * fC1;
    coefficients[4] = fTmpC * fS1;
}

// Check Capsaicin wiki SH page for derivations
void ScreenProbes_SH_GetCoefficients_ClampedCosine(in float3 cosine_lobe_dir, out float coefficients[9])
{
    // cosine_lobe_dir is normalized
    const float CosineA0 = 3.14159265358979323846f;
    const float CosineA1 = (2.0f * 3.14159265358979323846f) / 3.0f;
    const float CosineA2 = 3.14159265358979323846f / 4.0f;
    float fC0, fC1, fS0, fS1, fTmpA, fTmpB, fTmpC;
    float pz2 = cosine_lobe_dir.z * cosine_lobe_dir.z;
    coefficients[0] = 0.2820947917738781f * CosineA0;
    coefficients[2] = 0.4886025119029199f * cosine_lobe_dir.z * CosineA1;
    coefficients[6] = 0.7431238683011271f * pz2 + -0.2477079561003757f;
    fC0 = cosine_lobe_dir.x;
    fS0 = cosine_lobe_dir.y;
    fTmpA = -0.48860251190292f;
    coefficients[3] = fTmpA * fC0 * CosineA1;
    coefficients[1] = fTmpA * fS0 * CosineA1;
    fTmpB = -1.092548430592079f * cosine_lobe_dir.z;
    coefficients[7] = fTmpB * fC0 * CosineA2;
    coefficients[5] = fTmpB * fS0 * CosineA2;
    fC1 = cosine_lobe_dir.x * fC0 - cosine_lobe_dir.y * fS0;
    fS1 = cosine_lobe_dir.x * fS0 + cosine_lobe_dir.y * fC0;
    fTmpC = 0.5462742152960395f;
    coefficients[8] = fTmpC * fC1 * CosineA2;
    coefficients[4] = fTmpC * fS1 * CosineA2;
}

// Check Capsaicin wiki SH page for derivations
void ScreenProbes_SH_GetCoefficients_ClampedCosine_Cone(in float3 cosine_lobe_dir, in float cone_theta_max, out float coefficients[9])
{
    // cosine_lobe_dir is normalized
    // cone_theta_max is <= pi
    float sin_theta_max;
    float cos_theta_max;
    sincos(cone_theta_max, sin_theta_max, cos_theta_max);
    float sin_theta_max2 = sin_theta_max * sin_theta_max;
    float sin_theta_max3 = sin_theta_max2 * sin_theta_max;
    float cos_theta_max2 = cos_theta_max * cos_theta_max;
    float cos_theta_max3 = cos_theta_max2 * cos_theta_max;

    float band1_factor = 1.023326707946489f * (1.f - cos_theta_max3);
    float band2_factor = (4.f - 3.f * sin_theta_max3) * sin_theta_max2;

    coefficients[0] = 0.886226925452758f * sin_theta_max2;

    coefficients[1] = -band1_factor * cosine_lobe_dir.y;
    coefficients[2] = +band1_factor * cosine_lobe_dir.z;
    coefficients[3] = -band1_factor * cosine_lobe_dir.x;

    coefficients[4] = +0.8580855308097834f * band2_factor * cosine_lobe_dir.x * cosine_lobe_dir.y;
    coefficients[5] = -0.8580855308097834f * band2_factor * cosine_lobe_dir.y * cosine_lobe_dir.z;
    coefficients[6] = +0.2477079561003757f * band2_factor * (3.f * cosine_lobe_dir.z * cosine_lobe_dir.z - 1.f);
    coefficients[7] = -0.8580855308097834f * band2_factor * cosine_lobe_dir.x * cosine_lobe_dir.z;
    coefficients[8] = +0.4290427654048917f * band2_factor * (cosine_lobe_dir.x * cosine_lobe_dir.x - cosine_lobe_dir.y * cosine_lobe_dir.y);
}
// Requires the following data to be defined in any shader that uses this file
StructuredBuffer<uint> g_RandomSeedBuffer;

struct ScreenProbes_Random
{
    uint rngState;

    /**
     * Generate a random uint.
     * @return The new random number (range  [0, 2^32)).
     */
    [mutating] uint randInt()
    {
        // Using PCG hash function
        uint state = rngState;
        rngState = rngState * 747796405u + 2891336453u;
        uint word = ((state >> ((state >> 28u) + 4u)) ^ state) * 277803737u;
        word = (word >> 22u) ^ word;
        return word;
    }

    /**
     * Generate a random uint between 0 and a requested maximum value.
     * @return The new random number (range  [0, max)).
     */
    [mutating] uint randInt(uint max)
    {
        uint ret = randInt() % max; // Has some bias depending on value of max
        return ret;
    }

    /**
     * Generate a random number.
     * @return The new random number (range [0->1.0)).
     */
    [mutating] float rand()
    {
        // Note: Use the upper 24 bits to avoid a bias due to floating point rounding error.
        float ret = (float)(randInt() >> 8) * 0x1.0p-24f;
        return ret;
    }

    /**
     * Generate 2 random numbers.
     * @return The new numbers (range [0->1.0)).
     */
    [mutating] float2 rand2()
    {
        return float2(rand(), rand());
    }

    /**
     * Generate 3 random numbers.
     * @return The new numbers (range [0->1.0)).
     */
    [mutating] float3 rand3()
    {
        return float3(rand(), rand(), rand());
    }
};

/**
 * Make a new random number generator.
 * @param seed The seed value to use when initialising the random generator.
 * @return The new random number generator.
 */
ScreenProbes_Random ScreenProbes_MakeRandom(uint seed)
{
    ScreenProbes_Random ret =
    {
        g_RandomSeedBuffer[seed % g_RandomSeedBufferSize] * 747796405U + 2891336453u
    };
    return ret;
}

/**
 * Make a new random number generator.
 * @param seed  Seed value to initialise random with (e.g. 2D pixel index).
 * @param index Index into the sequence (e.g. frame number).
 * @return The created random number generator.
 */
ScreenProbes_Random ScreenProbes_MakeRandom(uint seed, uint index)
{
    const uint inc = (index << 1) | 1U;
    ScreenProbes_Random ret =
    {
        (g_RandomSeedBuffer[seed % g_RandomSeedBufferSize] + inc) * 747796405U + inc
    };
    return ret;
}

float ScreenProbes_CalculateHaltonNumber(uint i,uint b) { float f=1.f,r=0.f; for(;i>0;i/=b) { f/=b;r+=f*(i%b); } return r; }
float2 ScreenProbes_CalculateHaltonSequence(uint i) { return float2(ScreenProbes_CalculateHaltonNumber((i&255u)+1u,2u),ScreenProbes_CalculateHaltonNumber((i&255u)+1u,3u)); }


// The angular threshold for allowing probe-based radiance reuse:
#define kGI1_AngleThreshold cos(2e-2f * 3.14159265358979323846f)

// The amount of float quantization for atomic updates of the probe cells as integer:
#define kGI1_FloatQuantize  1e4f

//!
//! Screen-space radiance caching shader bindings.
//!

Texture2D<uint> g_ScreenProbes_ProbeMask;

RWTexture2D<float4> g_ScreenProbes_ProbeBuffer;
RWTexture2D<uint>   g_ScreenProbes_ProbeMaskBuffer;
RWTexture2D<uint>   g_ScreenProbes_InProbeMaskBuffer;
RWTexture2D<uint>   g_ScreenProbes_OutProbeMaskBuffer;
RWTexture2D<float4> g_ScreenProbes_PreviousProbeBuffer;
RWTexture2D<uint>   g_ScreenProbes_PreviousProbeMaskBuffer;

RWStructuredBuffer<uint2> g_ScreenProbes_ProbeSHBuffer;
RWStructuredBuffer<uint2> g_ScreenProbes_PreviousProbeSHBuffer;

RWStructuredBuffer<uint>  g_ScreenProbes_ProbeSpawnBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeSpawnScanBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeSpawnIndexBuffer;
RWStructuredBuffer<uint2> g_ScreenProbes_ProbeSpawnProbeBuffer;
RWStructuredBuffer<uint2> g_ScreenProbes_ProbeSpawnSampleBuffer;
RWStructuredBuffer<uint2> g_ScreenProbes_ProbeSpawnRadianceBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_PreviousProbeSpawnBuffer;

RWStructuredBuffer<uint> g_ScreenProbes_EmptyTileBuffer;
RWStructuredBuffer<uint> g_ScreenProbes_EmptyTileCountBuffer;
RWStructuredBuffer<uint> g_ScreenProbes_OverrideTileBuffer;
RWStructuredBuffer<uint> g_ScreenProbes_OverrideTileCountBuffer;

RWTexture2D<float4>       g_ScreenProbes_ProbeCachedTileBuffer;
RWTexture2D<float4>       g_ScreenProbes_ProbeCachedTileIndexBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileLRUBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileLRUFlagBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileLRUCountBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileLRUIndexBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileMRUBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileMRUCountBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileListBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileListCountBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileListIndexBuffer;
RWStructuredBuffer<uint4> g_ScreenProbes_ProbeCachedTileListElementBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_ProbeCachedTileListElementCountBuffer;
RWStructuredBuffer<uint>  g_ScreenProbes_PreviousProbeCachedTileLRUBuffer;

groupshared float  lds_ScreenProbes_Radiance[64];
groupshared uint   lds_ScreenProbes_Reprojection[4];
groupshared float4 lds_ScreenProbes_ProbeSHBuffer[9 * 64];
groupshared uint   lds_ScreenProbes_RadianceValues[4 * 64];
groupshared uint   lds_ScreenProbes_RadianceSampleCounts[64];
groupshared uint   lds_ScreenProbes_RadianceReuseSampleCount;
groupshared uint   lds_ScreenProbes_ProbeCachedTileIndex;
groupshared float4 lds_ScreenProbes_RadianceBackup[64];

// Float-bit CAS avoids native uint(distance*1e4) overflow without changing
// valid finite distance precision or averaging sample counts.
void ScreenProbes_AccumulateDistance(uint index, uint distanceBits)
{
    uint observed = lds_ScreenProbes_RadianceValues[index];
    for (;;)
    {
        uint expected = observed;
        uint sumBits = asuint(asfloat(expected) + asfloat(distanceBits));
        InterlockedCompareExchange(lds_ScreenProbes_RadianceValues[index], expected, sumBits, observed);
        if (observed == expected) break;
    }
}

//!
//! Screen-space radiance caching common functions.
//!

// Packs the pixel seed within the probe tile.
uint ScreenProbes_PackSeed(in uint2 seed)
{
    return (seed.x << 16) | seed.y;
}

// Unpacks the pixel seed from within the probe tile.
uint2 ScreenProbes_UnpackSeed(in uint packed_seed)
{
    return uint2(packed_seed >> 16, packed_seed & 0xFFFFu);
}

// Finds the closest probe to the specified location on the probe grid.
// Here, we start at the highest mip level in the probe mask and fall back
// to lower mips if failing to find a valid probe seed.
// This allows for very large probe search (up to the entire screen) very
// efficiently and is particularly useful to find the neighbor probes in
// disoccluded regions during the final radiance interpolation.
uint ScreenProbes_FindClosestProbe(in uint2 pos)
{
    uint2 dims = uint2((g_BufferDimensions.x + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size,
                       (g_BufferDimensions.y + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size);

    pos = min(pos / g_ScreenProbesConstants.probe_size, dims - 1);

    for (uint i = 0; i < g_ScreenProbesConstants.probe_mask_mip_count; ++i)
    {
        uint probe = g_ScreenProbes_ProbeMask.Load(int3(pos, i)).x;

        if (probe != kGI1_InvalidId)
        {
            return probe;   // found a close-by probe :)
        }

        dims = max(dims >> 1, 1);

        pos = min(pos >> 1, dims - 1);
    }

    return kGI1_InvalidId;
}

// This is a variation of the previous function but with an offset that
// is applied iteratively to all visited mip levels of the probe mask.
// Allows to find neighbor probes in specific directions in image space.
uint ScreenProbes_FindClosestProbe(in uint2 pos, in int2 offset)
{
    uint2 dims = uint2((g_BufferDimensions.x + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size,
                       (g_BufferDimensions.y + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size);

    pos = min(pos / g_ScreenProbesConstants.probe_size, dims - 1);

    for (uint i = 0; i < g_ScreenProbesConstants.probe_mask_mip_count; ++i)
    {
        int2 loc = int2(pos) + offset;

        if (any(loc < 0) || any(loc >= dims))
        {
            break;  // out of bounds
        }

        uint probe = g_ScreenProbes_ProbeMask.Load(int3(loc, i)).x;

        if (probe != kGI1_InvalidId)
        {
            return probe;   // found a close-by probe :)
        }

        dims = max(dims >> 1, 1);

        pos = min(pos >> 1, dims - 1);
    }

    return kGI1_InvalidId;
}

// Packs the coefficients of the SH color.
uint2 ScreenProbes_PackSHColor(in float4 sh_color)
{
    return ScreenProbes_packHalf4(sh_color);
}

// Unpacks the SH color from its packed format inside the probes.
float4 ScreenProbes_UnpackSHColor(in uint2 packed_sh_color)
{
    return ScreenProbes_unpackHalf4(packed_sh_color);
}

// Evaluates the irradiance from the probe's SH representation.
float3 ScreenProbes_CalculateSHIrradiance(in float3 normal, in uint2 probe)
{
    float clamped_cosine_sh[9];
    ScreenProbes_SH_GetCoefficients_ClampedCosine(normal, clamped_cosine_sh);

    uint probe_count = (g_BufferDimensions.x + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size;
    uint probe_index = probe.x + probe.y * probe_count;

    float3 irradiance = float3(0.0f, 0.0f, 0.0f);

    for (uint i = 0; i < 9; ++i)
    {
        irradiance += clamped_cosine_sh[i] * ScreenProbes_UnpackSHColor(g_ScreenProbes_ProbeSHBuffer[9 * probe_index + i]).xyz;
    }

    return max(irradiance, 0.0f);
}

// Evaluates the irradiance from the probe's SH representation using a bent cone.
float3 ScreenProbes_CalculateSHIrradiance_BentCone(in float3 normal, in float ao, in uint2 probe)
{
    float clamped_cosine_sh[9];
    ScreenProbes_SH_GetCoefficients_ClampedCosine_Cone(normal, acos(sqrt(saturate(1.0f - ao))), clamped_cosine_sh);

    uint probe_count = (g_BufferDimensions.x + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size;
    uint probe_index = probe.x + probe.y * probe_count;

    float3 irradiance = float3(0.0f, 0.0f, 0.0f);

    for (uint i = 0; i < 9; ++i)
    {
        irradiance += clamped_cosine_sh[i] * ScreenProbes_UnpackSHColor(g_ScreenProbes_ProbeSHBuffer[9 * probe_index + i]).xyz;
    }

    return max(irradiance, 0.0f);
}

// Packs the radiance for storing inside the probe cell.
uint2 ScreenProbes_PackRadiance(in float4 radiance)
{
    return ScreenProbes_packHalf4(float4(radiance.xyz, min(radiance.w, 65504.f)));
}

// Unpacks the radiance from its packed format inside the probe cell.
float4 ScreenProbes_UnpackRadiance(in uint2 packed_radiance)
{
    return ScreenProbes_unpackHalf4(packed_radiance);
}

// Quantizes the radiance value so it can be blended atomically.
uint4 ScreenProbes_QuantizeRadiance(in float4 radiance)
{
    // RGB keeps native quantization. Distance is accumulated with float CAS.
    return uint4(uint3(round(radiance.xyz*kGI1_FloatQuantize)), asuint(radiance.w));
}

// Recovers the previously quantized radiance value.
float3 ScreenProbes_RecoverRadiance(in uint3 quantized_radiance)
{
    return quantized_radiance / kGI1_FloatQuantize;
}

// Recovers the previously quantized radiance value.
float4 ScreenProbes_RecoverRadiance(in uint4 quantized_radiance)
{
    return float4(quantized_radiance.xyz / kGI1_FloatQuantize, asfloat(quantized_radiance.w));
}

// Accumulates the radiance contribution for a given query.
void ScreenProbes_AccumulateRadiance(in uint query_index, in float3 radiance)
{
    if (dot(radiance, radiance) > 0.0f) // avoid accumulating null contribution(s)
    {
        float4 radiance_and_ray_distance = ScreenProbes_UnpackRadiance(g_ScreenProbes_ProbeSpawnRadianceBuffer[query_index]);

        radiance_and_ray_distance.xyz += radiance;  // accumulate contribution

        g_ScreenProbes_ProbeSpawnRadianceBuffer[query_index] = ScreenProbes_PackRadiance(radiance_and_ray_distance);
    }
}

// Gets the cell and probe index for a given query.
uint2 ScreenProbes_GetCellAndProbeIndex(in uint query_index)
{
    return uint2(query_index % (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size),
                 query_index / (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size));
}

// Packs the screen probe sample.
uint2 ScreenProbes_PackSample(in float3 direction)
{
    return ScreenProbes_packHalf3(direction);
}

// Unpacks the screen probe sample.
float3 ScreenProbes_UnpackSample(in uint2 packed_sample)
{
    return ScreenProbes_unpackHalf3(packed_sample);
}

// Finds the index corresponding to the sampled cell.
uint ScreenProbes_FindCellIndex(in uint local_id, in float s)
{
    uint index = 0;
    uint count = (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size);
    uint start = (local_id / count) * count;

    while (0 < count)
    {
        uint count2 = (count >> 1);
        uint mid    = (index + count2);

        if (lds_ScreenProbes_Radiance[mid + start] > s)
            count = count2;
        else
        {
            index  = (mid + 1);
            count -= (count2 + 1);
        }
    }

    return max(index, 1) - 1;
}

// Scans the radiance for the local invocation.
void ScreenProbes_ScanRadiance(in uint local_id, in float radiance)
{
    uint stride;

    lds_ScreenProbes_Radiance[local_id] = radiance;
    GroupMemoryBarrierWithGroupSync();

    uint block_size = (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size);
    uint first_lane = (local_id / block_size) * block_size;
    uint local_lane = (local_id - first_lane);

    radiance = lds_ScreenProbes_Radiance[first_lane + block_size - 1];
    GroupMemoryBarrierWithGroupSync();

    for (stride = 1; stride <= (block_size >> 1); stride <<= 1)
    {
        if (local_lane < block_size / (2 * stride))
        {
            lds_ScreenProbes_Radiance[first_lane + 2 * (local_lane + 1) * stride - 1] +=
                lds_ScreenProbes_Radiance[first_lane + (2 * local_lane + 1) * stride - 1];
        }
        GroupMemoryBarrierWithGroupSync();
    }

    if (local_lane == 0)
    {
        lds_ScreenProbes_Radiance[first_lane + block_size - 1] = 0.0f;
    }
    GroupMemoryBarrierWithGroupSync();

    for (stride = (block_size >> 1); stride > 0; stride >>= 1)
    {
        if (local_lane < block_size / (2 * stride))
        {
            float tmp = lds_ScreenProbes_Radiance[first_lane + (2 * local_lane + 1) * stride - 1];
            lds_ScreenProbes_Radiance[first_lane + (2 * local_lane + 1) * stride - 1] = lds_ScreenProbes_Radiance[first_lane + 2 * (local_lane + 1) * stride - 1];
            lds_ScreenProbes_Radiance[first_lane + 2 * (local_lane + 1) * stride - 1] += tmp;
        }
        GroupMemoryBarrierWithGroupSync();
    }

    radiance += lds_ScreenProbes_Radiance[first_lane + block_size - 1];
    GroupMemoryBarrierWithGroupSync();

    lds_ScreenProbes_Radiance[local_id] /= max(radiance, 1e-5f);
    GroupMemoryBarrierWithGroupSync();
}

#endif // SCREEN_PROBES_HLSL
