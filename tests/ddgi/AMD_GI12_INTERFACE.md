# AMD GI-1.2 shader interface

Status (2026-12-02): integrated host C++ Release build, 15 AMD CPU tests and 5 common-cache regression contracts pass. Native interpolation and compact GPU-queue dispatch executed successfully in Mogwai/D3D12 on RTX 5070. Default 14/4 native run completed 8192 warmup + 16384 accumulation frames; a multibounce-off run completed 2048 + 4096. Runtime half/common-to-native/full switching and back, native freeze rejection, GI-off rendering and conditional multibounce allocation passed. Inputs remained unchanged during both native validation runs. Results live in build/amd-native-final-20261202-r3, build/amd-native-off-20261202-r3 and build/amd-native-interfaces-20261202-r3. This is a validated diffuse-core port, not complete official-renderer parity; independent reference-noise qualification, dynamic geometry and broader scenes remain unverified.
Reference: Capsaicin v1.3 commit `914b91596cd119eda85fbc1d3c7ee6ac391b1452`.
`AmdGI12Shared.slangh` contains the full AMD MIT notice. Native structures and
resource identities are retained rather than replaced by a new cache format.

## Include / ownership

Shader directory is `Source/RenderPasses/RTXGIDDGI`.

1. `AmdGI12Shared.slangh` owns constant structures, enums, global camera state,
   common GBuffer reads, and native compute indirect command.
2. `AmdGI12Scene.slang` includes Shared and imports Falcor scene/intersection,
   material shading, geometry helpers, SampleGenerator. It owns `gVBuffer`.
3. Hash owner includes Shared and owns native HashGridCache visibility/data/desc,
   helper math (prefixed), and all native hash buffer declarations/macros.
4. Probe owner includes Scene/Shared and owns all native screen_probes buffer
   declarations, LDS and prefixed probe math. Do not redeclare these in Shared.
5. Light/trace owner owns light sampler resources, light mapping/PDFs, RNG,
   Lambert sampling, environment and actual closest/shadow trace functions.
6. Host owns program construction and reflected resource binding. None of these
   interface files adds a selector or registers a render pass.

Typical shader include order: Shared, Scene, hash helper, probe helper, light
helper, then stage kernels. Include guards allow redundant Shared includes.
Owners must agree cross-module stage helper names; no fake fallback stubs.

## Shared types and resources (implemented)

`ScreenProbesConstants` and `HashGridCacheConstants` retain native ordered fields
and native debug enums. `HashGridBufferNamesFloat/Uint/Uint2/Float4` retain native
ordinal values (including optional debug buffer slots). The shared shader owns
`ConstantBuffer<ScreenProbesConstants> g_ScreenProbesConstants` and
`ConstantBuffer<HashGridCacheConstants> g_HashGridCacheConstants`.

Camera globals:

- `float3 g_Eye, g_PreviousEye`; `float2 g_NearFar` (near, far).
- `uint g_GroupSize, g_FrameIndex, g_UseDirectLighting, g_UseTemporalFeedback`.
- `uint2 g_BufferDimensions`; `int2 g_BlurDirection`.
- `float4x4 g_ViewProjection, g_PreviousViewProjection,
  g_ViewProjectionInverse, g_PreviousViewProjectionInverse, g_Reprojection`.

These are direct reflected globals. The reference's GI1Constants SBT addresses
are intentionally omitted: Falcor owns SBT creation. Bind matrices by reflected
field; do not memcpy the native C++ GI1Constants into this interface.

GBuffer SRVs:

- `Texture2D<float> g_DepthBuffer, g_PreviousDepthBuffer` (raw D3D device depth).
- `Texture2D<float4> g_GeometryNormalBuffer, g_ShadingNormalBuffer,
  g_PreviousNormalBuffer` (native encoded normal, `2*xyz-1`).
- `Texture2D<float2> g_VelocityBuffer` (current UV minus previous UV).
- `Texture2D<float4> g_PreviousDetailsBuffer, g_PrevCombinedIlluminationBuffer`.
- `SamplerState g_NearestSampler, g_TextureSampler`.
- Scene: `Texture2D<PackedHitInfo> gVBuffer` (real Falcor visibility).

Host must construct depth/encoded normal views from Falcor vbuffer if graph does
not supply native-layout GBuffer. Merely binding Falcor packed/oct normals to
these float4 SRVs is invalid. Previous textures must be previous frame inputs,
not current aliases. Temporal feedback is natively false by default.

`DispatchCommand` has four uints `num_groups_x/y/z,padding` (16 bytes);
`RWStructuredBuffer<DispatchCommand> g_DispatchCommandBuffer` and
`StructuredBuffer<uint> g_CountBuffer` retain native names. D3D12 dispatch reads
first 12 bytes, host allocation must allow indirect and UAV usage. A host may
replace this with a documented byte-address equivalent only together with all
stage stores and bindings; do not bind a raw buffer as structured accidentally.

## Scene bridge functions (implemented, no trace stubs)

- `TriangleHit amdGI12MakeTriangleHit(uint instance_index, uint geometry_index,
  uint primitive_index, float2 barycentrics)`.
