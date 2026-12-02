# Native GI1.2 light and trace contract

Source baseline: official Capsaicin v1.3, commit `914b91596cd119eda85fbc1d3c7ee6ac391b1452`, under `build/capsaicin-gi12-reference-v1.3/src/core/src`. This module is an adaptation, not a claim of pixel-identical Capsaicin output. No reference scripts are executed.

## Entry points and dependencies

All files live in `Source/RenderPasses/RTXGIDDGI`. Compile compute entry points from `AmdGI12Light.cs.slang`, which includes `AmdGI12Trace.slang`, `AmdGI12LightSampler.slang`, shared/scene, hash helper and screen-probe helper. Requires Falcor Scene, material system, SampleGenerator and inline ray tracing. Only triangle meshes are accepted; procedural geometry is a compile error rather than a fabricated hit/miss.

| Entry | Threads | Dispatch bound / input |
|---|---:|---|
| PopulateScreenProbesMain(uint did : SV_DispatchThreadID) | 32 | max probe spawn count times probe_size squared; native active probe count guard |
| PopulateMultibounceCellsMain(uint did : SV_DispatchThreadID) | 32 | max primary visibility count; count0 guard |
| ReduceBounds(uint did,uint lane,uint group) | 256 | ceil(boundsCapacity/256) groups, partial output |
| FinalizeBounds(uint lane) | 256 | exactly one group, consumes partial output |
| CalculateBounds() | 1 | exactly one invocation |
| Build(uint3 did : SV_DispatchThreadID) | 128,1,1 | threads (maxAxis*maxLights,maxAxis,maxAxis), or native generated indirect command |
| GenerateReservoirs(uint did : SV_DispatchThreadID) | 64 | primary visibility capacity; count0 guard |
| GenerateMultibounceReservoirs(uint did : SV_DispatchThreadID) | 64 | multibounce visibility capacity; count1 guard |
| PopulateCellsMain(uint did : SV_DispatchThreadID) | 32 | combined shadow queue capacity; ray count guard |

`USE_MULTI_BOUNCE` is native presence-based. `USE_RESAMPLING` true is explicitly rejected; basic light reservoirs remain mandatory. Native RenderOptions defaults are num_cells=16, lights_per_cell=64, merge_type=1 (FAST_MERGE), resample=false, octahedron=false, parallel_build=false, centroid_build=false, cell_overlap=false. FAST_MERGE is now explicitly defined by the port and accepted from host. Non-default octahedral/parallel build/point-resample/random-merge are rejected. Candidate list jitters once, partitions stored reservoirs into ceil(numLights/8)-wide disjoint segments, collapses each segment using total weight, skips empty segments, and divides each selected target/segmentTotal PDF by actual lightsAdded. RIS processes min(numLights,8) or fewer valid segments, without replacement; a one-directional scene has M=1, not eight identical candidates.

## Buffers and scheduler

- `g_LightSampler_Constants`: maxCellsPerAxis, maxNumLightsPerCell (uint each).
- `g_LightSampler_Configuration`: one native 64-byte LightSamplingConfiguration.
- `g_LightSampler_CellsIndex`: uint; `g_LightSampler_CellsReservoirs`: float2 (selected target, partition total). Allocate maxAxis cubed times maxLightsPerCell.
- `g_LightSampler_PartialMinBounds` and `g_LightSampler_PartialMaxBounds`: float3, capacity ceil(boundsCapacity/256). Two-pass group-shared tree reduction, 256 lanes per pass; FinalizeBounds strided partial reads, then group tree. Host must order ReduceBounds -> UAV barrier -> FinalizeBounds (one group) -> UAV barrier -> CalculateBounds. No single-thread scan of all discovery records.
- `g_LightSampler_BoundsLength`: one uint; MinBounds and MaxBounds: float3 arrays large enough for worst-case wave appends across both discovery stages. Appends and reduction are capacity-bounded; host must not undersize because discarded bounds degrade the proposal.
- `g_Reservoir_IndirectSampleBuffer`: float4 (native half3 origin + half3 hit); MaterialBuffer: uint2 (Lambert RGB halfs, not native full BRDF); ReservoirBuffer: uint4 (native index/half2 params/float W/half M+visibility). Full names start `g_Reservoir_IndirectSample` and end `Buffer`, `MaterialBuffer`, `ReservoirBuffer` respectively. Capacity: primary + multibounce visibility/shadow capacity.
- `g_AmdGI12VisibilityFlags`: adaptation-only RWStructuredBuffer<uint>, one entry per primary+secondary visibility slot, bit 0 = short-ray bypass. Hash helper owns declaration, light Generate writes by visibility index before rejecting an invalid NEE reservoir; host clears each frame. Do not alias the compact shadow queue.
- Existing native hash resources and probe spawn/radiance resources are used unchanged. `gVBuffer` is Falcor PackedHitInfo, not Capsaicin float4 visibility texture.

