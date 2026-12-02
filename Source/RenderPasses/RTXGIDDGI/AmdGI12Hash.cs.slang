/*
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
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
*/
// Native GI-1.2 tile lifecycle, temporal radiance and multibounce resolve.
// Port of Capsaicin v1.3 / 914b915 gi1.comp 1715-1757,1948-1989,2116-2385.
#include "AmdGI12HashGrid.slang"
#include "AmdGI12ScreenProbes.slang"

// Exact native denoiser sanitization, private to avoid cross-module definitions.
float3 HashGridCache_RemoveNaNs(float3 color)
{
    color /= (1.0f + color);
    color = saturate(color);
    color /= max(1.0f - color, 1e-4f);
    return color;
}

[numthreads(64, 1, 1)]
void PurgeTiles(in uint3 tid : SV_DispatchThreadID)
{
    uint did=tid.x+tid.y*4194240u;
    if (did >= g_HashGridCache_PreviousPackedTileCountBuffer[0])
    {
        return; // out of bounds
    }

    // We opt for calculating the decay of each tile from the
    // current frame index, as it saves many writes per frame
    // and is quite a bit faster than having to decrement all
    // cell's decay values.
    uint tile_index = g_HashGridCache_PreviousPackedTileIndexBuffer[did];
    uint tile_decay = g_HashGridCache_DecayTileBuffer[tile_index];

    if (g_FrameIndex < tile_decay)   // account for integer wraparound case
    {
        tile_decay = ((0xFFFFFFFFu - tile_decay) + g_FrameIndex + 1);
    }
    else
    {
        tile_decay = (g_FrameIndex - tile_decay);
    }

    if (tile_decay >= kHashGridCache_TileDecay)
    {
        g_HashGridCache_HashBuffer[tile_index] = 0;

#   ifdef DEBUG_HASH_CELLS
        // Clear all mipmaps
        for (int cell_offset = 0; cell_offset < g_HashGridCacheConstants.num_cells_per_tile; ++cell_offset)
        {
            uint cell_index = HashGridCache_CellIndex(cell_offset, tile_index);
            g_HashGridCache_DebugDecayCellBuffer[cell_index] = 0xFFFFFFFFu;
        }
#   endif // DEBUG_HASH_CELLS

        return; // kill the tile
    }

    uint packed_tile_index;
    InterlockedAdd(g_HashGridCache_PackedTileCountBuffer[0], 1, packed_tile_index);
    g_HashGridCache_PackedTileIndexBuffer[packed_tile_index] = tile_index;
}

#ifdef USE_MULTI_BOUNCE
// Intentional correction to upstream conditional RR average: the denominator
// counts EVERY parent proposal, including RR kills, misses and invalid lobes.
// RGB still carries H/p. Both are delayed together until next UpdateTiles.
[numthreads(64,1,1)]
void CountMultibounceSamples(uint3 tid:SV_DispatchThreadID)
{
    uint did=tid.x+tid.y*4194240u;
    if(did>=g_HashGridCache_VisibilityCountBuffer0[0]) return;
    uint cell=g_HashGridCache_VisibilityCellBuffer[did];
    InterlockedAdd(g_HashGridCache_UpdateCellValueIndirectBuffer[4*cell+3],1u);
}
void UpdateMultibounceCells(uint did)
{
    if (did >= g_HashGridCache_VisibilityCountBuffer1[0])
    {
        return; // out of bounds
    }

    uint did2 = did + g_HashGridCache_VisibilityCountBuffer0[0];
    uint cell_index  = g_HashGridCache_VisibilityCellBuffer[did2];
    uint cell_index_base = g_HashGridCache_VisibilityCellBuffer[g_HashGridCache_VisibilityQueryBuffer[did2]];   // BE CAREFUL: also a cell
    float4 query_info = HashGridCache_UnpackBRDF(g_HashGridCache_MultibounceInfoBuffer[did]);
    float3 brdf = query_info.xyz;
    float pdf = query_info.w;
    float4 direct_radiance;
    HashGridCache_FilteredRadianceDirect(cell_index, false, direct_radiance);

    float3 radiance = (direct_radiance.rgb / max(direct_radiance.w, 1.0f));
    radiance.rgb = (radiance.rgb * brdf) / pdf;
    radiance.rgb /= 1.0 - g_HashGridCacheConstants.discard_multibounce_ray_probability;
    uint4 quantized_radiance = HashGridCache_QuantizeRadiance(radiance.rgb);

    if (dot(radiance, radiance) > 0.0f)
    {
        InterlockedAdd(g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index_base + 0], quantized_radiance.x);
        InterlockedAdd(g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index_base + 1], quantized_radiance.y);
        InterlockedAdd(g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index_base + 2], quantized_radiance.z);
    }
    // CountMultibounceSamples already counted this proposal, not only survivors.

    // RayBuffer is compacted, so did2 is NOT a valid ray-buffer index.
    // Light generation writes this visibility-indexed flag before RIS rejection.
    uint parent_visibility_index = g_HashGridCache_VisibilityQueryBuffer[did2];
    // Parent resolve decides whether its complete outgoing radiance bypasses
    // cache. Child short-segment classification must not double/miss this term.
    bool bypass_cache = (g_AmdGI12VisibilityFlags[parent_visibility_index] & 1u) != 0;
    if (bypass_cache)
    {
        uint query_index = g_HashGridCache_VisibilityQueryBuffer[parent_visibility_index];
        ScreenProbes_AccumulateRadiance(query_index, HashGridCache_RemoveNaNs(radiance.rgb));
    }
}

