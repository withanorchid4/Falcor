# AMD GI-1.2 native screen-probe updater

## Provenance and implemented scope

Adapted from Capsaicin v1.3 commit `914b91596cd119eda85fbc1d3c7ee6ac391b1452`, `screen_probes.hlsl` and `gi1.comp` lines 243–984 and 1166–1512. AMD MIT notice remains in both shaders. The reference checkout is source input only; its scripts/build were not executed.

`Source/RenderPasses/RTXGIDDGI/AmdGI12ScreenProbes.slang` owns the native probe resources, packing, hemisphere equal-area mapping, SH basis/evaluation, native PCG seed-buffer RNG, segmented CDF scan and feedback accumulation. `AmdGI12Probe.cs.slang` implements native history reprojection, cache count/scatter, Halton seed spawning, compaction, adaptive disocclusion patching, neighbor/LRU importance reuse, radiance-guided hemisphere sampling, blend, LRU reorder, mask hierarchy, directional filtering and SH projection. It is not a fixed-camera ray generator. AmdGI12Gather.cs.slang now implements official diffuse full-resolution InterpolateScreenProbes, using the existing projected SH and mask hierarchy. It follows the HAS_OCCLUSION-disabled path (AO=1), since SSGI/bent-normal producers are not ported. Reflection tracing and native GI denoiser remain omitted. Jitter uses native PCG instead of the reference blue-noise texture; invalid zero-weight probes skip SH loads to prevent out-of-bounds access.

Specialization is the reference's actual `probe_size = 8` and native `DISABLE_SPECULAR_MATERIALS` Lambert branch. Sample directions still follow the native history-radiance CDF with per-cell fallback and random subcell jitter; no material/scene stub supplies fabricated shading. Non-Lambert GGX mixture is deliberately outside this specialization.

## Binding contract

Native names retain their `g_ScreenProbes_` prefix. Types below are shader element types; allocate using Falcor reflection.

Let `P = ceil(screenDimensions / 8)`, `T = probe_spawn_tile_size` (8, 16 or 32), `S = product(ceil(screenDimensions / T))`, `Q = 64*S`, cache index texture dimensions `C`, and `N = product(C)`. Screen dimensions must be positive and each <=65535 (seed packs x/y into 16 bits). Cache count is positive and less than 2^31 (high bit is an allocation flag). Radiance tiles use padded dimensions `8*P`; do not allocate unpadded screen extents. Native probe constants and camera inputs are owned by `AmdGI12Shared.slangh`, not redeclared here.

| Suffix after g_ScreenProbes_ | Resource | Minimum extent |
| --- | --- | --- |
| ProbeMask | Texture2D<uint>, complete mip chain SRV | P, probe_mask_mip_count mips |
| ProbeMaskBuffer, PreviousProbeMaskBuffer | RWTexture2D<uint> | P |
| InProbeMaskBuffer, OutProbeMaskBuffer | RWTexture2D<uint> mip UAVs | adjacent hierarchy levels |
| ProbeBuffer, PreviousProbeBuffer | RWTexture2D<float4> | 8*P |
| ProbeSHBuffer, PreviousProbeSHBuffer | RWStructuredBuffer<uint2> | 9*product(P) |
| ProbeSpawnBuffer, PreviousProbeSpawnBuffer | RWStructuredBuffer<uint> | S |
| ProbeSpawnScanBuffer, ProbeSpawnIndexBuffer | RWStructuredBuffer<uint> | S (index can have extra scan sentinel) |
| ProbeSpawnProbeBuffer | RWStructuredBuffer<uint2> | S |
| ProbeSpawnSampleBuffer, ProbeSpawnRadianceBuffer | RWStructuredBuffer<uint2> | Q |
| EmptyTileBuffer | RWStructuredBuffer<uint> | product(P) |
| OverrideTileBuffer | RWStructuredBuffer<uint> | S |
| EmptyTileCountBuffer, OverrideTileCountBuffer | RWStructuredBuffer<uint> | 1 |
| ProbeCachedTileBuffer | RWTexture2D<float4> | 8*C |
| ProbeCachedTileIndexBuffer | RWTexture2D<float4> | C; xyz world, w packed normal bits |
| ProbeCachedTileLRUBuffer, PreviousProbeCachedTileLRUBuffer | RWStructuredBuffer<uint> | N |
| ProbeCachedTileLRUFlagBuffer, ProbeCachedTileMRUBuffer | RWStructuredBuffer<uint> | N |
| ProbeCachedTileLRUIndexBuffer | RWStructuredBuffer<uint> | N+1, including exclusive-scan total sentinel |
| ProbeCachedTileLRUCountBuffer, ProbeCachedTileMRUCountBuffer | RWStructuredBuffer<uint> | 1 |
| ProbeCachedTileListBuffer | RWStructuredBuffer<uint> | N |
| ProbeCachedTileListCountBuffer, ProbeCachedTileListIndexBuffer | RWStructuredBuffer<uint> | product(P) |
| ProbeCachedTileListElementBuffer | RWStructuredBuffer<uint4> | N |
| ProbeCachedTileListElementCountBuffer | RWStructuredBuffer<uint> | 1 |

