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
// Native GI-1.2 screen probe updater; no full-resolution interpolation.
// Specialization: probe_size=8, native DISABLE_SPECULAR_MATERIALS (Lambert).
// Positive screen dimensions <=65535; spawn_tile_size is 8,16 or32.
// Ray population and lighting resolve are supplied by AmdGI12Trace/Hash modules.
#include "AmdGI12ScreenProbes.slang"
#define MAX_HIT_DISTANCE 1e9f

[numthreads(64,1,1)]
void ClearScreenProbeLists(uint did:SV_DispatchThreadID)
{
    uint2 probes=(g_BufferDimensions+7u)/8u;
    if(did<probes.x*probes.y) g_ScreenProbes_ProbeCachedTileListCountBuffer[did]=0u;
    if(did==0)
    {
        g_ScreenProbes_EmptyTileCountBuffer[0]=0u;
        g_ScreenProbes_OverrideTileCountBuffer[0]=0u;
        g_ScreenProbes_ProbeCachedTileLRUCountBuffer[0]=0u;
        g_ScreenProbes_ProbeCachedTileMRUCountBuffer[0]=0u;
        g_ScreenProbes_ProbeCachedTileListElementCountBuffer[0]=0u;
    }
}

[numthreads(8, 8, 1)]
void ClearProbeMask(in uint2 did : SV_DispatchThreadID)
{
    uint2 dims; g_ScreenProbes_ProbeMaskBuffer.GetDimensions(dims.x,dims.y);
    if (any(did >= dims)) return;
    g_ScreenProbes_ProbeMaskBuffer[did] = kGI1_InvalidId;
}

[numthreads(8, 8, 1)]
void FilterProbeMask(in uint2 did : SV_DispatchThreadID)
{
    uint2 dims;
    g_ScreenProbes_InProbeMaskBuffer.GetDimensions(dims.x, dims.y);

    uint2 outDims; g_ScreenProbes_OutProbeMaskBuffer.GetDimensions(outDims.x,outDims.y);
    if (any(did >= outDims) || any((did << 1) >= dims))
    {
        return; // out of bounds
    }

    uint probe_mask = kGI1_InvalidId;

    // Here, we look for a valid probe in the 2x2 region from the upper mip in
    // order to populate the lower mips with as many valid probes as possible.
    for (uint y = 0; y < 2; ++y)
    {
        for (uint x = 0; x < 2; ++x)
        {
            uint2 pos = (did << 1) + uint2(x, y);

            probe_mask = (all(pos < dims) ? g_ScreenProbes_InProbeMaskBuffer[pos] : kGI1_InvalidId);

            if (probe_mask != kGI1_InvalidId)
            {
                break;
            }
        }

        if (probe_mask != kGI1_InvalidId)
        {
            break;
        }
    }

    g_ScreenProbes_OutProbeMaskBuffer[did] = probe_mask;
}

[numthreads(64, 1, 1)]
void InitCachedTileLRU(in uint did : SV_DispatchThreadID)
{
    uint n,stride; g_ScreenProbes_ProbeCachedTileLRUBuffer.GetDimensions(n,stride);
    if (did >= n) return;
    g_ScreenProbes_ProbeCachedTileLRUBuffer[did] = (did | 0x80000000u);
}

