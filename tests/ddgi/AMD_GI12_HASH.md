# AMD GI-1.2 native hash-grid module

## Source and ownership

Ported from `build/capsaicin-gi12-reference-v1.3`, Capsaicin v1.3 commit `914b91596cd119eda85fbc1d3c7ee6ac391b1452`:

- `hash_grid_cache.hlsl`: all helper functions, visibility layout, resource arrays and macros, including optional debug cells/stats bindings.
- `math/hash.hlsl`: scalar PCG and xxHash, copied with private `HashGridCache_` dependency names.
- `math/pack.hlsl`: half4, signed 10-bit normal, and native color codecs, copied with private dependency names.
- `gi1.comp`: PurgeTiles (1715–1757), UpdateMultibounceCells/Main (1948–1989), GenerateUpdateTilesDispatch, UpdateTiles and ResolveCells (2116–2385).
- `gi_denoiser.hlsl`: exact RGB RemoveNaNs transform, private `HashGridCache_RemoveNaNs` name.

`AmdGI12HashGrid.slang` includes `AmdGI12Shared.slangh`. `AmdGI12Hash.cs.slang` includes HashGrid then `AmdGI12ScreenProbes.slang`. No scene/material substitute or simplified hash bank is implemented here. Primary/secondary hit population, diffuse sampling, reservoir selection, shadow testing, light-sample bounds requests and bypass queue construction belong to the light/trace module. ScreenProbes owns `ScreenProbes_AccumulateRadiance(uint,float3)`. Shared owns the exact `HashGridCacheConstants`, HASHGRID enums, camera globals, `DispatchCommand` and `g_DispatchCommandBuffer`.

## Representation and algorithms

The key includes eye-dependent logarithmic cell-size level, signed world tile coordinates, quantized *ray direction* (not surface normal), and `hit_distance < hit_tile_size` near/far bit. PCG selects a fixed bucket and xxHash supplies the nonzero tile fingerprint; insertion uses compare-exchange over that bucket's fixed slots. Intentional correctness difference: lookup scans past empty slots because arbitrary PurgeTiles deletions create holes; it still scans only the native fixed bucket.

Tiles contain a projected 2D cell grid and up to four contiguous mip levels. RGB radiance sums and sample count are `float4` packed as four IEEE half values in `uint2`, separately for direct and indirect. Scratch is four `uint` words per cell, with RGB rounded at 1000 units/radiance and count incremented by one. Intentional estimator correction: temporal means use new_count/(old_count+new_count), with capped stored confidence. Empty batches preserve history. Indirect denominator counts every primary proposal via CountMultibounceSamples after UpdateTiles, including RR kills, misses and hemisphere rejection; surviving RGB retains H/p. Both carry into the next parent tile update. Reused tiles clear delayed scratch. This is not upstream's survivor-conditioned H/p mean. Each higher mip sums four packed/unpacked children including counts, not averages. Filtering climbs mips while the selected count is below the direct or multibounce threshold.

Decay stores last touched frame; PurgeTiles computes wraparound-safe elapsed frames and expires at 50 frames. Surviving tiles append to this frame's packed queue. Population owns clearing newly allocated mip0 values and marking touched update tiles. UpdateTiles clears scratch only when resolving that tile. New allocation/reallocation must initially clear scratch, hashes and both packed count buffers. Do not clear indirect scratch each frame: UpdateMultibounceCells writes it *after* UpdateTiles, intentionally carrying delayed multibounce updates into the next update of the parent tile.

One safety adaptation: the reference UpdateTiles returns inactive tail subgroups before group barriers. This port instead initializes their LDS slots to zero, predicates all tile-buffer reads and writes (including mip0), and lets every lane reach all three barriers. Work for active tiles and summation order are unchanged. The mip0 side length must be 1, 2, 4 or 8, dividing the 8x8 group; enabled mip sides must be `mip0 >> level`. Parent reads stay inside the same tile subgroup. No invalid queue index is loaded for inactive tail tiles.

## Host bind mapping