Reset append/count/scratch buffers as required by native scheduler. Initialize Min/Max slot zero to actual scene bounds for an empty discovery frame, and BoundsLength to zero. Run primary discovery, multibounce discovery, ReduceBounds, FinalizeBounds, CalculateBounds, Build, GenerateReservoirs, GenerateMultibounceReservoirs, PopulateCellsMain, with UAV barriers between producer/consumer dispatches. The hash owner supplies native mip update, resolve, and delayed multibounce update passes. Never fuse delayed multibounce into an immediate path tracer: discovery stores BRDF*cos and PDF, and hash UpdateMultibounceCells applies filtered direct radiance, BRDF/PDF and 1/(1-discard probability) before accumulating indirect cells for later reuse. Secondary discovery misses intentionally add no environment/emission term.

Native first-hit emissive contribution bypasses the world cache; temporal feedback (when enabled with valid previous inputs) validates depth/normal before cache injection. Short-ray bypass marks high bit in resolve and shadow queues. Shadow result always counts a sample even when blocked. Multibounce visibility query indexes primary visibility, not screen-probe query; direct screen accumulation must not use that index.

### Confirmed upstream multibounce bypass indexing correction

Native secondary discovery writes `VisibilityQueryBuffer[count0 + secondaryOrdinal] = parentPrimaryVisibility`. Reservoir generation appends only surviving shadow rays, storing `VisibilityRayBuffer[compactRayOrdinal] = visibilityIndex | bypassHighBit`. Therefore native UpdateMultibounceCells reading `VisibilityRayBuffer[secondaryVisibilityIndex]` is not a legal mapping: it may read stale data or exceed the compact queue's valid prefix. Native screen accumulation also needs `VisibilityQueryBuffer[VisibilityQueryBuffer[secondaryVisibilityIndex]]`, not the parent visibility index itself.

The adaptation preserves native BRDF/PDF/discard-corrected delayed estimator but uses the explicit visibility-indexed flags above, set from the same `distance(parentWorld, secondaryWorld) < cellSize(secondaryWorld)` condition even when no NEE shadow ray survives. Hash UpdateMultibounceCells consumes this flag and follows both query links for screen accumulation. This is an intentional producer/consumer correction, not bit-identical preservation of the upstream indexing defect.

## Fresh Falcor light mapping

No CPU-staged stale light record or uniform direct-light helper replaces the stream. Every dispatch obtains current records:

1. `[0,gScene.getLightCount())`: `gScene.getLight(index)`; Falcor point/spot, directional, distant, rectangle, disc, sphere evaluators.
2. Following range when `g_AmdGI12UseEmissiveLights != 0`: `gScene.lightCollection.getActiveTriangleCount()`, `activeTriangles[index]`, `getTriangle(realIndex)`. Build distribution uses current triangle area, eight-corner geometry and average flux radiance; samples use barycentric material `evalEmissive` with real UV.
3. Final record iff `g_AmdGI12HasEnvironment != 0`: actual `gScene.envMap.eval`, with world-space direction and current transform/intensity. Conditional sample uses uniform sphere (4pi correction); grid proposal uses the coarsest lat-long environment mip as the analogue of native coarsest cube-face averages; full-resolution six-direction sampling is not used. There is no fake sky if no environment exists.

Host must create/update/bind Falcor LightCollection before shader dispatch and set these two flags from actual scene state; setting environment true without an actual map is invalid. Falcor getLightCount is the scene's current bound analytic list. Do not upload a fabricated analytic count or light.

## Known adaptation limits

