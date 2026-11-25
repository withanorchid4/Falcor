# SDF and voxel traversal experiments

The native Falcor camera-ray pass is available separately; see
[RayTraversalExperiment](../falcor-traversal/README.md). It is disabled by default.

The four voxel traversal peers now use `benchmark_traversal.py --scheme`:
`dda`, `hdda`, `hdda-packed`, and `fast-hdda`. Select one, any subset, or `all`;
only requested traversal structures/pipelines are prepared. Add `--with-sdf`
to include SDF controls. See [independent traversal schemes](TRAVERSAL.md).
Historical `compare_enhanced.py --include-*` commands below remain supported.
Add `--roma both` for the paper-based ROMA reproduction with snap on/off;
see [ROMA implementation and switches](ROMA.md) and
[ROMA experiment report](../../实验报告/1125.ROMA接入实验报告.md).
The post-refactor two-scene performance and pixel regression results are in
[遍历方案整理回归实验报告](../../实验报告/1125.遍历方案整理回归实验报告.md).

Current experiments classify grids by world-space cell size (0.2, 0.4, 0.8, 1.6),
with full scene AABB coverage. Use `--cell-size`; the default is 0.2. Explicit
`--resolution` remains supported only to reproduce the historical tables below.
The updated two-scene measurements are in
[实验报告](../../实验报告/SDF光线追踪实验报告.md).

The DDA baseline directly reuses the same GPU voxelization and occupancy buffer:

```powershell
# DDA only: no distance texture, seed buffers or JFA passes.
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene sponza --cell-size 0.2 --dda-only
# Paired comparison: ordinary SDF, enhanced SDF (omega=1.2), and DDA.
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene emerald-square --cell-size 0.2 --include-dda
# Independent ray/voxel-box correctness checks, including axis-parallel rays.
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py
```

DDA returns entry into the first occupied voxel box. It does not interpolate SDF
values or perform voxel-local surface solving. The shader follows the tied-axis
stepping in Falcor's `Source/Falcor/Scene/SDFs/SparseBrickSet/SDFSBS.slang`, with
explicit zero-direction handling. Voxel centers/sizes and the full scene coverage
are shared with SDF. Unlike SDF's 512 evaluation cap, the DDA traversal bound is
`NX+NY+NZ+3`, enough to cross the grid without an artificial 512-cell cutoff.
There is no hierarchy or empty-space skipping. DDA-only results go to
`build/dda-only/`; joint comparisons go to `build/dda-comparison/`.
See [DDA实验报告](../../实验报告/DDA光线步进实验报告.md) for measured results.

For GPU voxelization + JFA generation and separate generation/tracing timings,
see [JFA.md](JFA.md). The original CPU-generated baseline below remains available
using `--generator cpu` (the default).
The current JFA trace profile matches Godot's R8 encoding, hardware trilinear
sampling and distance-sized steps, without cascades: see [GODOT.md](GODOT.md).
For the 2014 Enhanced Sphere Tracing paired comparison, see [ENHANCED.md](ENHANCED.md).

This standalone experiment lives in the RayTracing checkout and loads the same
`media/Sponza/Sponza.gltf`, camera position, target, and vertical FOV as
`scripts/scenes/Sponza.pyscene`. It uses wgpu compute on the RTX 5070, not a Falcor
RenderPass. It does not invoke hardware ray traversal or use over-relaxation.

## Run (PowerShell, repository root)

```powershell
python -m venv .venv-sdf
.\.venv-sdf\Scripts\python.exe -m pip install -r scripts/sdf-benchmark/requirements.txt
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark.py --resolution 512 --width 1280 --height 720 --frames 100
```

`--resolution` is the cell count along the longest mesh axis. Other axes use the
same cell size; three padding cells are added on each side. The script selects
the RTX 5070 and records the actual graphics backend in its report.

Outputs go to `build/sdf-benchmark/<resolution>/`: `report.json`, `depth.png`,
`reference.png`, `steps.png`, raw per-pixel results, and cached grid data.
Rerunning a resolution replaces its images/report. Grid caches are checked
against a hash of world-space vertices and indices and the grid parameters.

## Representation and accuracy

The mesh contains open surfaces. Instead of assigning an unreliable inside/outside
sign to the architecture, Open3D computes unsigned nearest-triangle distances,
then the baker subtracts `sqrt(3) * cell_size`. The result is a two-sided shell
field, negative within that thickness of the original triangle surfaces. This
changes geometry: surfaces grow, small gaps close, and thin details merge.
It is not a solid interior/exterior SDF of the original Sponza.

Each voxel corner stores one float32. A compute invocation generates one camera
ray, intersects the grid AABB, trilinearly interpolates the field, and sphere
traces up to 512 steps. Step length is `distance / sqrt(3)`: interpolation of a
1-Lipschitz sampled field has gradient bounded by sqrt(3), so this is a conservative
step, not an enhanced/over-relaxed step. The hit threshold is `0.05 * cell_size`.
No BVH, sparse bricks, spatial pruning, or texture filtering hardware is used
during GPU tracing. The baking/reference CPU ray scene does use Open3D acceleration.

An independent CPU triangle ray cast produces reference depth for the same camera
rays. Reports include depth errors over pixels where both representations hit,
hit/miss disagreement over all pixels, iteration counts, and iteration exhaustion.
Reference and SDF both ignore texture alpha. Materials, normal maps, shadows,
secondary rays, GI, shading, presentation, and SDF generation are excluded from
the GPU timing. These results are not full-frame rendering times or equal-quality
comparisons against DXR rendering of the original scene.

## Timing