[numthreads(32, 1, 1)]
void UpdateMultibounceCellsMain(in uint3 tid : SV_DispatchThreadID)
{
    UpdateMultibounceCells(tid.x+tid.y*2097120u);
}
#endif

// BE CAREFUL: we assume
//             UPDATE_TILES_NOT_SLICED_GROUP_* >= g_HashGridCacheConstants.size_tile_mip0
//             UPDATE_TILES_NOT_SLICED_GROUP_*  % g_HashGridCacheConstants.size_tile_mip0 == 0
//
#define UPDATE_TILES_GROUP_X 8
#define UPDATE_TILES_GROUP_Y 8
#define UPDATE_TILES_GROUP_SIZE (UPDATE_TILES_GROUP_X * UPDATE_TILES_GROUP_Y)

groupshared uint2 lds_UpdateTiles_ValueBuffer[UPDATE_TILES_GROUP_X][UPDATE_TILES_GROUP_Y];
#ifdef USE_MULTI_BOUNCE
groupshared uint2 lds_UpdateTiles_ValueIndirectBuffer[UPDATE_TILES_GROUP_X][UPDATE_TILES_GROUP_Y];
#endif

[numthreads(1, 1, 1)]
void GenerateUpdateTilesDispatch()
{
    uint num_tiles_by_group = UPDATE_TILES_GROUP_SIZE / g_HashGridCacheConstants.num_cells_per_tile_mip0;

    DispatchCommand dispatch_command;
    uint num_groups = (g_HashGridCache_UpdateTileCountBuffer[0] + num_tiles_by_group - 1) / num_tiles_by_group;
    // D3D dispatch dimensions are limited to 65535 groups per axis.
    dispatch_command.num_groups_x = min(num_groups, 65535u);
    dispatch_command.num_groups_y = max(1u, (num_groups + 65534u) / 65535u);
    dispatch_command.num_groups_z = 1;
    dispatch_command.padding = 0;
    g_DispatchCommandBuffer[0] = dispatch_command;
}

[numthreads(UPDATE_TILES_GROUP_X, UPDATE_TILES_GROUP_Y, 1)]
void UpdateTiles(in uint3 dispatch_group_id : SV_GroupID, in uint2 group_thread_id : SV_GroupThreadID)
{
    uint group_id = dispatch_group_id.x + dispatch_group_id.y * 65535u;
    // A group cover from 1 tile/subgroup (8x8) to 64 tiles/subgroups (1x1)
    uint2 subgroup_id        = group_thread_id / g_HashGridCacheConstants.size_tile_mip0;
    uint2 subgroup_thread_id = group_thread_id % g_HashGridCacheConstants.size_tile_mip0;
    uint2 subgroup_size      = uint2(UPDATE_TILES_GROUP_X, UPDATE_TILES_GROUP_Y) / g_HashGridCacheConstants.size_tile_mip0;
    uint  update_tile_index  = group_id * subgroup_size.x * subgroup_size.y +
                               subgroup_id.y * subgroup_size.x +
                               subgroup_id.x;

    // Unlike the reference early return, inactive tail lanes still reach barriers.
    bool active_tile = update_tile_index < g_HashGridCache_UpdateTileCountBuffer[0];
    uint tile_index = active_tile ? g_HashGridCache_UpdateTileBuffer[update_tile_index] : 0;
    lds_UpdateTiles_ValueBuffer[group_thread_id.x][group_thread_id.y] = uint2(0, 0);
#ifdef USE_MULTI_BOUNCE
    lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x][group_thread_id.y] = uint2(0, 0);