Native descriptor array names and enum slots are retained. Native spaces 93/96/97/98 in the table are reference provenance only: invalid standalone `register(spaceN)` annotations are removed for Slang, and Falcor assigns actual registers via reflection. All hash enum references are explicitly qualified and cast to uint because Slang enum members are scoped. The arrays are explicitly bounded by the Shared HASHGRID buffer-count enums (1/24/3/2), because Falcor does not support unbounded resource arrays. This binding-only adaptation does not change the cache algorithms. Bind by reflection names and enum slots, not a replacement flat cache structure. Every buffer below is an RW structured UAV. `N = num_tiles`, `C = num_cells`, `V = maximum total primary + secondary visibility records`, and `R = maximum selected shadow rays`.

| Reflection array | Space | Element stride | Native slots |
|---|---:|---:|---|
| `g_HashGridCache_BuffersFloat` | 93 | 4 | 0 debug statistics |
| `g_HashGridCache_BuffersUint` | 96 | 4 | See table below |
| `g_HashGridCache_BuffersUint2` | 97 | 8 | 0 direct values (`C`), 1 indirect values (`C`), 2 secondary BRDF/pdf (`V` upper bound) |
| `g_HashGridCache_BuffersFloat4` | 98 | 16 | 0 packed visibility (`V`), 1 optional debug cell (`C`) |

Uint slots (exact Shared `HashGridBufferNamesUint` order):

| Slot | Macro suffix after `g_HashGridCache_` | Minimum element count |
|---:|---|---:|
| 0 | HashBuffer | N |
| 1 | DebugDecayCellBuffer | C (debug) |
| 2 | DecayTileBuffer | N |
| 3 | UpdateTileBuffer | N, with population's unique-touch queue invariant |
| 4 | UpdateTileCountBuffer | 1 |
| 5 | UpdateCellValueBuffer | 4C |
| 6 | UpdateCellValueIndirectBuffer | 4C |
| 7 | VisibilityCountBuffer0 | 1 |
| 8 | VisibilityCountBuffer1 | 1 |
| 9 | VisibilityCellBuffer | V |
| 10 | VisibilityQueryBuffer | V |
| 11 | VisibilityRayBuffer | max(R,V) for native secondary-index bypass reads |
| 12 | VisibilityRayCountBuffer | 1 |
| 13 | ResolveCountBuffer | 1 |
| 14 | ResolveBuffer | V |
| 15,16 | PackedTileCountBuffer0/1 | 1 each |
| 17,18 | PackedTileIndexBuffer0/1 | N each |
| 19 | DebugStatsBucketOccupancyBuffer | debug occupancy histogram capacity |
| 20 | DebugStatsBucketOverflowCountBuffer | num_buckets |
| 21 | DebugStatsBucketOverflowBuffer | debug overflow histogram capacity |
| 22,23 | DebugStatsFreeBucketCountBuffer/UsedBucketCountBuffer | 1 each |

The macros select current packed count/index at `base0 + buffer_ping_pong` and previous at `base1 - buffer_ping_pong`; toggle exactly once per frame. `g_HashGridCacheConstants` is Shared's native constant buffer. `g_Eye` and `g_FrameIndex` also come from Shared. Host constants must keep tile_cell_ratio equal to mip0 side, `num_cells_per_tile` equal to the sum of enabled mip cell counts, offsets as cumulative mip counts, and bucket/tile counts consistent. `g_NearFar` is not an extra hash key input: native near/far discrimination is the ray hit-distance/tile-size comparison.

Visibility is exactly float4 bit-storage: x = instance index with backface in bit31, y = geometry index, z = primitive index, w = half barycentric x in high16/y in low16. Preserve `asfloat`/`asuint`, do not numerically convert indices. Native query semantics differ for secondary records: query points to the parent visibility, which then supplies the parent cell. Falcor triangle mapping is defined by Scene: native instance index is GeometryInstanceID.index and geometry_index is zero after Falcor's instance/geometry mapping.

## Stage ordering and synchronization

