# Kajiya RTDGI screen pipeline

## Status and provenance

`kajiyaRTDGI=false` is the default. `scripts/KajiyaRTDGI.py` exposes `render_graph_KajiyaRTDGI(backend='wc'|'sharc'|'kajiya'|'ddgi')`, with pass `WorldCache` and raw HDR `WorldCache.color` output. RTDGI itself needs no external filtering. The factory now also connects DDGIReconstruct and Accumulate with scoped runtime bypass, exposing `Accumulate.output`, so the interactive mode selector can safely switch to Traditional or Screen Probe without rebuilding the graph. The two standalone launcher wrappers display this shared chain through ToneMapper. No NRD is added. Native cache training/resolve and AMD native screen probes are not replaced.

This is an **experimental original-style port**, not a bit-identical native renderer and not a claim of validated image equivalence. Algorithm source is Embark Studios' MIT-licensed Kajiya commit `9fdec0f074f9f822d395f9cfd041b58749e32303`, available locally in `build/kajiya-reference-9fdec0f`. Source paths are `assets/shaders/rtdgi/`, `inc/reservoir.hlsl`, `inc/working_color_space.hlsl`, `inc/color/ycbcr.hlsl`, and `ssgi/{ssgi,spatial_filter,upsample,temporal_filter}.hlsl`; orchestration comes from `crates/lib/kajiya/src/renderers/{rtdgi,ssgi}.rs`. Full MIT notice is retained in the port shader and `external/kajiya/LICENSE-MIT`, deployed by the existing CMake target.

## Native structural rewrite checklist

The Final Gather UI exposes **Temporal neighbor reuse** as
`kajiyaRTDGITemporalPermutations` (default `true`). This maps the native
`RESTIR_TEMPORAL_USE_PERMUTATIONS` setting: enabled uses up to five historical
streams, disabled retains only the reprojected center stream. Candidate tracing,
path validation, both spatial passes and Resolve remain active. Changing it clears
RTDGI history and advances the gather epoch without restarting the shared cache.
Disabling can reduce energy loss from cross-pixel temporal reuse, but can increase
noise; it is an optional quality tradeoff, not a claim of an unbiased estimator.

Pinned source of truth: `build/kajiya-reference-9fdec0f/crates/lib/kajiya/src/renderers/{rtdgi,ssgi,reprojection,half_res}.rs` and their active shaders. The checked items record implemented structural/native policies and reviewed source counterparts, not bit-identical image equivalence or all-material fidelity.