#endif

    // MIP 0
    if (active_tile)
    {
        uint cell_index  = HashGridCache_CellIndex(subgroup_thread_id, tile_index, 0);

        // Temporal accumulation
        float4 direct_radiance     = HashGridCache_UnpackRadiance(g_HashGridCache_ValueBuffer[cell_index]);
        float4 new_direct_radiance = HashGridCache_RecoverRadiance(uint4(g_HashGridCache_UpdateCellValueBuffer[4 * cell_index + 0],
                                                                         g_HashGridCache_UpdateCellValueBuffer[4 * cell_index + 1],
                                                                         g_HashGridCache_UpdateCellValueBuffer[4 * cell_index + 2],
                                                                         g_HashGridCache_UpdateCellValueBuffer[4 * cell_index + 3]));
        float direct_sample_count = min(direct_radiance.w + new_direct_radiance.w, g_HashGridCacheConstants.max_sample_count);
        float direct_new_weight = new_direct_radiance.w / max(direct_radiance.w + new_direct_radiance.w, 1.f);
        direct_radiance /= max(direct_radiance.w, 1.0f);
        new_direct_radiance /= max(new_direct_radiance.w, 1.0f);
        if (direct_radiance.w <= 0.0f)
        {
            direct_radiance = new_direct_radiance;
        }
        else
        {
            // Empty updates must preserve history; batch means are weighted by
            // actual observations, not one conditional frame/sample.
            direct_radiance = lerp(direct_radiance, new_direct_radiance, direct_new_weight);
        }
        direct_radiance *= direct_sample_count; // sample count is used as a hint for picking prefiltering amount
#ifdef USE_MULTI_BOUNCE
        float4 indirect_radiance = HashGridCache_UnpackRadiance(g_HashGridCache_ValueIndirectBuffer[cell_index]);
        float4 new_indirect_radiance = HashGridCache_RecoverRadiance(uint4(g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index + 0],
                                                                           g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index + 1],
                                                                           g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index + 2],
                                                                           g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index + 3]));
        float indirect_sample_count = min(indirect_radiance.w + new_indirect_radiance.w, g_HashGridCacheConstants.max_multibounce_sample_count);
        float indirect_new_weight = new_indirect_radiance.w / max(indirect_radiance.w + new_indirect_radiance.w, 1.f);
        indirect_radiance /= max(indirect_radiance.w, 1.0f);
        new_indirect_radiance /= max(new_indirect_radiance.w, 1.0f);
        if (indirect_radiance.w <= 0.0f)
        {
            indirect_radiance = new_indirect_radiance;
        }
        else
        {
            indirect_radiance = lerp(indirect_radiance, new_indirect_radiance, indirect_new_weight);
        }
        indirect_radiance *= indirect_sample_count;
#endif // USE_MULTI_BOUNCE

        // Pack
        uint2 packed_direct_radiance = HashGridCache_PackRadiance(direct_radiance);
        lds_UpdateTiles_ValueBuffer[group_thread_id.x][group_thread_id.y] = packed_direct_radiance;
        g_HashGridCache_ValueBuffer[cell_index] = packed_direct_radiance;

#ifdef USE_MULTI_BOUNCE
        uint2 packed_indirect_radiance = HashGridCache_PackRadiance(indirect_radiance);
        lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x][group_thread_id.y] = packed_indirect_radiance;
        g_HashGridCache_ValueIndirectBuffer[cell_index] = packed_indirect_radiance;
#endif // USE_MULTI_BOUNCE

        // Clear scratch
        g_HashGridCache_UpdateCellValueBuffer[4 * cell_index + 0] = 0;
        g_HashGridCache_UpdateCellValueBuffer[4 * cell_index + 1] = 0;
        g_HashGridCache_UpdateCellValueBuffer[4 * cell_index + 2] = 0;
        g_HashGridCache_UpdateCellValueBuffer[4 * cell_index + 3] = 0;

#ifdef USE_MULTI_BOUNCE
        g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index + 0] = 0;
        g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index + 1] = 0;
        g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index + 2] = 0;
        g_HashGridCache_UpdateCellValueIndirectBuffer[4 * cell_index + 3] = 0;
