# Enhanced Sphere Tracing: Emerald Square

Second-scene comparison, measured 2026-11-24 on RTX 5070 using Vulkan. This uses
the same fixed-threshold comparison as [ENHANCED.md](ENHANCED.md): shared GPU-built
R8 distance texture, hardware trilinear sampling, 1920x1080 primary rays,
0.05-voxel hit threshold, 512 evaluations, no cascades or material shading.
Each mode is warmed for 20 rounds and measured for 100 rounds, in a reproducible
random permutation per round. Generation is excluded from trace timestamps.

## Scene input and camera

Asset: `media/ORCA_EmeraldSquare/EmeraldSquare_v4_1/EmeraldSquare_Day.fbx`.
The scene has 281 unique meshes, 2,479 mesh instances, 2,695,054 unique triangles
and 10,046,405 total triangles after instancing. `scene_inputs.py` imports it with
assimp_py 1.2.0, triangulates, recursively multiplies `parent @ local` matrices,
and applies every instance's world transform. Total triangle count is checked
against the supplied asset README. Imported geometry is cached under
`build/sdf-scene-cache/emerald-square/`, keyed by the source file SHA-256 and
import settings. No geometry or texture assets are added to Git.

The fixed camera is a snapshot of the supplied daytime camera, obtained by loading
`scripts/scenes/EmeraldSquare.pyscene` in an existing Falcor Mogwai executable,
disabling camera animation and rendering the initial frame. The benchmark itself
still runs in standalone wgpu. Camera parameters are recorded in every report:

- Position: (-38.370411, 1.460394, 75.721542).
- Target: (-38.369194, 1.460440, 75.711617).
- Up: (-0.000005565, 0.009999895, 0.000045326).
- Focal length 35 mm; frame height 24 mm.

Geometry bounds are approximately (-115.118, -4.928, -115.109) to
(115.018, 108.251, 115.059). No lights, sky, texture alpha or transparency are
evaluated. In particular, leaf cards are complete triangle surfaces.

## Results

Median GPU trace time, milliseconds:

| Longest-axis cells | Ordinary | omega=1.1 | omega=1.2 | omega=1.4 | omega=1.6 | Best time reduction |
|---|---:|---:|---:|---:|---:|---:|
|256|0.120432|0.113696|0.111136|0.112080|0.122352|7.72%|
|512|0.188016|0.175232|0.168832|0.169904|0.179184|10.20%|
|1024|0.234944|0.220416|0.217008|0.219360|0.228160|7.63%|

Omega=1.2 was again the best of the tested parameters. Average evaluations per ray
changed 13.45 -> 12.10, 20.18 -> 17.78, and 23.44 -> 20.93. About 41.3%, 47.5%
and 59.2% of rays fell back respectively, compared with 66–71% in Sponza.
The measured reduction is slightly larger than Sponza's 5–7%, but still modest.

Full GPU field rebuild time (not included in the table):

| Cells | Grid | Cell size, world units | Voxelization ms | JFA ms | Total generation ms |
|---|---|---:|---:|---:|---:|
|256|263 x 133 x 263|0.89909|18.177|8.046|26.862|
|512|519 x 259 x 519|0.44955|18.697|72.031|94.079|
|1024|1027 x 507 x 1027|0.22477|20.158|651.270|693.788|

The 1024 run uses one cell of border padding per side, instead of the default
three, to stay below the backend's approximately 2 GiB storage-buffer binding
limit for each seed/occupancy buffer. Interior cell size is unchanged, and both
ordinary/enhanced modes use the exact same padded grid. This is one grid, not a
cascade. Padding is recorded in the report and specified in the command below.

## Accuracy and validation

The unmodified ordinary trace was bit-identical to its independent control
dispatch in all runs. All fixed-threshold variants completed without reaching
the iteration cap. All 16,384 random triangle-surface samples per grid landed in
occupied voxels; seed validity, R8 encoding and hardware-filter validation passed.
At 256, the exact nearest-seed validation found a maximum error of 0.758 cell;
512 and 1024 had no mismatch in their finite samples. JFA remains approximate.

At 1024, omega=1.2 differed from ordinary tracing in hit/miss at 32 of 2,073,600
pixels (0.00154%). The p95 absolute depth difference on shared hits was 0.0858
world units. Both modes still differ substantially from original triangle geometry:
ordinary median/p95 depth error was 0.458/29.334 world units; omega=1.2 was
0.450/29.288. Thus this is a matched approximate-field speed test, not an
equal-quality replacement for mesh tracing. Thin fences, poles and foliage lose
detail or close gaps during voxelization. Triangle reference and voxel depth
images were visually inspected and show this clearly. The same longest-axis
resolution is much coarser in world units here than in Sponza, so absolute timing
across the two scenes is not an equal-error geometry comparison.

The separate screen-space group again behaved poorly: ordinary/enhanced
iteration-exhaustion fractions were about 38.1%/50.8%, 26.0%/37.2%, and
19.3%/28.5%. These results are recorded but are not considered usable optimizations.

To handle the larger geometry, CPU voxel-tile preparation is vectorized while
preserving the former triangle/y/x descriptor ordering. This affects setup,
not either measured marching loop. CPU preparation/upload submission was about
2.9–3.0 seconds for these runs. Analytic GPU regression validation also passed
all ten cases after the scene/camera generalization.

## Reproduce

```powershell
.\.venv-sdf\Scripts\python.exe -m pip install -r scripts/sdf-benchmark/requirements.txt
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene emerald-square --resolution 256
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene emerald-square --resolution 512
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --scene emerald-square --resolution 1024 --padding-cells 1
```

Reports and images: `build/sdf-enhanced-comparison/emerald-square/<resolution>/`.
Scene attribution: NVIDIA Emerald Square by Nicholas Hull, modified by Kate
Anderson; [ORCA asset page](https://developer.nvidia.com/orca/nvidia-emerald-square),
CC BY-NC-SA 3.0. See the supplied asset LICENSE.txt and README.txt.
