# Lumen World Cache upgrade validation

## Scope

This is a targeted adaptation of newer UE World Cache mechanisms, not a wholesale UE pipeline port. Retained: Falcor materials/lights, explicit signed world keys, float-CAS accumulation, total diffuse outgoing-radiance contract, lightweight terminal bootstrap. Added: full-window deduplication before insertion; next-vertex current-direct bootstrap; parent history from immutable completed lighting; separate eviction dispatch; explicit lookup validity; direct-only consumer miss fallback; consistent optional radiance clamp. Tangent-plane consumer filtering is optional (`worldCacheFilter`, default false).

Not implemented: UE material/bookmark sorting, incoming-radiance auxiliary cache, complete complex-material transport, local dynamic invalidation. The existing global geometry/light/material reset policy remains; continuous scene updates can still repeatedly cold-start the cache.

## Reproduce

Use the project build configuration, Release RTXGIDDGI + Mogwai. No two rendering benchmarks should run simultaneously.

```text
python -I tests/ddgi/run_worldcache_upgrade.py --output <new-empty-result-directory>
python -I tests/ddgi/run_worldcache_upgrade.py --output <new-empty-updated-directory> --no-pt
python -I tests/ddgi/score_worldcache_upgrade.py <baseline> <updated> --reference <high-spp-reference-captures-directory>
python -I tests/ddgi/report_worldcache_upgrade.py <baseline> <updated>
python -I tests/ddgi/test_worldcache_upgrade.py
```

`worldcache_upgrade_reference.py` and `worldcache_upgrade_regression.py` run inside Mogwai using `WC_REFERENCE_OUTPUT` and `WC_REGRESSION_OUTPUT`, respectively. Reference generation uses two independent 65536-spp sequences (131072 total). Launch at 960x540 with D3D12. Keep all inputs unchanged during a benchmark. The launcher archives source, binaries, deployed shaders and scripts, and fails if their hashes change during the run.

## Measurement protocol

Two static pure-diffuse scenes: CornellLambert and SponzaLambert; 960x540 output, half-resolution FG, 2048 cache warmup frames, 4096 image accumulation frames, SingleCompensated accumulation. No NRD, ReSTIR or RTXDI. Reference: PathTracer, 8 spp/frame, NEE/MIS, 31 diffuse bounces, no Russian roulette. Common visible-surface mask and linear HDR RGB metrics. Reference noise estimate is one quarter of two equal independent estimates' difference MSE. The scorer reports reference-noise/error and reference-doubling sensitivity; the 5% qualification gate is a practical check, not statistical proof of convergence.

GPU timings: three captures of 128 frames, remove first four records, median each batch then median batches. Report graph, WorldCache pass and nested stages separately. Nested timings must not be added to parent timings. No GPU clock locking; small changes require repeated runs.

Reset and motion captures are **single-frame smoke images**, not accumulated convergence results, and must not be used as equal-quality evidence against the static accumulated image. The baseline was archived before algorithm edits and fully finished before the first updated build/deployment. Its initial launcher did not record end-of-run input hashes or camera metadata; this provenance limitation must remain disclosed. The updated run additionally captures geometry normals for a camera/geometry check.

## Review record

Eight independent read-only agents reviewed hash publication, parent history, backprop energy, consumer filtering, host resources, benchmark methodology, UE mechanism alignment and regressions. Main-thread fixes: separate eviction to eliminate parent-table mutation during resolve; clamp incoming continuation before albedo and apply same clamp to consumer fallback. Narrow rereviews confirmed these fixes and the optional filter wiring. CPU model tests are not GPU concurrency tests.

## Artifacts

All raw EXRs, profiler captures, manifests and intermediate/failed runs live under `build/worldcache-upgrade-20261130/`. Do not overwrite completed runs. `updated-first` is an intermediate version with filtering enabled, not the final default implementation. `updated-final` failed during camera metadata conversion before completing the benchmark. Final reports must identify the exact successful directory and source/binary hashes.