#endif // USE_MULTI_BOUNCE
    }

    // MIP 1
    GroupMemoryBarrierWithGroupSync();
    [branch]
    if(active_tile && g_HashGridCacheConstants.size_tile_mip1 > 0 && all((group_thread_id % 2) == 0))
    {
        uint cell_index = HashGridCache_CellIndex(subgroup_thread_id, tile_index, 1);

        // Box filter
        uint2 packed_radiance00 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 0][group_thread_id.y + 0];
        uint2 packed_radiance10 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 1][group_thread_id.y + 0];
        uint2 packed_radiance01 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 0][group_thread_id.y + 1];
        uint2 packed_radiance11 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 1][group_thread_id.y + 1];

        float4 radiance = float4(0.f, 0.f, 0.f, 0.f);
        radiance += HashGridCache_UnpackRadiance(packed_radiance00);
        radiance += HashGridCache_UnpackRadiance(packed_radiance10);
        radiance += HashGridCache_UnpackRadiance(packed_radiance01);
        radiance += HashGridCache_UnpackRadiance(packed_radiance11);

        // Pack
        uint2 packed_radiance = HashGridCache_PackRadiance(radiance);
        lds_UpdateTiles_ValueBuffer[group_thread_id.x][group_thread_id.y] = packed_radiance;
        g_HashGridCache_ValueBuffer[cell_index] = packed_radiance;

#ifdef USE_MULTI_BOUNCE
        uint2 packed_radiance_indirect00 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 0][group_thread_id.y + 0];
        uint2 packed_radiance_indirect10 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 1][group_thread_id.y + 0];
        uint2 packed_radiance_indirect01 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 0][group_thread_id.y + 1];
        uint2 packed_radiance_indirect11 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 1][group_thread_id.y + 1];

        float4 indirect_radiance = float4(0.f, 0.f, 0.f, 0.f);
        indirect_radiance += HashGridCache_UnpackRadiance(packed_radiance_indirect00);
        indirect_radiance += HashGridCache_UnpackRadiance(packed_radiance_indirect10);
        indirect_radiance += HashGridCache_UnpackRadiance(packed_radiance_indirect01);
        indirect_radiance += HashGridCache_UnpackRadiance(packed_radiance_indirect11);

        uint2 packed_radiance_indirect = HashGridCache_PackRadiance(indirect_radiance);
        lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x][group_thread_id.y] = packed_radiance_indirect;
        g_HashGridCache_ValueIndirectBuffer[cell_index] = packed_radiance_indirect;
#endif // USE_MULTI_BOUNCE
    }

    // MIP 2
    GroupMemoryBarrierWithGroupSync();
    [branch]
    if(active_tile && g_HashGridCacheConstants.size_tile_mip2 > 0 && all((group_thread_id % 4) == 0))
    {
        uint cell_index = HashGridCache_CellIndex(subgroup_thread_id, tile_index, 2);

        // Box filter
        uint2 packed_radiance00 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 0][group_thread_id.y + 0];
        uint2 packed_radiance20 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 2][group_thread_id.y + 0];
        uint2 packed_radiance02 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 0][group_thread_id.y + 2];
        uint2 packed_radiance22 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 2][group_thread_id.y + 2];

        float4 radiance = float4(0.f, 0.f, 0.f, 0.f);
        radiance += HashGridCache_UnpackRadiance(packed_radiance00);
        radiance += HashGridCache_UnpackRadiance(packed_radiance20);
        radiance += HashGridCache_UnpackRadiance(packed_radiance02);
        radiance += HashGridCache_UnpackRadiance(packed_radiance22);

        // Pack
        uint2 packed_radiance = HashGridCache_PackRadiance(radiance);
        lds_UpdateTiles_ValueBuffer[group_thread_id.x][group_thread_id.y] = packed_radiance;
        g_HashGridCache_ValueBuffer[cell_index] = packed_radiance;

#ifdef USE_MULTI_BOUNCE
        uint2 packed_radiance_indirect00 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 0][group_thread_id.y + 0];
        uint2 packed_radiance_indirect20 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 2][group_thread_id.y + 0];
        uint2 packed_radiance_indirect02 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 0][group_thread_id.y + 2];
        uint2 packed_radiance_indirect22 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 2][group_thread_id.y + 2];

        float4 radiance_indirect = float4(0.f, 0.f, 0.f, 0.f);
        radiance_indirect += HashGridCache_UnpackRadiance(packed_radiance_indirect00);
        radiance_indirect += HashGridCache_UnpackRadiance(packed_radiance_indirect20);
        radiance_indirect += HashGridCache_UnpackRadiance(packed_radiance_indirect02);
        radiance_indirect += HashGridCache_UnpackRadiance(packed_radiance_indirect22);

        uint2 packed_radiance_indirect = HashGridCache_PackRadiance(radiance_indirect);
        lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x][group_thread_id.y] = packed_radiance_indirect;
        g_HashGridCache_ValueIndirectBuffer[cell_index] = packed_radiance_indirect;