Additional native inputs: `StructuredBuffer<uint> g_RandomSeedBuffer` and positive `uint g_RandomSeedBufferSize`. Seed buffer contents must be initialized by host. Zero-length RNG buffer is invalid. Current/previous geometry normals are encoded `[0,1]` world normals with **all-zero sky sentinel**, not signed normals. Velocity is normalized UV displacement `currentUV - previousUV`. Depth uses the Falcor Scene bridge's forward D3D clip z/w (near=0, far=1). The linear-depth helper is adapted from the reference reverse-Z convention to `n*f/(f-z*(f-n))`; all matrices must match the supplied depth. World reconstruction already consumes the actual z/w and requires no reversal. Sky is identified from the all-zero normal, not a depth endpoint. `g_BlurDirection` is `(1,0)` or `(0,1)`.

`ScreenProbes_AccumulateRadiance(uint query_index, float3 radiance)` is the hash/light resolve hook: adds RGB to the packed primary query and preserves distance. Resolve dispatches must ensure at most one writing invocation per query in each dispatch; this helper is deliberately native non-atomic half-packed read/modify/write. Hash-grid resolve calls this hook only after populating primary query records.

## Stages and synchronization

All native 1D entry arguments are `uint did : SV_DispatchThreadID`; Sample/Blend/Project additionally take `uint local_id : SV_GroupThreadID`. Reproject takes `uint2 did`, `uint2 group_id : SV_GroupID`, `uint2 local_id : SV_GroupThreadID`, `uint local_index : SV_GroupIndex`. Mask stages take `uint2 did`. Dispatch counts below are element counts, rounded up by the entry's thread dimensions. UAV barriers/transition visibility are required between dependent dispatches, scans and resource copies. Never alias previous/current inputs across a dependent stage.

1. On reset/resize, clear **both** probe mask histories to invalid with `ClearProbeMask` [8,8,1], initialize `InitCachedTileLRU` [64,1,1] over N. Other history resources must be initialized; no history is valid until masks say so. `ClearProbeMask` and InitLRU guard rounded-up dispatches.
2. Each frame `ClearScreenProbeLists` [64,1,1] over product(P): zeros list counts and five counters (Empty, Override, LRU, MRU, ListElement). Does not clear persistent cache content.
3. `ReprojectScreenProbes` [8,8,1], exactly P groups. Invalid/padded pixels still participate in barriers. Chooses best plane/normal-compatible previous seed, reprojects hit directions, scatters RGB/distance in shared memory, fills unvisited cells and copies nine SH values. Populates disocclusion empty tiles.
4. `CountScreenProbes` [64,1,1] over N. Projects cached positions into screen probe buckets, emits `(LRU slot, screen bucket, bucket offset,0)` and sets all LRU flags to one. Exclusive scan ListCount -> ListIndex over product(P), then `ScatterScreenProbes` [64,1,1] over ListElementCount (upper bound N safe).
5. `SpawnScreenProbes` [64,1,1] over S writes validity flags and previous spawn seeds. Exclusive scan SpawnScan -> SpawnIndex over S. `CompactScreenProbes` [64,1,1] over S builds spawn and overridable lists. `PatchScreenProbes` [64,1,1] over EmptyTileCount (upper bound product(P) safe) randomly replaces overridable spawned probes with disocclusion seeds.
6. `SampleScreenProbes` [64,1,1] over `64*activeSpawnCount` (Q upper bound safe). One group is exactly one probe. Spatial and temporal reuse include persistent cache cells. Claims existing LRU entries, reserves evictions, stores previous radiance and importance-sampled directions. New cache reservations beyond N are discarded safely.
7. External `PopulateScreenProbesMain` [32,1,1] in `AmdGI12Trace.slang` consumes those exact spawned seeds/directions, traces real scene intersections, stores sky/distance and emits native hash-grid visibility/update work. External hash/light update/resolve stages subsequently accumulate actual radiance using the above feedback hook. Do **not** substitute independently generated rays.
8. `BlendScreenProbes` [64,1,1] over primary query count: remaps traced directions, computes cell averages/fallback, native shadow-preserving temporal hysteresis, cache evict/update and current mask/radiance. All previous reuse is read before writing current outputs.
9. Exclusive scan LRUFlag -> LRUIndex over N, **write LRUIndex[N]=sum(flags)**; `ReorderScreenProbes` [64,1,1] over N writes PreviousLRU. Swap the two LRU buffers only after this dispatch completes.
10. Build mask hierarchy: current ProbeMaskBuffer mip0 is already written. Bind its SRV as ProbeMask, then run `FilterProbeMask` [8,8,1] per lower mip with disjoint input/output mip UAVs; output dimensions follow actual texture mips (floor-half, min1), not arbitrary ceil-halving.
11. `FilterScreenProbes` [64,1,1] over primary query count, horizontal then vertical. Each pass reads PreviousProbeBuffer and writes ProbeBuffer. Copy/ping-pong **radiance** between passes. Do not leave it reading stale importance-reuse data written during Sample.
12. `ProjectScreenProbes` [64,1,1] over primary query count produces all nine half-packed SH values for updated probes. Persist current radiance/mask/SH plus matching current depth/normal as previous for next frame. Never copy the scratch PreviousProbeBuffer from Sample as the final temporal history.