20 warmup dispatches precede the measured frames. GPU timestamp queries surround
only the compute pass; readback, Python overhead, baking, and CPU reference queries
are outside the interval. Each frame is submitted and read back separately.
The report retains all samples, median and p95, device, backend, resolution,
and grid memory. `bake_or_cache_load_seconds` means baking on a first run and
loading the cached field on a repeated run.

Initial measurements on 2026-11-24, RTX 5070, Vulkan, 1280x720:

| Longest-axis cells | Actual grid | Field MiB | Median GPU ms | Average steps | Median depth error (world units) |
|---|---|---:|---:|---:|---:|
|128|135 x 61 x 86|2.70|0.123|24.12|1.221|
|256|263 x 115 x 165|19.04|0.144|27.65|0.471|
|512|519 x 222 x 322|141.53|0.168|30.32|0.222|

The 128 run measured 60 frames; 256 and 512 measured 100. All three had no
iteration exhaustion. Increasing resolution also decreases shell thickness, so
these rows compare different geometric approximations, not only memory sizes.

An additional 1920x1080 run with 1024 longest-axis cells (1031 x 436 x 637)
used 1092.31 MiB, measured 0.448 ms median / 0.450 ms p95, averaged 32.71
steps, and had zero iteration exhaustion over 100 measured frames after 20 warmups.
First-time CPU baking took 42.42 s. Shell half-width was 0.05035 world units;
median depth error was 0.10456 and p95 error was 0.94060 world units. Hit/miss
disagreement was 0.0660%. Results are in `build/sdf-benchmark/1024/report.json`.

## References

- [Hart, Sphere Tracing (1996)](https://doi.org/10.1007/s003710050084)
- [Open3D distance queries](https://www.open3d.org/docs/release/tutorial/geometry/distance_queries.html)
- [wgpu-py GPUDevice](https://wgpu-py.readthedocs.io/en/stable/generated/wgpu.GPUDevice.html)

The tracer is an original basic implementation; no enhanced sphere-tracing source
was copied. The existing Sponza asset license remains in `media/Sponza/`.


## HDDA comparison

`compare_enhanced.py --include-hdda` compares ordinary SDF, omega-1.2 SDF,
original DDA and HDDA on the same GPU voxelization. The HDDA traversal adapts
[NanoVDB HDDA](https://github.com/AcademySoftwareFoundation/openvdb/blob/master/nanovdb/nanovdb/math/HDDA.h)
to a GPU-built dense OR hierarchy with 2/4/8/16/32/64-cell nodes; it does not
use the NanoVDB sparse tree layout. Add `--dda-only` to skip the SDF/JFA build.
Outputs go to `build/hdda-comparison/` or `build/hdda-only/`, respectively.

```powershell
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene emerald-square --cell-size 0.2 --include-hdda
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --hdda
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --absolute-times
```

The timed DDA retains its incremental boundary updates. An untimed DDA using
absolute boundary times checks HDDA hit/depth identity; rare tangent-edge
differences versus the original DDA are also recorded. Synthetic validation
uses independent occupied-box intersections and CPU hierarchy reductions.
See [the experiment report](../../实验报告/HDDA光线步进实验报告.md) for all eight runs,
construction costs, memory and numerical limitations.


## Godot-style block-packed HDDA

`--include-packed-hdda` adds a fifth timed mode alongside the original HDDA.
The GPU repacks the same voxelizer output into two uint32 words per 4x4x4 block;
leaf traversal caches those words locally. Upper occupancy is bit-packed. The
compact traversal uses 64/8/4/1-cell nodes. `--packed-full-levels` retains the
original 64/32/16/8/4/2/1 skip topology as a comparison, including cached 2-cell
occupancy tests. Both retain float precision and the same voxel-box geometry.

```powershell
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene emerald-square --cell-size 0.2 --include-packed-hdda
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene emerald-square --cell-size 0.2 --packed-full-levels
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --packed-hdda
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --packed-full-levels --grid-size 17 3 5
```

Results use `build/hdda-packed-comparison/`, with the full-level variant in its
`full-levels/` subdirectory. Add `--dda-only` to omit JFA and SDF; its output uses
`build/hdda-packed-only/`. The benchmark retains both old and new structures,
so reported per-tracer storage is not process peak GPU memory. The packed
variant follows the storage/cache ideas of Godot HDDAGI commit da1410fa; it
uses 1-bit upper occupancy instead of r8ui and does not use fixed-point rays,
camera cascades or temporal hit caching.

See [the packed-layout report](../../实验报告/HDDA块打包优化实验报告.md) for the 16
runs, memory savings and mixed performance results.


## Once Human-style FastHDDA flow

`--include-fast-hdda` adds a sixth mode on the exact same block-packed GPU
occupancy buffer. All hierarchy levels share boundary stepping and retain
per-level exit times. This is a flow adaptation of the GDC 2025 Once Human
slides 123/128, with the existing 64/8/4/1 topology and robust float boundaries;
it is not an exact reproduction of the slide epsilon or hierarchy layout.
Level-dependent packed occupancy queries are still present.

```powershell
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene emerald-square --cell-size 0.2 --include-fast-hdda
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --fast-hdda --grid-size 17 3 5
```

Outputs use `build/fast-hdda-comparison/`; add `--dda-only` to omit SDF/JFA and
write to `build/fast-hdda-only/`. FastHDDA cannot be combined with
`--packed-full-levels`. The first port is slower than the packed baseline in
all eight runs, despite identical hit/depth results and mean iteration counts.
See [the FastHDDA report](../../实验报告/FastHDDA接入实验报告.md).
