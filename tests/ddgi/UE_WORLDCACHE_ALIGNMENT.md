# Official UE World Cache port work log

Target UE commit: f914da43d1d0536efac934ed3e68f808d48475ff (2026-11-28), local branch `reference/ue5-main-20261130`. WorldCache files unchanged relative to cdec03e9. Scope: opaque diffuse, color/normal textures and alpha visibility bridge; Final Gather excluded from algorithm changes. Preserve user WorldRadianceCache changes.

## Required alignment checklist

- [x] Fetch and freeze official source SHA; preserve previous branches/untracked files.
- [x] First research round: eight independent source agents and one online metric agent.
- [x] Packed xyz8/clip5/face3 key, face1..6, XXHash32 high bits, four probes and uint CAS.
- [x] R16 entry state, typed R11G11B10 lighting, uint4 fixed1000 accumulation.
- [x] Radius5.12m/resolution80/maxlevel23, bias1e-4m, snapped camera coordinate organization.
- [x] Parent unwrap and range eviction, age64/history16, official in-place single Update.
- [x] Remove previous-lighting snapshot and separate eviction.
- [x] Staged Generate / MaterialTrace / LastBounce / DirectLighting / Backprop / Update.
- [x] MaxBounces3 means two material vertices plus terminal; continuation probability .5, no 1/p correction.
- [x] Initial shading normal, continuation/key geometry normal; explicit PCG random dimensions; packed ray directions.
- [x] Per-vertex complete sample; separate direct/incoming clamp40 (0=black); one fixed-point rounding.
- [x] Fixed cache pre-exposure1/16 and stochastic R11G11B10 quantization; view pre-exposure explicit1.
- [x] Persistent dynamic history; camera-switch invalidation; freeze cache origin and refill-on-clear.
- [x] Official Vec2 blue-noise extracted by user's direct command; PNG/raw hashes and 10 golden texels independently checked. Shader atlas indexing matches official UNORM Load. Runtime path corrected to explicit runtime/data; final GPU smoke pending.
- [x] Point/directional restricted world-grid/reservoir bridge reviewed; added grid-AABB and per-vertex energy estimate culling. Shared Falcor radius4/near clamp kept explicit. Area/spot/finite-angle modes are not claimed official-equivalent.
- [x] WorldCache-only low-frequency sky cube and source mip filtering, WrapU sampling, FP32 intermediate; shared PT/DDGI environment unchanged. Angular kernel remains an explicit non-bitwise bridge.
- [x] Fresh eight-agent implementation review completed; main-thread fixes narrowly rechecked: packed direction/basis, reset isolation, SHaRC regression, energy cull, shadow interval, default diagnostics, stage bindings, texture dimension rounding, HDR sky filtering. Final runtime smoke after blue-noise path fix remains pending.
- [x] Completed 1920x1080 SponzaLambert WC+same halfFG vs historical DDGI, independent131072spp PT. Results: build/ue-worldcache-official-20261130/comparison-1080p/captures/report.html. Graph1.8312 vs3.7612ms; update .1572 vs1.5040ms; MSE .000151944 vs .0000587969; mean HDR-FLIP .13087 vs .28344. Input hashes unchanged. PT-noise/MSE gate passed; WC FLIP reference/accumulation-doubling changes slightly exceed1%, disclosed in report. Warmed static benchmark, not cache cold-start.

## Explicit engine adaptations / unresolved boundaries

- Falcor shared point light model retained for common PT/DDGI benchmark: 4m influence window and near-distance attenuation clamp. UE point near-field photometry is different; do not claim per-value equality.
- Current area lights are not yet official integrated irradiance + independent visibility; no strict alignment claim for analytic area lights.
- World-grid dimensions16^3*8, first half-extent16m, cap128 and local candidates16. Initial bridge culls normal points by shared4m radius; spot/area conservative list. Energy pruning requires review.
- Falcor scene positions are float; double CPU snapping cannot recover already lost large-world precision. Current tests are near origin.
- Compute generation/last/direct use Falcor scene/material/inline query API; material trace uses RGS. No material sorting (official default off), no asynchronous queue claim.
- Official diffuse ScreenProbe consumer compiles ALLOW_FILTERING=0 despite global FilterLookup=true; optional consumer filter remains off. FG unchanged except existing cache representation interface.

## Metrics evidence and intended protocol

NRC 2021 reports MRSE, FLIP and temporal adjacent-frame SMAPE: https://arxiv.org/html/2106.12372 . Official HDR-FLIP: https://github.com/NVlabs/flip . DDGI original https://jcgt.org/published/0008/02/01/ ; do not invent unsupported claims that every GI paper uses PSNR/SSIM.

Use scene-linear HDR RMSE/global relative L2, mean HDR-FLIP with common reference-derived fixed exposure range and ACES/PPD, fixed-scale error maps and crops. Global relative RMSE is relative L2, not a separate independent metric. Common surface mask; PT no FG and two independent seed sequences; qualify reference noise rather than relying on spp alone. Reference-noise-power <=1% of smaller method error is our engineering goal, not universal paper standard. Report cold-start and warmed accumulation separately, GPU pass timing separately from nested stages, and no image auto-exposure. Final scene inputs and binaries must be hash-frozen.

## Review closure and benchmark scope

Fresh eight-agent findings have been corrected or explicitly bounded. Official typed layout, packed/hash/range, vertex/backprop/count and exposure were accepted in static review. Corrections included unsigned-offset SNORM packing, Duff basis, effective-downsample integer rounding, backend reset isolation and pending consumption, SHaRC pause/scene-change isolation, invalid-entry direct short circuit, two-level point energy culling and shadow interval, non-debug statistics disabled, per-stage bindings relying on Falcor automatic dependencies, and source-footprint sky mip filtering. No claim of GPU bitwise equivalence.

Accepted bridge scope for final benchmark: ordinary point + zero-angle directional lights, opaque Lambert materials with Falcor color/normal/alpha visibility semantics. Shared Falcor point radius4/near-clamp is retained so PT/DDGI/WC use the same lighting model; analytic area/spot/finite-angle lights are not certified equivalent. WorldCache sky angular filtering is approximate, not UE's exact reflection-cube kernel. Async/material-sort/hit-lighting auxiliary cache remain excluded as previously documented. These are limitations, not secretly 'fixed' official behavior.

Benchmark scripts: `ue_worldcache_ddgi_1080p.py`, `run_ue_worldcache_ddgi.py`, `score_ue_worldcache_ddgi.py`. Main comparison is SponzaLambert at 1920x1080, both methods half-FG960x540, WC official defaults, DDGI historical24x12x16/256 rays/.97 hysteresis/.05 biases. 8192 warmup and32768 accumulation with convergence checkpoints; PT two8192-frame sequences at8spp/frame =131072spp total. Reference qualification remains measured, not assumed. Results cannot be reported until successful complete.json and no changed inputs.

## Current build record

Host builds and 320x240 stage/inline smoke passed before final world-grid/sky/random closure. This is NOT final review acceptance. Initial compilation fixed uint2 conditional using any(). All results and initial source backup under `build/ue-worldcache-official-20261130/`; never overwrite completed results.