Native query count is `SpawnScan[S-1]+SpawnIndex[S-1]`; no CPU readback is required if dispatching the bounded Q domain. All barrier kernels accept inactive groups; no divergent return was introduced before a group barrier. `probe_size != 8` returns uniformly from barrier kernels; host must validate the specialization for every entry.

## Numerical adaptation (not bit-identical native distance arithmetic)

Reference `MAX_HIT_DISTANCE` is 1e9 and misses use FLT_MAX. Reference quantizes **all four** radiance/distance channels by 1e4 into uint and sums with atomic uint addition; a single distance above `429496.7295` is not representable. Sixty-four colliding rays exceed uint sum capacity above `6710.8863984375` distance per ray. The reference half pack also turns distances above65504 into infinity.

This port preserves native RGB uint 1e4 quantization, the native sample-count denominator and all radiance weights. It stores distance as float bits in the fourth shared uint slot, atomically sums via a compare-exchange loop, and decodes with asfloat. The zero uint initialization is exactly asuint(0.f). No 1/16-distance quantization or RGB clamp is applied. RGB still has the native overflow limitation: total positive contribution per cell must stay below `429496.7295` before quantization (including spatial/cache reuse), and all RGB inputs must be finite and nonnegative. This precondition is not silently repaired.

Only distance serialization in PackRadiance saturates to half max65504, including the miss sentinel; RGB remains native half conversion. On reading that far marker for reprojection/guiding/blend/filter it expands to1e9, not a real occluder65504 units away. Finite hits >=65504 therefore also become far and lose distance precision. This deliberately preserves the reference's effectively infinite far behavior rather than treating a half saturation as nearby geometry. Scene integration should not use this value for true geometric visibility; exact hits stay in scene/hash queues. Existing native undercoverage fallback uses1e9 and is unaffected by the half cap until serialization.

## Validation and integration gaps

No GPU execution, native reference build, renderer build, commit or delegation was performed by this module owner. A follow-up offline Slang/DXC compile of FilterScreenProbes (DXIL cs_6_6) passed after the forward-Z correction, with only three pre-existing implicit float2-to-uint2 Halton-jitter conversion warnings. `test_amd_gi12_depth.py` passes three CPU unittest cases: shader formula contract, D3D forward-Z projection/linearization roundtrip (near0.1/far1000), and native filter weights at depths10 and20 (1 for equal depth, 0 for center10/tap20, 1/256 for center20/tap10). The former reverse-Z formula incorrectly produces weight>0.95 across the10-to20 edge. Other probe depth usages reconstruct world position from matching inverse matrices or test sky via encoded normals; no other reverse-Z comparison was found. Existing GPU DDGI/NRD/PT tests exercise different updater paths and do not establish this module's correctness. CPU checks executed during implementation cover seed roundtrip extrema, exclusive-scan/compaction arithmetic, all 64 SH lane addresses, distance overflow thresholds and far-marker arithmetic; static checks cover native entry presence, absence of final interpolation, balanced braces, and all four distance atomics routed through CAS.

Required downstream validation: compile every entry with Falcor Slang reflection; bind full native resources and scene/hash/light modules; verify reset/no-history, sky-only, odd screen sizes and padded tiles, empty spawn count, cache saturation, camera cuts/disocclusion, LRU permutation, scene-light changes, both filter directions, and packed SH feedback on GPU. No claim of visual parity or executable host integration is made here. Full-resolution interpolation is integrated; reflection/denoising remain intentional omissions. Release host build and 11 AMD CPU tests pass; newly added gather runtime shader/GPU validation is pending. Prefix sums remain host-scheduled Falcor PrefixSum operations, not shader-library dependencies.