- Lambert reflection only; no specular/transmission, volumes, curves/SDF/displaced geometry. MaterialBuffer is explicitly Lambert-specific despite preserving native stride/name.
- Native cone-antialiased emission/light evaluation is not reproduced by Falcor analytic helper sampling or evalEmissive. Conditional geometry sampling is Falcor's; no claim of exact Capsaicin radiance.
- Falcor local lights do not expose Capsaicin finite `range`; point/spot volume uses native-style eight-corner inverse-square geometry without inventing range. Spotlight support uses conservative cone/sphere intersection, not corner angular attenuation. Analytic flat area proxy uses area/centroid/absolute-normal geometry, sphere uses area/distance conservative projected bound, not a fixed random surface sample. Triangle proxy retains native centroid/abs-cos eight-corner rule. These are Falcor geometry adaptations, not a claim of bit-identical Capsaicin light shapes.
- Environment coarsest lat-long mip average differs from native cube-face average and is not importance sampling; the texture must have a valid mip chain. A single-mip map cannot supply a global prefiltered average and remains a limitation.
- Lambert evaluation, RIS target and secondary cosine sampling use material properties.guideNormal (normal-mapped and material-facing), with Falcor isValidHemisphereReflection and oriented geometric hemisphere checks. Illegal sampled directions are rejected once without resampling so BRDFcos=albedo*cos/pi, PDF=cos/pi and delayed discard correction stay matched. No global Scene mesh frame flip was introduced.
- No GPU run or image comparison performed by light owner. Subsequent offline SM6.6 DXIL checks used `external/packman/slang/bin/slangc.exe` with `-dxc-path build/dxc-local/bin/x64`: PopulateScreenProbesMain, ReduceBounds, FinalizeBounds, CalculateBounds, Build, PopulateCellsMain compiled successfully. PopulateMultibounceCellsMain and both GenerateReservoir entries reach code generation but require Falcor runtime-provided IMaterial/IMaterialInstance conformances; they are not claimed as fully compiled offline. Include paths include Source/Falcor, Source, deployed shaders (NanoVDB); minimal material descriptor counts, triangle geometry mask, SampleGenerator and material instance size defines are supplied for offline checks. Fixed explicit SceneDefines include (imported modules do not export preprocessor macros), Falcor sd.frame.N access and explicit uint1 cache-cell offset overloads. Source was deployed to Release/shaders for coordinator runtime validation.

## Review correction checks

Isolated CPU counterexamples passed: FAST_MERGE segment coverage/disjointness for 0,1,2,7,8,9,15,17,64 lights, one light produces one segment; sphere fixed +x sample can reject a box on -x whereas conservative area/distance proxy stays positive; a narrow spotlight crosses box centre while all eight corner directions miss its cone; a non-cardinal bright environment patch has zero cardinal LOD0 samples but positive coarse average; parallel min/max partials match global reduction for 0,1,255,256,257,65537 records; back-facing guide-normal flip reverses cosine sign and a perturbed normal's below-geometric-hemisphere direction is rejected. Offline SM6.6 DXIL compilation of the corrected ReduceBounds, FinalizeBounds and Build succeeded. Material-evaluation entries still require runtime conformances. Host owner has the new reduction and 2D PopulateCells dispatch contracts; do not run a mixed old host/new shader scheduler.

GenerateQueueDispatch now writes GPU-count-driven compute indirect commands for discovery, reservoir, shadow, delayed multibounce and resolve queues; no CPU count readback. X=min(groups,65535), Y=max(1,ceil(groups/65535)), empty X=0. Shadow/32-lane stages flatten x+y*(65535*32); 64-lane stages flatten x+y*(65535*64). Existing bounded probe population budget remains through UHD4K. Finite-light shadow rays now preserve the sampled endpoint after normal origin offset. RR keeps H/p but counts all parent proposals, including killed/missed/hemisphere-rejected zero contributions; delayed numerator/denominator share scratch lifetime (see HASH contract). Host Release build and 11 AMD CPU tests passed; new indirect/gather shader runtime validation pending.

## CPU weighting check (earlier merge-with-replacement algebra only)

Ran a standalone Python isolated-interpreter check (not a reference script), seed 914, 100000 trials. Seven lights with weights 1..7 partitioned into three native strided reservoirs, then native stream-collapse: maximum selection-frequency error 0.000603, weighted estimate exactly 28 (expected 28). Eight-candidate M-normalized RIS with nonuniform target and uniform candidate proposals: estimate 11.985996 versus expected 12, tolerance 0.15, passed. This validates weighting algebra, not shader compilation, material mapping, visibility, or visual parity.