- [x] Replace materialized six-buffer reservoirs with native typed image SoA, uint payload indirection, packed temporal payload, and two RG32Uint spatial outputs. Preserve actual RGBA16Float temporal hit-normal allocation (the apparent UNORM descriptor is discarded by `temporal_tex_desc`).
- [x] Allocate half-resolution candidates (RGBA16Float radiance/hit, RGBA8Snorm normal), R8Unorm validation pre/current, RG16Float invalidity pair, full-resolution RGBA16Float feedback pair and RG16Float variance pair; AO uses R16Float half/full intermediate/history and R8Unorm final.
- [x] Bridge reciprocal full/half FP32 depth and previous FP32 depth, native RGBA32Float bit-packed generic GBuffer (RGB888 albedo, 11/10/11 WORLD normal, half perceptual roughness/metalness, RGB9E5 emission), half-view RGBA8Snorm extraction, geometric RGB10A2Unorm normal, RGBA16Float current-view XYZ object displacement, and RGBA16Snorm reprojection. `gScene.getPrevPosW(TriangleHit)` supplies previous object/deformed position. Reprojection adds the half-quantized displacement to current-view reconstructed position before transforming to previous camera coordinates, matching native raster/reprojection ordering. Lambertian scope fixes metalness to zero; Falcor's BSDF roughness is already perceptual. Falcor `Scene.slang:617-638` interpolates `prevVertices` for dynamic meshes before previous transforms. This bridge targets ordinary triangle hits; other geometry types remain unsupported.
- [x] Dispatch active compute kernels as 8x8 with native wave exchanges. Only candidate and historical validation require ray generation. Native order is validate, candidate/current invalidity remap, validity integrate, temporal, spatial x2, resolve, temporal filter, spatial filter.
- [x] Restore payload source addressing, saved ray hit distance/dot, native half stores, explicit zero OOB integer loads, zero-weight stream semantics, spatial Jacobian without temporal distance clamps, sample/center reciprocal depth ratios, camera-axis view-normal Z, and frame-zero validation cadence. Preserve distinct biased trace origin, biased-depth temporal offset reference and unbiased spatial/near-resolve references. Candidate metadata writes fresh candidate distance only on tracing frames, independently of selected history. Validation frames without selected history use native zero-radiance/origin and `(1,1,1)` hit/normal defaults.
- [x] Import native hash/R2/blue noise/basis, resolve quad stratification and per-pixel IGN. Exact LUT is `assets/images/bluenoise/256_256/LDR_RGBA_0.png` from the pinned reference, loaded without sRGB conversion/mips. Native spatial offsets cast before integer addition; display-filter offsets cast after floating addition, matching their respective original shaders.
- [x] Isolate camera-only sampled-emitter/local-estimator seam without changing cache training or complete WC/SHaRC outgoing payloads. Kajiya B path-length-one emission is suppressed only for active sampled-triangle membership. Off-screen local triangle NEE iterates all Falcor active triangles sharing native hash float2, native sqrt barycentric transform and 4% diffuse-albedo uplift. Native sun/directional shadow interval remains `[1e-4,1e4]`; finite Falcor analytic samples instead end at `sample.distance - max(1e-4, sample.distance*1e-6)` from the exact sampled shading origin, avoiding blockers beyond point/spot/local-area lights (directional/distant samples use LightHelpers' FLT_MAX sentinel). Empty intervals are skipped. Triangle interval is `[1e-3,dist-2e-3]`; degenerate/near-empty intervals and nonpositive native area/dist²/two-cosine contributions are rejected before tracing, without consuming additional random dimensions. External triangle-list ownership remains a named scene bridge, not a claim that Falcor light ownership equals native Kajiya.
- [x] Build pinned `build/windows-vs2022` with pinned CMake 3.24.1+nv3, target RTXGIDDGI Release. The current six-fix revision passes all 100 discovered DDGI CPU tests, including 35 RTDGI policy/layout/regression tests; the pinned Release target builds successfully. These CPU tests include numeric finite-light, empty-center, converged-display, typed-lattice, barrier-state and triangle-rejection counterexamples, not GPU execution. Coordinator independently compiled/executed the latest review-corrected snapshot on all four factory backends; its smoke checker passed. Independent follow-up source reviews reported the identified reservoir/filter/host residuals fixed. These build/smoke/source checks are not native image-equivalence validation.

Kernel/layout evidence map: native `fullres_reproject` ↔ `kjRtdgiReproject`; `diffuse_validate.rgen` ↔ `kjRtdgiValidate`; `trace_diffuse.rgen` ↔ `kjRtdgiCandidate`; `temporal_validity_integrate` ↔ `kjRtdgiInvalidityIntegrate`; `restir_temporal` ↔ `kjRtdgiTemporal`; `restir_spatial` ↔ `kjRtdgiSpatial` (two invocations); `restir_resolve` ↔ `kjRtdgiResolve`; `temporal_filter` ↔ `kjRtdgiTemporalFilter`; `spatial_filter` ↔ `kjRtdgiSpatialFilter`. `reprojection.rs` and `half_res.rs` provide prerequisite bridge images; `ssgi.rs` provides AO horizon/spatial/upsample/temporal stages. Optional `restir_check.rgen` is disabled by native default and is not required for that default path. Bounced B10G11R11 spatial images are inactive under native default `RTDGI_RESTIR_SPATIAL_USE_RAYMARCH_COLOR_BOUNCE=0` and must not be confused with active radiance payloads.

## Stages and original policies

1. Internal half-resolution AO-only horizon visibility: six samples on each side of a rotating view slice, original horizon arc integration, original 3x3 depth/normal bilateral, full-resolution depth-aware upsample, 5x5 temporal bounding box and 1/8 accumulation.
2. Full-resolution screen-GI reprojection with explicit geometry validation.
3. Every third frame validates historical **original ray origin/direction**, refreshes radiance for comparable hit distances, and reduces M/W on sudden brightening. Frame zero remains a validation frame (native `%3==0`); cleared history avoids invalid validation rays and only near-field candidates trace.
4. Uniform-hemisphere half-resolution candidates use phase sequence `(1,1),(1,0),(0,0),(0,1)`. Validation frames still trace near-field candidates, with radius `viewDepth * 80 / height * 0.5`; other frames trace to 10000 world units.
5. Temporal reservoirs preserve original five permutation candidates, luminance/hemisphere target, relevance, invalidity-dependent M clamp20, W clamp10, geometric Jacobian, and deliberately slow `centerM+0.5` M progression. These practical policies are biased; this is not an unbiased generic ReSTIR implementation.
6. Two spatial passes use eight/five samples, original golden-angle kernels, AO steering, soft back-facing normal influence and depth rejection, **square-root** reconnection Jacobian, input M clamp500, W clamp10. Final pass applies original six-step projected inverse-depth visibility with quantized-lattice conservative depth bias. Reciprocal positive view depth replaces the original reversed-infinite depth scale, which cancels in comparisons/ratios.
7. Full-resolution four-neighbor resolve combines near-field candidates and far-field reservoirs using complementary distance fades and original `2*cos(theta)` normalization.
8. Crunched YCbCr temporal GI filter with 5x5 variance/bounding box, moments history, invalidity and sample-count adaptation. Display-only spatial filter uses the original nonlinear radiance compression, eight golden-angle taps, depth/AO steering, and stores a distinct full-resolution RGBA16Float output before a separate Falcor composite kernel consumes it. Its output does **not** recur as feedback.

AO is **ambient visibility**, not occlusion fraction: open flat horizon integrates to approximately1; narrowing both hemispheric arcs reduces it. The historical input name `rtdgiOcclusion` is retained but its documented units are visibility, open=1. Optional full-resolution input overrides internal AO; the factory always uses the actual internal producer, not constant guidance.

### Selectable AO in RTDGI

With **Ambient occlusion (screen space)** enabled, **AO method** selects one of two paths.
The script property `kajiyaRTDGIAOMethod` accepts `"Kajiya"` (default) or `"Lumen"`.
The existing `kajiyaRTDGIAO` switch bypasses both paths when off.
Changing the active method invalidates RTDGI history and external accumulation.

- **Kajiya (reconstruction)** keeps the native visibility guide described below.
- **Lumen (short-range)** uses the same half-resolution depth, horizon search,
  plane-aware upsampling, neighborhood clamp and multibounce AO functions as
  Screen Probe Gather in `LumenShortRangeAO.slang`. The native guide is set to
  one. AO modulates filtered diffuse GI once, leaving direct light, emission
  and reservoir feedback alone. An external visibility input overrides the
  internal visibility at composition.

The adapter uses RTDGI's motion and depth-tested reprojection taps, a separate
per-pixel history capped at 32 frames and the existing R8 visibility output.
It has no probe hit-motion signal. The Screen Probe Gather AO setting is independent.
The local Sponza comparison with PT error maps is in `docs/RTDGI-AO-Methods.md`.

### AO signal and visible darkening (2026-12-14)

Native Kajiya uses AO as a guide for reservoir spatial reuse, near/far Resolve and
the final spatial filter. There is no final `GI *= AO` in its composite. This port
preserves that behavior. The Lumen Screen Probe AO switch has a different role:
its separately filtered visibility is applied to GI with the multibounce AO
approximation. Equal switch states do not imply equal AO compositing.

`tests/ddgi/rtdgi_ao_diagnostics.py` reads the existing `krtAO`/`lspAO` diagnostic
textures directly, including R8 UNORM conversion, and captures AO-on/off lighting.
Set `RTDGI_AO_OUTPUT` to a new directory; optional `RTDGI_AO_MODE` selects
`KajiyaRTDGI` (default) or `LumenScreenProbeGather`, and `RTDGI_AO_SCENES` selects
`plane,contact,sponza`. The embedded Python can use the existing cp310 NumPy in
`build/parity-python` through `FG_PT_PYTHON_PATH`. Run the corresponding
`check_rtdgi_ao_diagnostics.py` against the output directory.

SponzaLambert, 640x360, FixedDepth lighting without an external cache, 256 warmup
frames plus a 24-frame mean per switch state:

| Quantity | Kajiya RTDGI | Lumen Screen Probe |
|---|---:|---:|
| Mean AO visibility (1=open) | 0.853 | 0.937 |
| Minimum temporal-mean visibility | 0.104 | 0.241 |
| Fraction of valid pixels with visibility <0.75 | 20.6% | 5.0% |
| Indirect luminance change, AO on vs off | +0.64% | -6.18% |
| Total luminance change, AO on vs off | +0.064% | -0.852% |

The RTDGI signal detects substantial occlusion, while its effect on final image
luminance is small in this test. Its Resolve near-field mean drops from 0.001808
to 0.001194, while far-field mean rises from 0.012553 to 0.012851. Guide-dependent
reuse and filtering mean that enabling AO does not enforce monotonic darkening.
These static switch measurements are not PT accuracy claims or a universal
strength ranking. No PT was rendered and no strength multiplier was added.

Records: `build/rtdgi-ao-diagnosis-20261214-03/checked.json` and
`build/lsp-ao-diagnosis-20261214-02/checked.json`. The flat-plane control has
mean visibility 0.980 and near-zero lighting change; the contact blocker also
produces nontrivial AO. No missing AO binding or reversed visibility convention
was found in this audit; native-versus-port pixel equivalence remains untested.

## Radiance contract and screen feedback

All recursive values are physical, unexposed linear radiance; `gIntensity` applies only when writing display indirect. Reservoir radiance is B outgoing radiance. Original unit proposal normalization is retained in the reservoir; full-resolution resolve supplies `2*cos(theta)` for uniform-hemisphere integration of incident radiance divided by pi.

Screen feedback stores **demodulated incident indirect / pi**, never emission, direct lighting, A albedo or display intensity. At an on-screen B with matching current depth and valid reprojected feedback, return eligible B emission + analytic direct + B diffuse albedo times feedback, exactly once. For the Kajiya backend's camera path-length-one bridge, eligible emission excludes sampled active triangle emitters, matching native ownership; complete WC/SHaRC cached outgoing values are never emission-subtracted. As in the original, emissive-light NEE belongs to the off-screen fallback rather than the screen-feedback branch. Off-screen B goes through `finalGatherHitRadiance()` and the unified representation adapter: WC/SHaRC values are complete outgoing radiance; Kajiya indirect is composed with `kjCacheLocal`; DDGI irradiance adds local and B albedo/pi. No cache outgoing value receives an extra B albedo/local term.

The screen-feedback and fallback branches prepare the same material-facing policy before material construction. Kajiya B hits force two-sided shading and use `kjSurfaceEmission` on both branches; the native distinction remains that emissive-light NEE is off-screen only. Other backends reject unsupported one-sided backfaces before either branch. Primary candidate hemispheres, resolve cosines, AO normals and Kajiya/DDGI transport queries use the material's normal-mapped, oriented guide normal rather than the untextured vertex frame; primary normals use the same adjustment hint as primary shading. Native WC and SHaRC cache-addressing normals remain oriented face normals, matching their producers independently of lighting normals.

## Histories, resets and supported scenes

Dedicated histories use separate native read/write image sets; temporal-only reservoir ownership ping flips after all spatial/resolve/filter readers finish. Feedback, moments, depth and AO histories ping-pong together. Validation mutates native historical radiance/reservoir images in place before candidate and temporal consumers; there is no materialized validated-history scratch. Stage synchronization is owned by Falcor's bound-resource preparation, not an all-resource UAV sweep: `Scene::raytrace()` calls `RenderContext::raytrace()`, and `ComputePass::execute()` calls `ComputeContext::dispatch()`; both invoke `ParameterBlock::prepareDescriptorSets()`. It recursively prepares bound SRVs/UAVs, transitions states through `prepareResource()`, and inserts a UAV barrier for a bound UAV already in UAV state. Thus validation's in-place history writes, UAV-to-SRV consumers and clear-to-first-use dependencies remain ordered. Reset clears retain their synchronization path; RG32Uint temporal/spatial reservoirs use integer `clearUAV(..., uint4(0))` because `clearTexture()` rejects Uint formats. Copy paths retain their own CopySource/CopyDest transitions. Ownership-changing reservoir views default to null in the common binder: only temporal binds ReservoirOut, each spatial pass binds its distinct ReservoirInput/SpatialOut, and resolve binds ReservoirResolved. This is required even for inactive entrypoint globals because bound-resource preparation does not filter them; no stage may bind the same image as both SRV and UAV. The CPU contract parses the actual complete Krt binding table and verifies disjoint SRV/UAV sets across both ping states and all stages. No extra explicit dependency was evidenced in this pipeline. Histories are invalidated and cleared on explicit `reset()`, backend/config changes, scene replacement, resize, geometry/material/light-count/environment discontinuities, camera switch and frustum/aperture/focal-distance changes. Ordinary camera motion reprojects; ordinary light intensity/motion/property edits are handled by historical ray validation instead of resetting every frame. Native backend light-history policies remain independent.

Supported target is static opaque Lambertian triangle geometry, pinhole camera, diffuse-only GI. Non-diffuse gather, external RTXDI, alternate ReSTIR, raster probe update and AMD backend combination are rejected. Non-Lambertian/transmissive materials are **not automatically detected/rejected** and are outside correctness claims. Ordinary triangle object motion uses previous-position transport; mesh/topology changes still cause resets.

Runtime `kajiyaRTDGI` changes rebuild dedicated programs before execution. `enableGI=false` skips all RTDGI stages, preserves primary direct shading, and exports zero indirect channels; re-enabling resets histories. AO retains the native mixed lattice: half-depth and spatial half-normal fetches rotate on the four-phase lattice, horizon reconstruction uses half-resolution center UV with phase-sampled depth but the center normal from full-resolution `2*c`, and upsample rejection uses unphased full-resolution `2*q` depth. Temporal permutation reads motion/validity at the original offset full-resolution pixel before XOR, then uses native nearest-half-resolution rounding independently of phase. Validation differences are gathered from historical storage into current coordinates using phase-pixel motion before raw/blurred invalidity is consumed; integrated invalidity history separately retains native unphased `2*c` motion. Spatial reservoirs retain the selected temporal source pixel for final visibility length, distinct from both their current receiver and historical trace origin. Display depth weights use view-space geometric normal z and reciprocal-depth center/sample ratios. Spatial center receiver position/depth/normal comes directly from typed half-depth/normal even when its reservoir payload is zero; raw center M still controls native kernel narrowing, while zero-payload neighbor samples remain skipped. A display-filter center with stored confidence exactly one bypasses crunching/neighbors and writes its RGB directly through the mandatory RGBA16Float boundary. After the bridge, validity-only checks consume the existing typed full/half-depth zero sentinel, preserving explicit OOB checks and rotating/unphased lattice choices; only bridge surface/material extraction retains `krtSurface()` calls.

GBufferRT `mvec` was inspected and includes previous object transforms/deformation, but native reprojection requires 3D displacement, not only UV motion. The port obtains `gScene.getPrevPosW`, computes previous-minus-current world position in the CURRENT view frame, stores it in RGBA16Float, then reprojects the reconstructed current position plus this quantized displacement. This works with or without optional graph `mvec`; no camera-only fallback remains. GeometryMoved no longer resets RTDGI alone; topology/mesh/material discontinuities still reset it. Native backend reset policies are unchanged. Factory disables DOF and centers visibility samples.

## Adaptations and fidelity limits

- Falcor scene/material/direct-light/environment bridges replace Kajiya's Vulkan bindless renderer, layered BRDF and light list. The target is Lambertian transport, not native glossy BRDF equivalence.
- Sampling uses the pinned Jenkins/hash-combine, mantissa conversion, R2 phase shift and exact native RGBA8 blue-noise LUT. Falcor's scene/material light sampler remains an adaptation for analytic lights rather than Kajiya's atmosphere/SUN model.
- Persistent reservoirs use native typed images and uint source-payload indirection. `KrtSample` is register-local only. Half quantization occurs at native image stores and packed MW/temporal offset-luminance boundaries. Buffer allocation statistics are zero; texture statistics sum actual owned image capacity. The native inactive B10G11R11 bounce pair is allocated separately; bridge depth/normal/velocity resources are additional scene-adapter storage, not widened algorithm histories.
- Projection/reprojection and depth fetches use explicit bounds checks and geometry-derived depth rather than native depth textures. GI history uses validity-masked bilinear fetching and Catmull-Rom sharpening where surrounding quad masks accept it; moments and AO history use bilinear fetching. The original projected conservative screen test is retained in reciprocal view-depth coordinates, but image equivalence is not established.
- AO-only horizon producer omits the original inactive lighting/color accumulation (USE_AO_ONLY). AO normal-projection basis uses Falcor projection matrix scales. Temporal AO history and GI moments use unconditional native linear-clamp history fetching, including cleared first-frame history and offscreen reprojections.
- Native invalidity integration uses 5x5 blur, actual compute-wave XOR2/16 smoothing, XOR1/8 disocclusion edge reduction, eight-tap reprojected history and 0.75 decay. Validation pre sky is 1 (`diffuse_validate.rgen.hlsl:52-54`); candidate-remapped current sky is 0 (`trace_diffuse.rgen.hlsl:57-61`), intentionally distinct. Reprojection maps retain quad validity masks, SNORM-equivalent motion quantization and grazing confidence; GI temporal bbox uses that confidence. Native neighborhood history-difference and second-moment bookkeeping is retained (its diagnostic-only quantities do not alter active equations).
- The coordinator's four-backend smoke passed runtime Slang compilation and its checker after this rewrite. A C++ plugin build alone does not compile runtime Slang entrypoints. Native-versus-port numerical image equivalence, complete dynamic/deformation scene coverage and performance profiling are not established by these finite-output smoke checks and remain separate validation work.

Stats: `kajiyaRTDGI`, `kajiyaRTDGIHistoryValid`, `kajiyaRTDGIResetCount`, `kajiyaRTDGIStageMask` (131071 means fifteen native algorithm dispatches plus input bridge and final half-output composite bridge), `kajiyaRTDGIFrame`, `kajiyaRTDGIHalfWidth/Height`, `kajiyaRTDGIAllocatedBufferBytes`, and `kajiyaRTDGIAllocatedTextureBytes`.