[numthreads(8, 8, 1)]
void ReprojectScreenProbes(in uint2 did : SV_DispatchThreadID, in uint2 group_id : SV_GroupID, in uint2 local_id : SV_GroupThreadID, in uint local_index : SV_GroupIndex)
{
    if (g_ScreenProbesConstants.probe_size != 8u) return;
    float  depth        = all(did < g_BufferDimensions) ? g_DepthBuffer.Load(int3(did, 0)).x : 0.f;
    float3 normal       = (all(did < g_BufferDimensions) ? g_GeometryNormalBuffer.Load(int3(did, 0)).xyz : float3(0.0f, 0.0f, 0.0f));
    bool   is_sky_pixel = (dot(normal, normal) == 0.0f ? true : false);

    normal = normalize(2.0f * normal - 1.0f);   // decode normal

    float2 uv         = (did + 0.5f) / g_BufferDimensions;
    float3 world_pos  = ScreenProbes_transformPointProjection(uv, depth, g_ViewProjectionInverse);
    float  cell_size  = distance(g_Eye, world_pos) * g_ScreenProbesConstants.cell_size;
    uint   probe_size = g_ScreenProbesConstants.probe_size;

    uint2 cell          = (local_id % probe_size);
    uint  cell_index    = cell.x + cell.y * probe_size;
    uint2 probe_block   = (local_id / probe_size);
    uint  probe_segment = probe_block.x + (probe_block.y << 1);

    if (cell_index == 0)
    {
        lds_ScreenProbes_Reprojection[probe_segment] = ((f32tof16(65504.0f) << 16) | 0xFFFFu);
    }

    lds_ScreenProbes_RadianceValues[(local_index << 2) + 0] = 0;
    lds_ScreenProbes_RadianceValues[(local_index << 2) + 1] = 0;
    lds_ScreenProbes_RadianceValues[(local_index << 2) + 2] = 0;
    lds_ScreenProbes_RadianceValues[(local_index << 2) + 3] = 0;
    lds_ScreenProbes_RadianceSampleCounts[local_index] = 0;

    GroupMemoryBarrierWithGroupSync();

    // Try and find the closest matching probe in the previous frame.
    // Each probe is assigned a score and we atomically pick the best candidate
    // out of all the 8x8, i.e., 64, potential positions.
    if (!is_sky_pixel)
    {
        float2 velocity     = g_VelocityBuffer.Load(int3(did, 0)).xy;
        float2 previous_uv  = uv - velocity;
        int2   previous_pos = int2(previous_uv * g_BufferDimensions);

        if (all(previous_pos >= 0) && all(previous_pos < int2(g_BufferDimensions)))
        {
            uint probe_mask = g_ScreenProbes_PreviousProbeMaskBuffer[previous_pos / probe_size];

            if (probe_mask != kGI1_InvalidId)
            {
                float2 probe_uv     = (ScreenProbes_UnpackSeed(probe_mask) + 0.5f) / g_BufferDimensions;
                float  probe_depth  = g_PreviousDepthBuffer.Load(int3(ScreenProbes_UnpackSeed(probe_mask), 0)).x;
                float3 probe_normal = normalize(2.0f * g_PreviousNormalBuffer.Load(int3(ScreenProbes_UnpackSeed(probe_mask), 0)).xyz - 1.0f);
                float3 probe_pos    = ScreenProbes_transformPointProjection(probe_uv, probe_depth, g_PreviousViewProjectionInverse);

                if (abs(dot(probe_pos - world_pos, normal)) < cell_size && dot(normal, probe_normal) > 0.95f)
                {
                    uint probe_score = ((f32tof16(distance(probe_pos, world_pos) / cell_size) << 16) | local_index);

                    InterlockedMin(lds_ScreenProbes_Reprojection[probe_segment], probe_score);
                }
            }
        }
    }
    GroupMemoryBarrierWithGroupSync();

    // Now we map each lane to a cell in the probe and re-use the radiance values temporally
    uint  local_lane = (lds_ScreenProbes_Reprojection[probe_segment] & 0xFFFFu);
    uint2 seed       = min((group_id << 3) + uint2(local_lane & 7, local_lane >> 3),g_BufferDimensions-1);

    uv = (seed + 0.5f) / g_BufferDimensions;    // center on seed

    float2 velocity     = g_VelocityBuffer.Load(int3(seed, 0)).xy;
    float2 previous_uv  = uv - velocity;
    uint2  previous_pos = uint2(previous_uv * g_BufferDimensions);

    uint probe_mask = local_lane != 0xFFFFu ? g_ScreenProbes_PreviousProbeMaskBuffer[previous_pos / probe_size] : kGI1_InvalidId;

    if (local_lane != 0xFFFFu)
    {
        depth     = g_DepthBuffer.Load(int3(seed, 0)).x;
        normal    = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(seed, 0)).xyz - 1.0f);
        world_pos = ScreenProbes_transformPointProjection(uv, depth, g_ViewProjectionInverse);

        float2 probe_uv    = (ScreenProbes_UnpackSeed(probe_mask) + 0.5f) / g_BufferDimensions;
        float  probe_depth = g_PreviousDepthBuffer.Load(int3(ScreenProbes_UnpackSeed(probe_mask), 0)).x;
        float3 probe_pos   = ScreenProbes_transformPointProjection(probe_uv, probe_depth, g_PreviousViewProjectionInverse);

        float3 probe_normal    = normalize(2.0f * g_PreviousNormalBuffer.Load(int3(ScreenProbes_UnpackSeed(probe_mask), 0)).xyz - 1.0f);
        float4 probe_radiance  = g_ScreenProbes_PreviousProbeBuffer[((ScreenProbes_UnpackSeed(probe_mask) / g_ScreenProbesConstants.probe_size) * g_ScreenProbesConstants.probe_size) + cell];
        float3 probe_direction = ScreenProbes_mapToHemiOctahedron((cell + 0.5f) / g_ScreenProbesConstants.probe_size);

        float3 b1, b2;
        ScreenProbes_GetOrthoVectors(probe_normal, b1, b2);
        probe_direction = probe_direction.x * b1 + probe_direction.y * b2 + probe_direction.z * probe_normal;

        float3 hit_point       = probe_pos + probe_direction * (probe_radiance.w >= 65504.f ? MAX_HIT_DISTANCE : probe_radiance.w);
        float3 reprojected_dir = hit_point - world_pos;
        float  reprojected_len = length(reprojected_dir);

        reprojected_dir /= reprojected_len; // normalize

        if (dot(normal, reprojected_dir) > 0.0f)
        {
            float2 remap_uv         = ScreenProbes_mapToHemiOctahedronInverse(mul(reprojected_dir, ScreenProbes_CreateTBN(normal)));
            uint2  remap_cell       = min(uint2(saturate(remap_uv) * g_ScreenProbesConstants.probe_size),g_ScreenProbesConstants.probe_size-1);
            uint   remap_cell_index = remap_cell.x + remap_cell.y * g_ScreenProbesConstants.probe_size;
            uint4  remap_radiance   = ScreenProbes_QuantizeRadiance(float4(probe_radiance.xyz, reprojected_len));

            InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 0], remap_radiance.x);
            InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 1], remap_radiance.y);
            InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 2], remap_radiance.z);
            ScreenProbes_AccumulateDistance((remap_cell_index << 2) + 3, remap_radiance.w);
            InterlockedAdd(lds_ScreenProbes_RadianceSampleCounts[remap_cell_index], 1);
        }
    }
    GroupMemoryBarrierWithGroupSync();

    // Calculate the radiance backup value to be used for unvisited cells
    lds_ScreenProbes_RadianceBackup[local_index] = float4(ScreenProbes_RecoverRadiance(uint3(lds_ScreenProbes_RadianceValues[(local_index << 2) + 0],
                                                                                             lds_ScreenProbes_RadianceValues[(local_index << 2) + 1],
                                                                                             lds_ScreenProbes_RadianceValues[(local_index << 2) + 2])),
                                                                                             lds_ScreenProbes_RadianceSampleCounts[local_index] > 0.0f ? 1.0f : 0.0f);
    GroupMemoryBarrierWithGroupSync();

    for (uint stride = 1; stride < 64; stride <<= 1)
    {
        if (local_index < 64 / (2 * stride))
            lds_ScreenProbes_RadianceBackup[2 * (local_index + 1) * stride - 1] += lds_ScreenProbes_RadianceBackup[(2 * local_index + 1) * stride - 1];
        GroupMemoryBarrierWithGroupSync();
    }

    if (local_index == 0)
    {
        float4 total_radiance   = lds_ScreenProbes_RadianceBackup[64 - 1];
        float3 radiance         = total_radiance.xyz / max(total_radiance.w, 1.0f);
        float  empty_cell_count = (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size - total_radiance.w);

        lds_ScreenProbes_RadianceBackup[0] = float4(radiance / max(empty_cell_count, 1.0f), MAX_HIT_DISTANCE);
    }
    GroupMemoryBarrierWithGroupSync();

    // No probe found, this is a disocclusion
    if (local_lane == 0xFFFFu)
    {
        if (cell_index == 0)
        {
            uint2 probe  = (did / probe_size);

            if (!is_sky_pixel)
            {
                uint2 jitter = min(ScreenProbes_CalculateHaltonSequence(g_FrameIndex) * g_ScreenProbesConstants.probe_spawn_tile_size, g_ScreenProbesConstants.probe_spawn_tile_size - 1.0f);

                // Check whether this disoccluded tile won't be filled during the probe spawning pass.
                // If it won't be spawned, we append it to the list of "empty tiles" so the ray distribution can
                // get re-balanced to achieve adaptive sampling.
                if (any((jitter / probe_size) != (probe % (g_ScreenProbesConstants.probe_spawn_tile_size / probe_size))))
                {
                    uint empty_tile_index;
                    InterlockedAdd(g_ScreenProbes_EmptyTileCountBuffer[0], 1, empty_tile_index);

                    uint probe_count = (g_BufferDimensions.x + probe_size - 1) / probe_size;
                    uint probe_index = (probe.x + probe.y * probe_count);

                    g_ScreenProbes_EmptyTileBuffer[empty_tile_index] = probe_index;
                }
            }

            g_ScreenProbes_ProbeMaskBuffer[probe] = kGI1_InvalidId;
        }

        return; // reprojection failed :'(
    }

    // Reproject the spherical harmonics
    if (cell_index < 9)
    {
        uint2 probe          = (did / probe_size);
        uint2 previous_probe = (ScreenProbes_UnpackSeed(probe_mask) / probe_size);

        uint probe_count          = (g_BufferDimensions.x + probe_size - 1) / probe_size;
        uint probe_index          = (probe.x + probe.y * probe_count);
        uint previous_probe_index = (previous_probe.x + previous_probe.y * probe_count);

        if (cell_index == 0)
        {
            g_ScreenProbes_ProbeMaskBuffer[probe] = ScreenProbes_PackSeed(seed);
        }

        g_ScreenProbes_ProbeSHBuffer[9 * probe_index + cell_index] = g_ScreenProbes_PreviousProbeSHBuffer[9 * previous_probe_index + cell_index];
    }

    // And reproject the radiance
    float4 radiance = ScreenProbes_RecoverRadiance(uint4(lds_ScreenProbes_RadianceValues[(local_index << 2) + 0],
                                                         lds_ScreenProbes_RadianceValues[(local_index << 2) + 1],
                                                         lds_ScreenProbes_RadianceValues[(local_index << 2) + 2],
                                                         lds_ScreenProbes_RadianceValues[(local_index << 2) + 3]));

    uint sample_count = lds_ScreenProbes_RadianceSampleCounts[local_index];

    if (sample_count > 0)
    {
        radiance /= sample_count;
    }
    else
    {
        radiance = lds_ScreenProbes_RadianceBackup[0];
    }

    g_ScreenProbes_ProbeBuffer[did] = radiance;
}