#endif // USE_MULTI_BOUNCE
    }

    // MIP 3
    GroupMemoryBarrierWithGroupSync();
    [branch]
    if(active_tile && g_HashGridCacheConstants.size_tile_mip3 > 0 && all((group_thread_id % 8) == 0))
    {
        uint cell_index = HashGridCache_CellIndex(subgroup_thread_id, tile_index, 3);

        // Box filter
        uint2 packed_radiance00 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 0][group_thread_id.y + 0];
        uint2 packed_radiance40 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 4][group_thread_id.y + 0];
        uint2 packed_radiance04 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 0][group_thread_id.y + 4];
        uint2 packed_radiance44 = lds_UpdateTiles_ValueBuffer[group_thread_id.x + 4][group_thread_id.y + 4];

        float4 radiance = float4(0.f, 0.f, 0.f, 0.f);
        radiance += HashGridCache_UnpackRadiance(packed_radiance00);
        radiance += HashGridCache_UnpackRadiance(packed_radiance40);
        radiance += HashGridCache_UnpackRadiance(packed_radiance04);
        radiance += HashGridCache_UnpackRadiance(packed_radiance44);

        // Pack
        g_HashGridCache_ValueBuffer[cell_index] = HashGridCache_PackRadiance(radiance);

#ifdef USE_MULTI_BOUNCE
        uint2 packed_radiance_indirect00 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 0][group_thread_id.y + 0];
        uint2 packed_radiance_indirect40 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 4][group_thread_id.y + 0];
        uint2 packed_radiance_indirect04 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 0][group_thread_id.y + 4];
        uint2 packed_radiance_indirect44 = lds_UpdateTiles_ValueIndirectBuffer[group_thread_id.x + 4][group_thread_id.y + 4];

        float4 radiance_indirect = float4(0.f, 0.f, 0.f, 0.f);
        radiance_indirect += HashGridCache_UnpackRadiance(packed_radiance_indirect00);
        radiance_indirect += HashGridCache_UnpackRadiance(packed_radiance_indirect40);
        radiance_indirect += HashGridCache_UnpackRadiance(packed_radiance_indirect04);
        radiance_indirect += HashGridCache_UnpackRadiance(packed_radiance_indirect44);

        g_HashGridCache_ValueIndirectBuffer[cell_index] = HashGridCache_PackRadiance(radiance_indirect);
#endif // USE_MULTI_BOUNCE
    }
}

[numthreads(64, 1, 1)]
void ResolveCells(in uint3 tid : SV_DispatchThreadID)
{
    uint did=tid.x+tid.y*4194240u;
#ifdef USE_MULTI_BOUNCE
    if (did >= g_HashGridCache_ResolveCountBuffer[0])
#else
    if (did >= g_HashGridCache_VisibilityRayCountBuffer[0])
#endif
    {
        return; // out of bounds
    }

#ifdef USE_MULTI_BOUNCE
    uint visibility_index = g_HashGridCache_ResolveBuffer[did];
#else
    uint visibility_index = g_HashGridCache_VisibilityRayBuffer[did];
#endif

    if ((visibility_index >> 31) != 0)
    {
        return; // do not use filtered radiance
    }

    uint cell_index  = g_HashGridCache_VisibilityCellBuffer[visibility_index];
    uint query_index = g_HashGridCache_VisibilityQueryBuffer[visibility_index];

    float4 direct_radiance;
    HashGridCache_FilteredRadianceDirect(cell_index, false, direct_radiance);
    float3 radiance = (direct_radiance.rgb / max(direct_radiance.w, 1.0f));
#ifdef USE_MULTI_BOUNCE
    float4 indirect_radiance;
    HashGridCache_FilteredRadianceIndirect(cell_index, false, indirect_radiance);
    radiance += (indirect_radiance.rgb / max(indirect_radiance.w, 1.0f));
#endif // USE_MULTI_BOUNCE
    ScreenProbes_AccumulateRadiance(query_index, radiance);
}
