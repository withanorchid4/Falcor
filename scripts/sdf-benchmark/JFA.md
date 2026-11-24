# Sponza GPU voxelization + JFA experiment

The current JFA default uses Godot-style R8 hardware filtering and distance-sized
steps. See [GODOT.md](GODOT.md) for current results. The float32 conservative
baseline documented below is selected explicitly with `--tracer conservative`.

Implemented and measured 2026-11-24 on RTX 5070, driver 621.01, Vulkan through
wgpu. Loads the existing Sponza glTF, 262,267 triangles, and the same camera as
`Sponza.pyscene`. This is a standalone compute experiment in this checkout.

## Run

From the repository root, after installing requirements as described in README:

```powershell
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark.py --generator jfa --tracer conservative --resolution 512 --width 1920 --height 1080 --frames 100 --generation-repeats 10
```

Outputs are in `build/sdf-jfa-benchmark/<resolution>/report.json`, `depth.png`,
`reference.png`, `steps.png`, and `pixels.npy`. Repeated runs at a given grid
resolution overwrite that resolution's report. Raw GPU timing samples are saved.

## Generation

1. CPU loads glTF world-space triangles, transforms coordinates into grid space,
   and prepares per-triangle 8x8 projected tile descriptors. This does not compute
   occupancy or distances. Triangle/descriptor uploads are a one-time setup cost.
2. GPU clears the occupancy buffer.
3. GPU processes tiles on each triangle's dominant projection axis. It determines
   candidate depths and tests triangle/voxel overlap with separating axes (box
   axes, triangle normal, edge/axis cross products). Occupied cells are marked
   atomically. This is conservative surface voxelization, without solid filling.
4. Occupied cells become seeds storing their linear cell index; others are invalid.
5. Full-resolution 3D JFA propagates seed indices using a 3x3x3 neighborhood, with
   decreasing power-of-two strides and a final additional step-1 pass (JFA+1).
6. GPU converts nearest seed coordinates to a float32 scalar field:
   `(distance_to_seed_center - sqrt(3)/2) * cell_size`.
   This approximates occupied-cell support. It is a voxel-surface field, not
   an inside/outside SDF of the original architecture. Empty scenes are unsupported.

`generate.wgsl` contains voxelization/JFA; `gpu_generate.py` dispatches and measures
them. No Open3D nearest-triangle query contributes to JFA generation. Open3D is
used only for independent triangle depth and nearest occupied-center validation.

## Differences from Godot

The broad pipeline follows Godot SDFGI's GPU voxelization/seed propagation idea:
[Godot 4.5 preprocessing](https://github.com/godotengine/godot/blob/4.5/servers/rendering/renderer_rd/shaders/environment/sdfgi_preprocess.glsl).
The implementation is original, not copied Godot source. Godot rasterizes geometry,
uses half-resolution propagation plus upsampling/refinement, R8 distance storage,
and camera-centered cascades with scrolling/reuse. This baseline uses compute
triangle-box tests, full-resolution JFA, float32 storage, one scene-covering grid,
and full rebuilds. Its timings are not measurements of Godot SDFGI.

## Timing results

All tracing runs use 1920x1080, one primary ray/pixel, fixed camera, basic sphere
tracing, 512 maximum iterations, and the same trace shader as the CPU baseline.
There is no hardware BVH traversal. Generation uses 3 warmups + 10 measured full
rebuilds; tracing uses 20 warmups + 100 measured dispatches. Values below are GPU
timestamp medians, in milliseconds.

| Longest-axis cells | Actual grid | Voxelization | JFA | Total generation | Tracing |
|---|---|---:|---:|---:|---:|
|128|135 x 61 x 86|0.513|0.517|1.148|0.283|
|256|263 x 115 x 165|0.559|4.245|5.058|0.314|
|512|519 x 222 x 322|0.755|37.366|39.721|0.362|
|1024|1031 x 436 x 637|1.637|340.053|353.234|0.461|

Total generation includes clear, voxelization, seed initialization, all JFA passes,
field conversion, and inter-pass GPU gaps. Summing individual medians need not
equal the median total. These measurements exclude Python setup, shader/pipeline
creation, model uploads, diagnostic readback/validation, and output file I/O.
Warm generation submit-to-timing-readback CPU wall medians are also in the reports.

CPU tile preparation/buffer creation/upload submission took 1.71–1.84 s per run;
pipeline creation took 0.10–0.13 s (cache state affects this, and additional first
submission compilation/synchronization can occur). These are one-time costs for
the loaded geometry; repeated GPU rebuilds reuse the uploaded geometry/descriptors.
They must not be interpreted as an end-to-end dynamic mesh update benchmark.

Field storage is 2.70 / 19.04 / 141.53 / 1092.31 MiB respectively. Occupancy, two
seed buffers and final field together require four times that, plus geometry,
tile descriptors and pixel output. The 1024 grid uses about 4.27 GiB for those
four grid buffers, before the other resources.

## Verification and accuracy

For every measured grid:

- All 16,384 randomly selected triangle surface samples landed in occupied cells.
- No output voxel had an invalid nearest seed; all seeds referred to occupied cells,
  and occupied cells retained themselves as seeds.
- An independent exact nearest occupied-center query checked 4,096 random cells.
  The 128/256/512 grids had 1/1/2 mismatches greater than 0.01 cell, with maximum
  distance excess 0.446/0.362/0.247 cells. The 1024 sample had no mismatch. This
  finite sample is not a proof of exactness.
- All camera rays completed without iteration exhaustion.
- GPU depth and step images were inspected against CPU original-triangle depth.

Median original-triangle depth errors were 0.592 / 0.244 / 0.116 / 0.0508 world
units respectively. At 1024, p95 error was 0.486 world units. Voxelization expands
surfaces, and interpolation/approximate JFA affect hit locations. Smaller errors
than the earlier CPU shell baseline partly reflect a different surface thickness;
these are not equal-geometry comparisons.

Material shading, alpha cutouts, shadows, secondary rays, probes and GI are omitted.
The step factor `1/sqrt(3)` is conservative for ideal 1-Lipschitz sampled fields;
approximate JFA does not give a strict safe-step guarantee. This baseline measures
generation and primary-ray costs rather than production-quality GI or exact mesh
ray tracing. At these settings, full-grid JFA propagation is the generation bottleneck.