[numthreads(64, 1, 1)]
void CountScreenProbes(in uint did : SV_DispatchThreadID)
{
    uint2 dims;
    g_ScreenProbes_ProbeCachedTileIndexBuffer.GetDimensions(dims.x, dims.y);

    if (did >= (dims.x * dims.y))
    {
        return; // out of bounds
    }

    uint cached_tile_index = g_ScreenProbes_ProbeCachedTileLRUBuffer[did];

    if (!((cached_tile_index & 0x80000000u) != 0))
    {
        uint2 cached_probe = uint2(cached_tile_index % dims.x, cached_tile_index / dims.x);

        float3 world_pos   = g_ScreenProbes_ProbeCachedTileIndexBuffer[cached_probe].xyz;
        float3 homogeneous = ScreenProbes_transformPointProjection(world_pos, g_ViewProjection);
        homogeneous.xy     = 0.5f * float2(homogeneous.x, -homogeneous.y) + 0.5f;

        if (all(homogeneous > 0.0f) && all(homogeneous < 1.0f))
        {
            uint2 probe_count = (g_BufferDimensions + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size;
            uint2 probe       = uint2(homogeneous.xy * probe_count);
            uint  probe_index = (probe.x + probe.y * probe_count.x);

            uint element_index;
            InterlockedAdd(g_ScreenProbes_ProbeCachedTileListElementCountBuffer[0], 1, element_index);

            uint index_in_tile;
            InterlockedAdd(g_ScreenProbes_ProbeCachedTileListCountBuffer[probe_index], 1, index_in_tile);

            g_ScreenProbes_ProbeCachedTileListElementBuffer[element_index] = uint4(did, probe_index, index_in_tile, 0);
        }
    }

    g_ScreenProbes_ProbeCachedTileLRUFlagBuffer[did] = 1;
}

[numthreads(64, 1, 1)]
void ScatterScreenProbes(in uint3 tid : SV_DispatchThreadID)
{
    uint did=tid.x+tid.y*4194240u;
    if (did >= g_ScreenProbes_ProbeCachedTileListElementCountBuffer[0])
    {
        return; // out of bounds
    }

    uint3 list_element  = g_ScreenProbes_ProbeCachedTileListElementBuffer[did].xyz;
    uint  scatter_index = g_ScreenProbes_ProbeCachedTileListIndexBuffer[list_element.y] + list_element.z;

    g_ScreenProbes_ProbeCachedTileListBuffer[scatter_index] = list_element.x;
}

[numthreads(64, 1, 1)]
void SpawnScreenProbes(in uint did : SV_DispatchThreadID)
{
    uint max_probe_spawn_width  = (g_BufferDimensions.x + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size;
    uint max_probe_spawn_height = (g_BufferDimensions.y + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size;

    if (did >= max_probe_spawn_width * max_probe_spawn_height)
    {
        return; // out of bounds
    }

    if (did % gAmdUpdateStride != g_FrameIndex % gAmdUpdateStride)
    {
        g_ScreenProbes_ProbeSpawnScanBuffer[did] = 0u;
        return;
    }
    uint2 probe  = uint2(did % max_probe_spawn_width, did / max_probe_spawn_width);
    // Local update ordinal avoids stride locking to the 256-phase Halton period.
    // Tile offset decorrelates candidates; stride1 retains the native sequence.
    uint jitter_frame = gAmdUpdateStride == 1u ? g_FrameIndex : g_FrameIndex / gAmdUpdateStride + did * 73u;
    uint2 jitter = min(ScreenProbes_CalculateHaltonSequence(jitter_frame) * g_ScreenProbesConstants.probe_spawn_tile_size, g_ScreenProbesConstants.probe_spawn_tile_size - 1.0f);
    uint2 seed   = min(probe * g_ScreenProbesConstants.probe_spawn_tile_size + jitter, g_BufferDimensions - 1);

    float3 normal       = g_GeometryNormalBuffer.Load(int3(seed, 0)).xyz;
    bool   is_sky_pixel = (dot(normal, normal) == 0.0f ? true : false);

    if (!is_sky_pixel)
    {
        g_ScreenProbes_PreviousProbeSpawnBuffer[did] = ScreenProbes_PackSeed(seed);
    }

    g_ScreenProbes_ProbeSpawnScanBuffer[did] = (!is_sky_pixel ? 1 : 0);
}

[numthreads(64, 1, 1)]
void CompactScreenProbes(in uint did : SV_DispatchThreadID)
{
    uint max_probe_spawn_width  = (g_BufferDimensions.x + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size;
    uint max_probe_spawn_height = (g_BufferDimensions.y + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size;

    if (did >= max_probe_spawn_width * max_probe_spawn_height)
    {
        return; // out of bounds
    }

    if (g_ScreenProbes_ProbeSpawnScanBuffer[did] == 0)
    {
        return; // probe was culled
    }

    uint probe_index = g_ScreenProbes_ProbeSpawnIndexBuffer[did];
    uint probe_seed  = g_ScreenProbes_PreviousProbeSpawnBuffer[did];
    uint probe_mask  = g_ScreenProbes_ProbeMaskBuffer[ScreenProbes_UnpackSeed(probe_seed) / g_ScreenProbesConstants.probe_size];

    // If we're not filling a hole from the reprojection, we can append this tile to the
    // list of "overridable tile"; that is, this is a valid candidate to be un-spawned in
    // favor of a disoccluded "empty tile" during the patching of the probes.
    if (probe_mask != uint(-1))
    {
        uint override_tile_index;
        InterlockedAdd(g_ScreenProbes_OverrideTileCountBuffer[0], 1, override_tile_index);

        g_ScreenProbes_OverrideTileBuffer[override_tile_index] = probe_index;
    }

    g_ScreenProbes_ProbeSpawnBuffer[probe_index] = probe_seed;
}

[numthreads(64, 1, 1)]
void PatchScreenProbes(in uint3 tid : SV_DispatchThreadID)
{
    uint did=tid.x+tid.y*4194240u;
    uint override_tile_count = g_ScreenProbes_OverrideTileCountBuffer[0];

    if (override_tile_count == 0 || did >= g_ScreenProbes_EmptyTileCountBuffer[0])
    {
        return; // out of bounds
    }

    uint probe_count = (g_BufferDimensions.x + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size;
    uint probe_index = g_ScreenProbes_EmptyTileBuffer[did];

    uint2 probe  = uint2(probe_index % probe_count, probe_index / probe_count);
    uint2 jitter = min(ScreenProbes_CalculateHaltonSequence(g_FrameIndex) * g_ScreenProbesConstants.probe_size, g_ScreenProbesConstants.probe_size - 1.0f);

    uint2  seed         = min(probe * g_ScreenProbesConstants.probe_size + jitter, g_BufferDimensions - 1);
    float3 normal       = g_GeometryNormalBuffer.Load(int3(seed, 0)).xyz;
    bool   is_sky_pixel = (dot(normal, normal) == 0.0f ? true : false);

    if (is_sky_pixel)
    {
        return; // sky pixel
    }

    ScreenProbes_Random random = ScreenProbes_MakeRandom(did, g_FrameIndex);
    uint index = random.randInt(override_tile_count);

    InterlockedExchange(g_ScreenProbes_ProbeSpawnBuffer[g_ScreenProbes_OverrideTileBuffer[index]], ScreenProbes_PackSeed(seed), index);
}

[numthreads(64, 1, 1)]
void SampleScreenProbes(in uint did : SV_DispatchThreadID, in uint local_id : SV_GroupThreadID)
{
    if (g_ScreenProbesConstants.probe_size != 8u) return;
    uint max_probe_spawn_count = ((g_BufferDimensions.x + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size)
                               * ((g_BufferDimensions.y + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size);
    uint probe_count           = g_ScreenProbes_ProbeSpawnScanBuffer[max_probe_spawn_count - 1]
                               + g_ScreenProbes_ProbeSpawnIndexBuffer[max_probe_spawn_count - 1];

    uint2 cell_and_probe_index = ScreenProbes_GetCellAndProbeIndex(did);
    uint  cell_index           = cell_and_probe_index.x;
    uint  probe_index          = cell_and_probe_index.y;

    uint2 cell  = uint2(cell_index % g_ScreenProbesConstants.probe_size, cell_index / g_ScreenProbesConstants.probe_size);
    uint2 seed  = (probe_index < probe_count ? ScreenProbes_UnpackSeed(g_ScreenProbes_ProbeSpawnBuffer[probe_index]) : uint2(0, 0));
    uint2 probe = (seed / g_ScreenProbesConstants.probe_size);
    uint2 pos   = (probe * g_ScreenProbesConstants.probe_size) + cell;

    float2 uv        = (seed + 0.5f) / g_BufferDimensions;
    float  depth     = g_DepthBuffer.Load(int3(seed, 0)).x;
    float3 normal    = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(seed, 0)).xyz - 1.0f);
    float3 world_pos = ScreenProbes_transformPointProjection(uv, depth, g_ViewProjectionInverse);

    uint  previous_probe_mask = kGI1_InvalidId;
    float cell_size           = distance(g_Eye, world_pos) * g_ScreenProbesConstants.cell_size;
    int2  probe_res           = int2((g_BufferDimensions + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size);

    uint2 dims;
    g_ScreenProbes_ProbeCachedTileIndexBuffer.GetDimensions(dims.x, dims.y);

    if (local_id == 0)
    {
        lds_ScreenProbes_RadianceReuseSampleCount = 0;
    }

    lds_ScreenProbes_RadianceValues[(local_id << 2) + 0] = 0;
    lds_ScreenProbes_RadianceValues[(local_id << 2) + 1] = 0;
    lds_ScreenProbes_RadianceValues[(local_id << 2) + 2] = 0;
    lds_ScreenProbes_RadianceValues[(local_id << 2) + 3] = 0;
    lds_ScreenProbes_RadianceSampleCounts[local_id] = 0;
    GroupMemoryBarrierWithGroupSync();

    if (probe_index < probe_count)
    {
        const int kRadius = 1;

        for (int y = -kRadius; y <= kRadius; ++y)
        {
            for (int x = -kRadius; x <= kRadius; ++x)
            {
                int2 tap = int2(probe) + int2(x, y);

                if (any(tap < 0) || any(tap >= probe_res))
                {
                    continue;   // out of bounds
                }

                uint probe_mask = g_ScreenProbes_ProbeMaskBuffer[tap];

                if (probe_mask == kGI1_InvalidId)
                {
                    continue;   // invalid probe
                }

                if (x == 0 && y == 0)
                {
                    previous_probe_mask = probe_mask;
                }

                float2 probe_uv    = (ScreenProbes_UnpackSeed(probe_mask) + 0.5f) / g_BufferDimensions;
                float  probe_depth = g_DepthBuffer.Load(int3(ScreenProbes_UnpackSeed(probe_mask), 0)).x;
                float3 probe_pos   = ScreenProbes_transformPointProjection(probe_uv, probe_depth, g_ViewProjectionInverse);

                if (abs(dot(probe_pos - world_pos, normal)) > cell_size)
                {
                    continue;   // prevent leaks from faraway probes
                }

                float3 probe_normal    = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(ScreenProbes_UnpackSeed(probe_mask), 0)).xyz - 1.0f);
                float4 probe_radiance  = g_ScreenProbes_ProbeBuffer[((ScreenProbes_UnpackSeed(probe_mask) / g_ScreenProbesConstants.probe_size) * g_ScreenProbesConstants.probe_size) + cell];
                float3 probe_direction = ScreenProbes_mapToHemiOctahedron((cell + 0.5f) / g_ScreenProbesConstants.probe_size);

                float3 b1, b2;
                ScreenProbes_GetOrthoVectors(probe_normal, b1, b2);
                probe_direction = probe_direction.x * b1 + probe_direction.y * b2 + probe_direction.z * probe_normal;

                float3 hit_point       = probe_pos + probe_direction * (probe_radiance.w >= 65504.f ? MAX_HIT_DISTANCE : probe_radiance.w);
                float3 reprojected_dir = hit_point - world_pos;
                float  reprojected_len = length(reprojected_dir);

                reprojected_dir /= reprojected_len; // normalize

                if (dot(normal, reprojected_dir) < 0.0f)
                {
                    continue;   // oriented hemispheres do not overlap
                }

                if (x == 0 && y == 0)
                {
                    InterlockedAdd(lds_ScreenProbes_RadianceReuseSampleCount, 1);
                }

                float2 remap_uv         = ScreenProbes_mapToHemiOctahedronInverse(mul(reprojected_dir, ScreenProbes_CreateTBN(normal)));
                uint2  remap_cell       = min(uint2(saturate(remap_uv) * g_ScreenProbesConstants.probe_size),g_ScreenProbesConstants.probe_size-1);
                uint   remap_cell_index = remap_cell.x + remap_cell.y * g_ScreenProbesConstants.probe_size;
                uint4  remap_radiance   = ScreenProbes_QuantizeRadiance(float4(probe_radiance.xyz, reprojected_len));

                InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 0], remap_radiance.x);
                InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 1], remap_radiance.y);
                InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 2], remap_radiance.z);
                ScreenProbes_AccumulateDistance((remap_cell_index << 2) + 3, remap_radiance.w);
                InterlockedAdd(lds_ScreenProbes_RadianceSampleCounts[remap_cell_index], 1);
            }
        }
    }
    GroupMemoryBarrierWithGroupSync();

    if (lds_ScreenProbes_RadianceReuseSampleCount > 0)
    {
        previous_probe_mask = kGI1_InvalidId;
    }

    if (probe_index < probe_count)
    {
        float2 previous_probe_uv     = (ScreenProbes_UnpackSeed(previous_probe_mask == kGI1_InvalidId ? 0u : previous_probe_mask) + 0.5f) / g_BufferDimensions;
        float  previous_probe_depth  = g_DepthBuffer.Load(int3(ScreenProbes_UnpackSeed(previous_probe_mask == kGI1_InvalidId ? 0u : previous_probe_mask), 0)).x;
        float3 previous_probe_normal = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(ScreenProbes_UnpackSeed(previous_probe_mask == kGI1_InvalidId ? 0u : previous_probe_mask), 0)).xyz - 1.0f);
        float3 previous_probe_pos    = ScreenProbes_transformPointProjection(previous_probe_uv, previous_probe_depth, g_ViewProjectionInverse);

        uint evicted_probe_mask = kGI1_InvalidId;
        uint updated_probe_mask = kGI1_InvalidId;

        float best_evicted_probe_score = cell_size;
        float best_updated_probe_score = cell_size;

        const int kRadius = 1;

        for (int y = -kRadius; y <= kRadius; ++y)
        {
            for (int x = -kRadius; x <= kRadius; ++x)
            {
                int2 tap = probe + int2(x, y);

                if (any(tap < 0) || any(tap >= probe_res))
                {
                    continue;   // out of bounds
                }

                uint probe_index = uint(tap.x + tap.y * probe_res.x);

                uint cached_tile_count = g_ScreenProbes_ProbeCachedTileListCountBuffer[probe_index];
                uint cached_tile_index = g_ScreenProbes_ProbeCachedTileListIndexBuffer[probe_index];

                for (uint i = 0; i < cached_tile_count; ++i)
                {
                    uint  cached_tile  = g_ScreenProbes_ProbeCachedTileListBuffer[cached_tile_index + i];
                    uint  cached_index = g_ScreenProbes_ProbeCachedTileLRUBuffer[cached_tile];
                    uint2 cached_probe = uint2(cached_index % dims.x, cached_index / dims.x);
                    uint2 cached_pos   = (cached_probe * g_ScreenProbesConstants.probe_size) + cell;

                    float4 cached_probe_pos    = g_ScreenProbes_ProbeCachedTileIndexBuffer[cached_probe];
                    float3 cached_probe_normal = normalize(ScreenProbes_unpackNormal(asuint(cached_probe_pos.w)));

                    if (abs(dot(cached_probe_pos.xyz - world_pos, normal)) < cell_size)
                    {
                        float updated_probe_score = distance(cached_probe_pos.xyz, world_pos);

                        if (updated_probe_score < best_updated_probe_score && dot(normal, cached_probe_normal) > 0.95f)
                        {
                            updated_probe_mask       = cached_tile;
                            best_updated_probe_score = updated_probe_score;
                        }

                        float4 cached_probe_radiance  = g_ScreenProbes_ProbeCachedTileBuffer[cached_pos];
                        float3 cached_probe_direction = ScreenProbes_mapToHemiOctahedron((cell + 0.5f) / g_ScreenProbesConstants.probe_size);

                        float3 b1, b2;
                        ScreenProbes_GetOrthoVectors(cached_probe_normal, b1, b2);
                        cached_probe_direction = cached_probe_direction.x * b1 + cached_probe_direction.y * b2 + cached_probe_direction.z * cached_probe_normal;

                        float3 hit_point       = cached_probe_pos.xyz + cached_probe_direction * (cached_probe_radiance.w >= 65504.f ? MAX_HIT_DISTANCE : cached_probe_radiance.w);
                        float3 reprojected_dir = hit_point - world_pos;
                        float  reprojected_len = length(reprojected_dir);

                        reprojected_dir /= reprojected_len; // normalize

                        if (dot(normal, reprojected_dir) > 0.0f)
                        {
                            float2 remap_uv         = ScreenProbes_mapToHemiOctahedronInverse(mul(reprojected_dir, ScreenProbes_CreateTBN(normal)));
                            uint2  remap_cell       = min(uint2(saturate(remap_uv) * g_ScreenProbesConstants.probe_size),g_ScreenProbesConstants.probe_size-1);
                            uint   remap_cell_index = remap_cell.x + remap_cell.y * g_ScreenProbesConstants.probe_size;
                            uint4  remap_radiance   = ScreenProbes_QuantizeRadiance(float4(cached_probe_radiance.xyz, reprojected_len));

                            InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 0], remap_radiance.x);
                            InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 1], remap_radiance.y);
                            InterlockedAdd(lds_ScreenProbes_RadianceValues[(remap_cell_index << 2) + 2], remap_radiance.z);
                            ScreenProbes_AccumulateDistance((remap_cell_index << 2) + 3, remap_radiance.w);
                            InterlockedAdd(lds_ScreenProbes_RadianceSampleCounts[remap_cell_index], 1);
                        }
                    }

                    if (previous_probe_mask != kGI1_InvalidId)
                    {
                        if (abs(dot(cached_probe_pos.xyz - previous_probe_pos, previous_probe_normal)) < cell_size)
                        {
                            float evicted_probe_score = distance(cached_probe_pos.xyz, previous_probe_pos);

                            if (evicted_probe_score < best_evicted_probe_score && dot(previous_probe_normal, cached_probe_normal) > 0.95f)
                            {
                                evicted_probe_mask       = cached_tile;
                                best_evicted_probe_score = evicted_probe_score;
                            }
                        }
                    }
                }
            }
        }

        if (cell_index == 0)
        {
            if (previous_probe_mask != kGI1_InvalidId)
            {
                if (evicted_probe_mask == kGI1_InvalidId)
                {
                    InterlockedAdd(g_ScreenProbes_ProbeCachedTileLRUCountBuffer[0], 1, evicted_probe_mask);

                    evicted_probe_mask = evicted_probe_mask < dims.x * dims.y
                        ? (evicted_probe_mask | 0x80000000u) : kGI1_InvalidId;
                }
                else
                {
                    uint cached_tile_flag;
                    InterlockedCompareExchange(g_ScreenProbes_ProbeCachedTileLRUFlagBuffer[evicted_probe_mask], 1, 0, cached_tile_flag);

                    if (cached_tile_flag != 1)
                    {
                        evicted_probe_mask = kGI1_InvalidId;
                    }
                }
            }

            if (updated_probe_mask != kGI1_InvalidId)
            {
                uint cached_tile_flag;
                InterlockedCompareExchange(g_ScreenProbes_ProbeCachedTileLRUFlagBuffer[updated_probe_mask], 1, 0, cached_tile_flag);

                if (cached_tile_flag != 1)
                {
                    updated_probe_mask = kGI1_InvalidId;
                }
            }

            g_ScreenProbes_ProbeSpawnProbeBuffer[did / (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size)] = uint2(evicted_probe_mask, updated_probe_mask);
        }
    }
    GroupMemoryBarrierWithGroupSync();

    float  total_weight      = float(lds_ScreenProbes_RadianceSampleCounts[local_id]);
    float4 previous_radiance = ScreenProbes_RecoverRadiance(uint4(lds_ScreenProbes_RadianceValues[(local_id << 2) + 0],
                                                                  lds_ScreenProbes_RadianceValues[(local_id << 2) + 1],
                                                                  lds_ScreenProbes_RadianceValues[(local_id << 2) + 2],
                                                                  lds_ScreenProbes_RadianceValues[(local_id << 2) + 3]));

    if (total_weight > 0.0f)
    {
        previous_radiance /= total_weight;
    }
    else
    {
        previous_radiance.w = -1.0f;
    }

    float3 direction = ScreenProbes_mapToHemiOctahedron((cell + 0.5f) / g_ScreenProbesConstants.probe_size);
    float  radiance  = ScreenProbes_luminance(previous_radiance.xyz) * dot(direction, float3(0.0f, 0.0f, 1.0f));

    ScreenProbes_ScanRadiance(local_id, radiance);  // build our sampling CDF

    if (probe_index >= probe_count)
    {
        return; // out of bounds
    }

    // Native DISABLE_SPECULAR_MATERIALS branch: importance sample the
    // temporally/spatially reconstructed radiance CDF on the surface hemisphere.
    ScreenProbes_Random randomNG = ScreenProbes_MakeRandom(did, g_FrameIndex);
    uint sampled_cell_index = ScreenProbes_FindCellIndex(local_id, randomNG.rand());
    uint2 sampled_cell = (total_weight > 0.f ? uint2(sampled_cell_index % g_ScreenProbesConstants.probe_size, sampled_cell_index / g_ScreenProbesConstants.probe_size) : cell);
    direction = ScreenProbes_mapToHemiOctahedron((sampled_cell + randomNG.rand2()) / g_ScreenProbesConstants.probe_size);
    float3 b1,b2;
    ScreenProbes_GetOrthoVectors(normal,b1,b2);
    direction = direction.x*b1 + direction.y*b2 + direction.z*normal;

    g_ScreenProbes_PreviousProbeBuffer[pos]    = previous_radiance;
    g_ScreenProbes_ProbeSpawnSampleBuffer[did] = ScreenProbes_PackSample(direction);
}
[numthreads(64, 1, 1)]
void BlendScreenProbes(in uint did : SV_DispatchThreadID, in uint local_id : SV_GroupThreadID)
{
    if (g_ScreenProbesConstants.probe_size != 8u) return;
    uint max_probe_spawn_count = ((g_BufferDimensions.x + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size)
                               * ((g_BufferDimensions.y + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size);
    uint probe_count           = g_ScreenProbes_ProbeSpawnScanBuffer[max_probe_spawn_count - 1]
                               + g_ScreenProbes_ProbeSpawnIndexBuffer[max_probe_spawn_count - 1];

    uint2 cell_and_probe_index = ScreenProbes_GetCellAndProbeIndex(did);
    uint  cell_index           = cell_and_probe_index.x;
    uint  probe_index          = cell_and_probe_index.y;

    uint2 cell  = uint2(cell_index % g_ScreenProbesConstants.probe_size, cell_index / g_ScreenProbesConstants.probe_size);
    uint2 seed  = (probe_index < probe_count ? ScreenProbes_UnpackSeed(g_ScreenProbes_ProbeSpawnBuffer[probe_index]) : uint2(0, 0));
    uint2 probe = (seed / g_ScreenProbesConstants.probe_size);
    uint2 pos   = (probe * g_ScreenProbesConstants.probe_size) + cell;

    // Initialize our LDS...
    {
        lds_ScreenProbes_RadianceValues[(local_id << 2) + 0] = 0;
        lds_ScreenProbes_RadianceValues[(local_id << 2) + 1] = 0;
        lds_ScreenProbes_RadianceValues[(local_id << 2) + 2] = 0;
        lds_ScreenProbes_RadianceValues[(local_id << 2) + 3] = 0;
        lds_ScreenProbes_RadianceSampleCounts[local_id] = 0;
    }
    GroupMemoryBarrierWithGroupSync();

    // ... and accumulate into the sampled cells
    if (probe_index < probe_count)
    {
        float3 normal    = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(seed, 0)).xyz - 1.0f);
        float3 direction = ScreenProbes_UnpackSample(g_ScreenProbes_ProbeSpawnSampleBuffer[did]);
        float4 radiance  = ScreenProbes_UnpackRadiance(g_ScreenProbes_ProbeSpawnRadianceBuffer[did]);

        radiance.w = radiance.w >= 65504.f ? MAX_HIT_DISTANCE : radiance.w;
        uint4 quantized_radiance = ScreenProbes_QuantizeRadiance(radiance);
        uint2 sampled_cell       = min(uint2(saturate(ScreenProbes_mapToHemiOctahedronInverse(mul(direction, ScreenProbes_CreateTBN(normal)))) * g_ScreenProbesConstants.probe_size),g_ScreenProbesConstants.probe_size-1);
        uint  sampled_cell_index = sampled_cell.x + sampled_cell.y * g_ScreenProbesConstants.probe_size;

        InterlockedAdd(lds_ScreenProbes_RadianceValues[(sampled_cell_index << 2) + 0], quantized_radiance.x);
        InterlockedAdd(lds_ScreenProbes_RadianceValues[(sampled_cell_index << 2) + 1], quantized_radiance.y);
        InterlockedAdd(lds_ScreenProbes_RadianceValues[(sampled_cell_index << 2) + 2], quantized_radiance.z);
        ScreenProbes_AccumulateDistance((sampled_cell_index << 2) + 3, quantized_radiance.w);
        InterlockedAdd(lds_ScreenProbes_RadianceSampleCounts[sampled_cell_index], 1);
    }
    GroupMemoryBarrierWithGroupSync();

    // Calculate the radiance backup value to be used for untraced cells
    lds_ScreenProbes_RadianceBackup[local_id] = float4(ScreenProbes_RecoverRadiance(uint3(lds_ScreenProbes_RadianceValues[(local_id << 2) + 0],
                                                                                          lds_ScreenProbes_RadianceValues[(local_id << 2) + 1],
                                                                                          lds_ScreenProbes_RadianceValues[(local_id << 2) + 2])),
                                                                                          lds_ScreenProbes_RadianceSampleCounts[local_id] > 0.0f ? 1.0f : 0.0f);
    GroupMemoryBarrierWithGroupSync();

    for (uint stride = 1; stride < 64; stride <<= 1)
    {
        if (local_id < 64 / (2 * stride))
            lds_ScreenProbes_RadianceBackup[2 * (local_id + 1) * stride - 1] += lds_ScreenProbes_RadianceBackup[(2 * local_id + 1) * stride - 1];
        GroupMemoryBarrierWithGroupSync();
    }

    if (local_id == 0)
    {
        float4 total_radiance   = lds_ScreenProbes_RadianceBackup[64 - 1];
        float3 radiance         = total_radiance.xyz / max(total_radiance.w, 1.0f);
        float  empty_cell_count = (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size - total_radiance.w);

        lds_ScreenProbes_RadianceBackup[0] = float4(radiance / max(empty_cell_count, 1.0f), MAX_HIT_DISTANCE);
    }
    GroupMemoryBarrierWithGroupSync();

    // We can now map back to our regular probe grid
    if (probe_index >= probe_count)
    {
        return; // out of bounds
    }

    float4 radiance = ScreenProbes_RecoverRadiance(uint4(lds_ScreenProbes_RadianceValues[(local_id << 2) + 0],
                                                         lds_ScreenProbes_RadianceValues[(local_id << 2) + 1],
                                                         lds_ScreenProbes_RadianceValues[(local_id << 2) + 2],
                                                         lds_ScreenProbes_RadianceValues[(local_id << 2) + 3]));

    uint sample_count = lds_ScreenProbes_RadianceSampleCounts[local_id];

    if (sample_count > 0)
    {
        radiance /= sample_count;
    }
    else
    {
        radiance = lds_ScreenProbes_RadianceBackup[0];
    }

    float4 previous_radiance = g_ScreenProbes_PreviousProbeBuffer[pos];

    if (previous_radiance.w > 0.0f)
    {
        float lumaA = ScreenProbes_luminance(radiance.xyz);
        float lumaB = ScreenProbes_luminance(previous_radiance.xyz);

        // Shadow-preserving biased temporal hysteresis (inspired by: https://www.youtube.com/watch?v=WzpLWzGvFK4&t=630s)
        float temporal_blend = ScreenProbes_squared(clamp(max(lumaA - lumaB - min(lumaA, lumaB), 0.0f) / max(max(lumaA, lumaB), 1e-4f), 0.0f, 0.95f));

        radiance = lerp(radiance, previous_radiance, temporal_blend);
    }

    uint2 dims;
    g_ScreenProbes_ProbeCachedTileIndexBuffer.GetDimensions(dims.x, dims.y);

    uint evicted_probe_mask = g_ScreenProbes_ProbeSpawnProbeBuffer[did / (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size)].x;
    uint updated_probe_mask = g_ScreenProbes_ProbeSpawnProbeBuffer[did / (g_ScreenProbesConstants.probe_size * g_ScreenProbesConstants.probe_size)].y;

    if (evicted_probe_mask != kGI1_InvalidId && evicted_probe_mask >= g_ScreenProbes_ProbeCachedTileLRUCountBuffer[0])
    {
        if ((evicted_probe_mask & 0x80000000u) != 0)
        {
            evicted_probe_mask &= ~0x80000000u; // unmask

            g_ScreenProbes_ProbeCachedTileLRUBuffer[evicted_probe_mask]    &= ~0x80000000u;
            g_ScreenProbes_ProbeCachedTileLRUFlagBuffer[evicted_probe_mask] = 0;
        }

        uint  cached_index = g_ScreenProbes_ProbeCachedTileLRUBuffer[evicted_probe_mask];
        uint2 cached_probe = uint2(cached_index % dims.x, cached_index / dims.x);
        uint2 cached_pos   = (cached_probe * g_ScreenProbesConstants.probe_size) + cell;

        if (cell_index == 0)
        {
            uint previous_probe_mask = g_ScreenProbes_ProbeMaskBuffer[probe];

            uint cached_tile_mru_index;
            InterlockedAdd(g_ScreenProbes_ProbeCachedTileMRUCountBuffer[0], 1, cached_tile_mru_index);

            g_ScreenProbes_ProbeCachedTileMRUBuffer[evicted_probe_mask] = cached_tile_mru_index;

            float2 previous_uv     = (ScreenProbes_UnpackSeed(previous_probe_mask == kGI1_InvalidId ? 0u : previous_probe_mask) + 0.5f) / g_BufferDimensions;
            float  previous_depth  = g_DepthBuffer.Load(int3(ScreenProbes_UnpackSeed(previous_probe_mask == kGI1_InvalidId ? 0u : previous_probe_mask), 0)).x;
            float3 previous_normal = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(ScreenProbes_UnpackSeed(previous_probe_mask == kGI1_InvalidId ? 0u : previous_probe_mask), 0)).xyz - 1.0f);
            float3 previous_world  = ScreenProbes_transformPointProjection(previous_uv, previous_depth, g_ViewProjectionInverse);

            g_ScreenProbes_ProbeCachedTileIndexBuffer[cached_probe] = float4(previous_world, asfloat(ScreenProbes_packNormal(previous_normal)));
        }

        g_ScreenProbes_ProbeCachedTileBuffer[cached_pos] = g_ScreenProbes_ProbeBuffer[pos];
    }

    if (updated_probe_mask != kGI1_InvalidId && updated_probe_mask >= g_ScreenProbes_ProbeCachedTileLRUCountBuffer[0])
    {
        uint  cached_index = g_ScreenProbes_ProbeCachedTileLRUBuffer[updated_probe_mask];
        uint2 cached_probe = uint2(cached_index % dims.x, cached_index / dims.x);
        uint2 cached_pos   = (cached_probe * g_ScreenProbesConstants.probe_size) + cell;

        if (cell_index == 0)
        {
            g_ScreenProbes_ProbeCachedTileLRUFlagBuffer[updated_probe_mask] = 1;
        }

        g_ScreenProbes_ProbeCachedTileBuffer[cached_pos] = radiance;
    }

    if (cell_index == 0)
    {
        g_ScreenProbes_ProbeMaskBuffer[probe] = ScreenProbes_PackSeed(seed);
    }

    g_ScreenProbes_ProbeBuffer[pos] = radiance;
}