1. Reset this-frame packed tile count, update count, primary/secondary visibility counts, shadow-ray count and resolve count. Retain previous packed queue and indirect scratch.
2. `PurgeTiles`: 64x1x1, dispatch over previous packed count.
3. Primary and optional secondary population append/touch tiles, visibility and update queues; light/trace module constructs selected shadow rays and optional resolve queue.
4. `PopulateCellsMain` (light/trace module) atomically accumulates direct scratch.
5. `GenerateUpdateTilesDispatch`: 1x1x1, exactly one group, writes 16-byte DispatchCommand. Let G = ceil(update tile count / (64 / mip0 cell count)). To obey D3D's 65535-groups-per-axis limit, X=min(G,65535), Y=max(1,ceil(G/65535)), Z=1. UpdateTiles receives uint3 SV_GroupID and flattens x+y*65535; final row padding is covered by the existing active-tile predicate. Zero work emits X=0,Y=1. This dispatch-only adaptation preserves tile ordering and algorithms; host executes the generated indirect record.
6. `UpdateTiles`: 8x8x1, indirect dispatch from that command. Resolves direct plus prior delayed indirect scratch, clears scratch and builds mips.
7. With `USE_MULTI_BOUNCE`, `UpdateMultibounceCellsMain`: 32x1x1, ceil(secondary visibility count/32); reads freshly resolved secondary direct cache and writes **next update's** parent indirect scratch. Native BRDF/pdf and `1/(1-discard_probability)` weighting preserved.
8. `ResolveCells`: 64x1x1; multibounce dispatch uses resolve count/queue, otherwise visibility-ray count/queue. High-bit bypass records skip cache resolve. Adds direct plus previously resolved indirect cache to screen probes.

Host must insert UAV/indirect argument visibility barriers between these stages and enforce population/update phase separation. `USE_MULTI_BOUNCE` is a presence macro (`#ifdef`), not a numeric zero-disable switch. Debug features likewise use presence macros. Avoid invalid pdf or discard probability=1 in upstream sampling; native weighting does not add an epsilon. A proven upstream indexing defect is corrected in `UpdateMultibounceCells`: VisibilityRayBuffer is compacted and cannot be indexed by secondary visibility index (`did2`). An explicit visibility-indexed `RWStructuredBuffer<uint> g_AmdGI12VisibilityFlags` stores bit0 from the producer's exact `distance(parent,secondary) < HashGridCache_GetCellSize(secondary)` test. Host binds `V` uints (2*maxRays in current allocation) and clears each frame. Light generation writes this flag before invalid-reservoir rejection, so even secondary hits without a selected shadow ray have a defined bypass decision. Hash reads flags[did2], never a guessed compact-ray slot. Secondary query points to parent visibility; bypass accumulation therefore follows a second VisibilityQueryBuffer indirection to obtain the screen query. This adaptation uses no additional Scene dependency or fake material bridge. The delayed cache estimator, BRDF/pdf/discard weighting and scratch write remain unchanged.

## Validation and remaining gaps

Performed CPU-only isolated Python checks against the actual reference text: all 28 original HashGridCache helper signatures/bodies match modulo dependency prefixing; checked subgroup lane multiplicity for sides 1/2/4/8 and counts 0,1,one full group,partial groups,127; checked mip LDS neighbors stay within tile subgroups; verified three unconditional group barriers and active-tile mip predicates. Before the documented bypass-index fix, five lifecycle/resolve/dispatch function bodies matched the reference exactly modulo the private sanitizer name; UpdateMultibounceCells now intentionally differs only in bypass flag lookup and screen-query indirection. A sparse compact-ray CPU contract check confirms visibility-indexed flags and two-level parent-to-screen mapping, and source checks confirm producer writes both true/false flags before RIS rejection. These are source/geometry checks, not GPU or numerical rendering results.

No reference code, source scripts, GPU or renderer was run. No slangc executable exists in the repository or PATH; standalone shader compilation was not performed. A final Falcor compiler integration check must cover descriptor arrays/register-space syntax, all enabled entry points and Shared/ScreenProbes include composition. No host, C++, CMake or other module changes are made by this module's owner. Allocation/reset, queue bounds, resource binding, descriptor-array support, barriers and final runtime scheduling remain host integration work; scene/material/light bridge and screen probe accumulation require their actual modules, not placeholder implementations.