- `ShadingData amdGI12LoadSurface(uint instance_index, uint geometry_index,
  uint primitive_index, float2 barycentrics, float3 incidentDirection)`.
- `ShadingData amdGI12LoadSurface(PackedHitInfo packed, float3 incidentDirection)`.
- `void amdGI12UnpackTriangleHit(PackedHitInfo packed, out uint instance_index,
  out uint geometry_index, out uint primitive_index, out float2 barycentrics)`.
- `bool amdGI12AlphaRejected(BuiltInTriangleIntersectionAttributes attributes)`
  (called only in any-hit context).
- `float3 amdGI12ReconstructPosition(float2 uv, float depth,
  float4x4 inverseViewProjection)`.
- `float3 amdGI12PrimaryDirection(uint2 pixel)` (Falcor camera pinhole ray).
- `float3 amdGI12RayOrigin(ShadingData sd, float3 direction)` (geometric offset).
- `BSDFProperties amdGI12MaterialProperties(ShadingData sd,
  inout SampleGenerator sg)` (explicit LOD0 material evaluation; sg retained for
  caller API compatibility, does not consume random dimensions).

Native queue format remains `HashGridCache_Visibility` packed float4. Store
Falcor global GeometryInstanceID.index in native instance_index and **zero** in
geometry_index; global ID already includes DXR GeometryIndex. Front-face must
come from intersection HitKind, not from interpolated normal. `incidentDirection`
is actual A->B, not normal; prepareShadingData receives its negation as wo.
Surface is real Falcor ShadingData (`posW`, `faceN`, `frame.N`, `frontFacing`).
BSDFProperties supplies `diffuseReflectionAlbedo` and `emission`. User scope is
pure Lambert: disable native specular-material branches consistently. Do not
invent a GGX guidance mixture to substitute the requested Lambert model.

## GBuffer preparation entry

Compile `AmdGI12Scene.slang` entry `amdGI12PrepareGBuffer` with
`AMD_GI12_PREPARE_GBUFFER=1`. Thread group is 8x8; dispatch frame dimensions.
Bind `gVBuffer`, camera constants, and UAVs `g_AmdGI12DepthOut` (R32Float),
`g_AmdGI12GeometryNormalOut` / `g_AmdGI12ShadingNormalOut` (RGBA16Float),
`g_AmdGI12VelocityOut` (RG32Float or RG16Float). No UAV declarations are enabled
in normal scene-bridge includes. Ping-pong these outputs into prior SRVs.
Miss depth is 1 and normals/velocity are zero. Velocity uses current and prior
projection of current world position: **static geometry only**. Moving objects
require actual previous vertex positions or a correctly converted motion-vector
input. This limitation must be fixed or surfaced, never claimed as dynamic
object reprojection support. Previous details and feedback illumination are not
synthesized by this entry.

## Native allocation / correctness constraints

Default resampling=false, multibounce=true, temporalfeedback=false. Disabling
resampling must NOT disable GenerateReservoirs or GenerateMultibounceReservoirs.
Default probe side=8, spawn tile side=16 (QuarterSpp); rays are
`ceil(W/16)*ceil(H/16)*64`. Preserve native importance and adaptive patch formulas.
Hash capacity defaults use exponents: buckets=2^14, tiles/bucket=2^4, each tile
8x8+4x4+2x2+1=85 cells. Direct+indirect uint2 values plus both uint4 scratch sets
alone cost 1020 MiB. Host must expose explicit adjustable capacity and document
any reduced default; budget excludes probe textures/queues/metadata/light grid.

Cache descriptors use actual eye, hit position, A->B ray direction and distance
(including native near/far bit). Never substitute normal or omit distance.
Cache values are outgoing BRDF-weighted radiance: common FG must not multiply
by hit albedo again. Emissive hits bypass the cache to avoid enlarged area lights.
Delayed multibounce reads filtered DIRECT radiance only (official finite-order
transport), writing indirect scratch consumed on the next parent tile update;
it never recursively reads indirect radiance. Keep history filter/project when
probe guiding consumes them. Native fullres interpolation is now the default
consumer (amdGI12NativeGather=true); native reflections/final denoiser and
SSGI/near-field AO/bent-normal producers remain excluded. amdGI12NativeGather=false explicitly selects public common FG. Native
mode rejects update=false (screen history cannot safely freeze), forces
useRTXDI=false, disables finalGather/halfResolutionGather/ReSTIR, outputs fullres color,
indirect and gatherDiffuse, and must not feed a second FG. The factory feeds
WorldCache.color directly to Accumulate. Interpolation follows official
HAS_OCCLUSION-disabled bent-cone SH evaluation with AO=1 and shading normal;
SSGI/near-field AO and bent-normal inputs are not fabricated or implemented.
Primary direct is analytic-only plus emission; SH incident irradiance is
multiplied by primary diffuse albedo/pi exactly once. Automatic Falcor UAV ordering is preferred to blanket barriers.

## Verification boundary

Scene APIs are matched against existing RTXGIDDGI and Falcor source interfaces.
Offline compiler and complete stage linking are still required; this interface
alone is not a compiled shader program and does not prove native updater fidelity.