[numthreads(64, 1, 1)]
void ReorderScreenProbes(in uint did : SV_DispatchThreadID)
{
    uint2 dims;
    g_ScreenProbes_ProbeCachedTileIndexBuffer.GetDimensions(dims.x, dims.y);

    if (did >= (dims.x * dims.y))
    {
        return; // out of bounds
    }

    uint cached_tile_index  = g_ScreenProbes_ProbeCachedTileLRUBuffer[did];
    uint cached_tile_flag   = g_ScreenProbes_ProbeCachedTileLRUFlagBuffer[did];
    uint cached_tile_offset = g_ScreenProbes_ProbeCachedTileLRUIndexBuffer[did];

    if (cached_tile_flag == 0)
    {
        cached_tile_offset = g_ScreenProbes_ProbeCachedTileMRUBuffer[did] + g_ScreenProbes_ProbeCachedTileLRUIndexBuffer[dims.x * dims.y];
    }

    g_ScreenProbes_PreviousProbeCachedTileLRUBuffer[cached_tile_offset] = cached_tile_index;
}

[numthreads(64, 1, 1)]
void FilterScreenProbes(in uint did : SV_DispatchThreadID)
{
    uint max_probe_spawn_count = ((g_BufferDimensions.x + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size)
                               * ((g_BufferDimensions.y + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size);
    uint probe_count           = g_ScreenProbes_ProbeSpawnScanBuffer[max_probe_spawn_count - 1]
                               + g_ScreenProbes_ProbeSpawnIndexBuffer[max_probe_spawn_count - 1];

    uint2 cell_and_probe_index = ScreenProbes_GetCellAndProbeIndex(did);
    uint  cell_index           = cell_and_probe_index.x;
    uint  probe_index          = cell_and_probe_index.y;

    if (probe_index >= probe_count)
    {
        return; // out of bounds
    }

    uint2 cell  = uint2(cell_index % g_ScreenProbesConstants.probe_size, cell_index / g_ScreenProbesConstants.probe_size);
    uint2 seed  = ScreenProbes_UnpackSeed(g_ScreenProbes_ProbeSpawnBuffer[probe_index]);
    uint2 probe = (seed / g_ScreenProbesConstants.probe_size);
    uint2 pos   = (probe * g_ScreenProbesConstants.probe_size) + cell;

    float2 uv        = (seed + 0.5f) / g_BufferDimensions;
    float  depth     = g_DepthBuffer.Load(int3(seed, 0)).x;
    float3 normal    = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(seed, 0)).xyz - 1.0f);
    float3 world_pos = ScreenProbes_transformPointProjection(uv, depth, g_ViewProjectionInverse);
    float  cell_size = distance(g_Eye, world_pos) * g_ScreenProbesConstants.cell_size;

    float4 radiance     = g_ScreenProbes_PreviousProbeBuffer[pos];
    radiance.w = radiance.w >= 65504.f ? MAX_HIT_DISTANCE : radiance.w;
    float3 direction    = ScreenProbes_mapToHemiOctahedron((cell + 0.5f) / g_ScreenProbesConstants.probe_size);
    float  hit_distance = radiance.w;
    float  total_weight = 1.0f;

    float3 b1, b2;
    ScreenProbes_GetOrthoVectors(normal, b1, b2);
    direction = direction.x * b1 + direction.y * b2 + direction.z * normal;

    const int kRadius = 3;
    const int kSize   = (kRadius << 1);

    for (int i = 0; i < kSize; ++i)
    {
        int  step       = (((i & 1) << 1) - 1) * ((i >> 1) + 1);
        uint probe_mask = ScreenProbes_FindClosestProbe(seed, step * g_BlurDirection);

        if (probe_mask == kGI1_InvalidId)
        {
            continue;   // invalid probe
        }

        uint2  probe_seed   = ScreenProbes_UnpackSeed(probe_mask);
        float2 probe_uv     = (probe_seed + 0.5f) / g_BufferDimensions;
        float  probe_depth  = g_DepthBuffer.Load(int3(probe_seed, 0)).x;
        float3 probe_normal = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(probe_seed, 0)).xyz - 1.0f);
        float3 probe_world  = ScreenProbes_transformPointProjection(probe_uv, probe_depth, g_ViewProjectionInverse);

        if (abs(dot(probe_world - world_pos, normal)) > cell_size || dot(direction, probe_normal) < 0.0f)
        {
            continue;   // oriented hemispheres do not overlap
        }

        uint2 probe_cell = min(uint2(saturate(ScreenProbes_mapToHemiOctahedronInverse(mul(direction, ScreenProbes_CreateTBN(probe_normal)))) * g_ScreenProbesConstants.probe_size),g_ScreenProbesConstants.probe_size-1);
        uint2 probe_tile = (probe_seed / g_ScreenProbesConstants.probe_size);
        uint2 probe_pos  = (probe_tile * g_ScreenProbesConstants.probe_size) + probe_cell;

        ScreenProbes_GetOrthoVectors(probe_normal, b1, b2);
        float3 probe_direction = ScreenProbes_mapToHemiOctahedron((probe_cell + 0.5f) / g_ScreenProbesConstants.probe_size);
        probe_direction = normalize(probe_direction.x * b1 + probe_direction.y * b2 + probe_direction.z * probe_normal);

        float neighbor_distance = g_ScreenProbes_PreviousProbeBuffer[probe_pos].w;
        neighbor_distance = neighbor_distance >= 65504.f ? MAX_HIT_DISTANCE : neighbor_distance;
        float  probe_hit_distance = min(neighbor_distance, hit_distance);
        float3 hit_point          = probe_world + probe_direction * probe_hit_distance;
        float3 reprojected_dir    = normalize(hit_point - world_pos);

        if (dot(direction, reprojected_dir) < kGI1_AngleThreshold)
        {
            continue;   // skip probes with high angle error after hit reprojection
        }

        float weight = pow(saturate(1.0f - abs(ScreenProbes_toLinearDepth(probe_depth, g_NearFar) - ScreenProbes_toLinearDepth(depth, g_NearFar)) / ScreenProbes_toLinearDepth(depth, g_NearFar)), 8.0f);

        radiance     += weight * float4(ScreenProbes_RemoveNaNs(g_ScreenProbes_PreviousProbeBuffer[probe_pos].xyz), probe_hit_distance);
        total_weight += weight;

        hit_distance = radiance.w / total_weight;
    }

    g_ScreenProbes_ProbeBuffer[pos] = (radiance / total_weight);
}

[numthreads(64, 1, 1)]
void ProjectScreenProbes(in uint did : SV_DispatchThreadID, in uint local_id : SV_GroupThreadID)
{
    if (g_ScreenProbesConstants.probe_size != 8u) return;
    uint max_probe_spawn_count = ((g_BufferDimensions.x + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size)
                               * ((g_BufferDimensions.y + g_ScreenProbesConstants.probe_spawn_tile_size - 1) / g_ScreenProbesConstants.probe_spawn_tile_size);
    uint probe_count           = g_ScreenProbes_ProbeSpawnScanBuffer[max_probe_spawn_count - 1]
                               + g_ScreenProbes_ProbeSpawnIndexBuffer[max_probe_spawn_count - 1];

    uint2 cell_and_probe_index = ScreenProbes_GetCellAndProbeIndex(did);
    uint  cell_index           = cell_and_probe_index.x;
    uint  probe_index          = cell_and_probe_index.y;

    uint2 cell      = uint2(cell_index % g_ScreenProbesConstants.probe_size, cell_index / g_ScreenProbesConstants.probe_size);
    uint2 seed      = (probe_index < probe_count ? ScreenProbes_UnpackSeed(g_ScreenProbes_ProbeSpawnBuffer[probe_index]) : uint2(0, 0));
    uint2 probe     = (seed / g_ScreenProbesConstants.probe_size);
    uint2 probe_pos = (probe * g_ScreenProbesConstants.probe_size) + cell;

    // Compute our SH probe
    if (probe_index < probe_count)
    {
        float3 normal    = normalize(2.0f * g_GeometryNormalBuffer.Load(int3(seed, 0)).xyz - 1.0f);
        float3 radiance  = g_ScreenProbes_ProbeBuffer[probe_pos].xyz / g_ScreenProbesConstants.probe_size;
        float3 direction = ScreenProbes_mapToHemiOctahedron((cell + 0.5f) / g_ScreenProbesConstants.probe_size);

        float3 b1, b2;
        ScreenProbes_GetOrthoVectors(normal, b1, b2);
        direction = direction.x * b1 + direction.y * b2 + direction.z * normal;

        float direction_sh[9];
        ScreenProbes_SH_GetCoefficients(direction, direction_sh);

        for (uint j = 0; j < 9; ++j)
        {
            lds_ScreenProbes_ProbeSHBuffer[9 * local_id + j] = float4(direction_sh[j] * radiance, 1.0f);
        }
    }
    GroupMemoryBarrierWithGroupSync();

    if (probe_index >= probe_count)
    {
        return; // out of bounds
    }

    // Resolve the probe and write out the SH coefficients
    uint sh_index = cell.x + cell.y * g_ScreenProbesConstants.probe_size;

    if (sh_index < 9)
    {
        float4 irradiance_sh = float4(0.0f, 0.0f, 0.0f, 0.0f);

        uint2 offset = (uint2(local_id & 7, local_id >> 3) / g_ScreenProbesConstants.probe_size) * g_ScreenProbesConstants.probe_size;

        for (uint y = 0; y < g_ScreenProbesConstants.probe_size; ++y)
        {
            for (uint x = 0; x < g_ScreenProbesConstants.probe_size; ++x)
            {
                uint2 pos   = uint2(x, y) + offset;
                uint  index = pos.x + (pos.y << 3);

                irradiance_sh += lds_ScreenProbes_ProbeSHBuffer[9 * index + sh_index];
            }
        }

        uint index = probe.x + probe.y * ((g_BufferDimensions.x + g_ScreenProbesConstants.probe_size - 1) / g_ScreenProbesConstants.probe_size);

        g_ScreenProbes_ProbeSHBuffer[9 * index + sh_index] = ScreenProbes_PackSHColor(irradiance_sh);
    }
}
