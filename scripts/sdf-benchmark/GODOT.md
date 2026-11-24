# Single-grid Godot-style SDF marching

The JFA generator now defaults to `--tracer godot`. There is one scene-covering
grid, with no cascades. The original profile remains available with
`--tracer conservative` and has separate output directories.

## Matched behavior

Based on the Godot 4.5 SDFGI probe ray loop and preprocessing store stage:

- [Probe marching](https://github.com/godotengine/godot/blob/4.5/servers/rendering/renderer_rd/shaders/environment/sdfgi_integrate.glsl)
- [Field encoding](https://github.com/godotengine/godot/blob/4.5/servers/rendering/renderer_rd/shaders/environment/sdfgi_preprocess.glsl)

The GPU-generated distance field uses R8_UNORM: occupied cells encode 0, other
cells encode `clamp(1 + distance_to_nearest_occupied_center, 0, 255)`, rounded to a
byte. Tracing samples a real 3D texture with a linear min/mag sampler, clamp-to-edge,
LOD 0, and hardware trilinear interpolation. Texture coordinates include the
half-texel offset because this voxelizer defines integer grid positions as cell
centers: `uvw = (grid_position + 0.5) / grid_dimensions`.

The marching loop decodes `distance_cells = sample * 255 - 1`, considers
`distance_cells < 0.05` a hit, and advances by `distance_cells * cell_size` in
world space. There is no `1/sqrt(3)` step multiplier, over-relaxation, or rollback.
The old half-voxel-diagonal distance subtraction is not used in this profile.

This wgpu implementation writes packed R8 bytes into a padded buffer on GPU,
then copies them into the R8 3D texture. The GPU copy and resource transition
are included in total generation timing and separately reported. No field data
travels through the CPU during generation. The trace field uses one byte per
voxel, rather than the earlier four-byte float32 buffer.

## Run

```powershell
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark.py --generator jfa --tracer godot --resolution 512 --width 1920 --height 1080 --frames 100 --generation-repeats 10
```

Outputs go to `build/sdf-jfa-godot-benchmark/<resolution>/`. The same command
without `--tracer godot` also selects this profile for JFA. CPU distance-query
generation retains its original conservative trace profile.

## Measurements, 2026-11-24

RTX 5070, Vulkan, fixed Sponza camera, 1920x1080 primary rays. Generation: 3 warmups,
10 measured full rebuilds. Tracing: 20 warmups, 100 measured dispatches. Times are
GPU timestamp medians; CPU setup/upload, compilation and validation are excluded.

| Longest-axis cells | Old trace ms | New trace ms | New mean steps | New field MiB | New full generation ms |
|---|---:|---:|---:|---:|---:|
|128|0.283|0.0858|9.82|0.68|1.192|
|256|0.314|0.0995|11.16|4.76|5.145|
|512|0.362|0.1191|12.81|35.38|39.933|
|1024|0.461|0.1542|14.37|273.08|354.448|

The measured trace speedup is approximately 3x. This is the combined effect of
hardware filtering, smaller field storage, larger steps, and changed encoding/
surface thickness. It is not an isolated measurement of any one optimization.
Generation is still dominated by full-resolution JFA and is largely unaffected.

## Verification and remaining differences

- All four grid sizes passed occupancy/seed checks and 16,384 triangle-surface
  coverage samples as in the original JFA benchmark.
- 4,096 R8 texels per grid matched independently computed CPU encoding.
- 512 hardware-filtered positions per grid were compared with CPU trilinear
  interpolation of the actual texture bytes. The validation requires error below
  0.1 encoded cell; measured maxima were about 0.01–0.02 cell.
- All camera rays completed without reaching the 512-step cap.
- At 1024, median depth error versus original triangle geometry was 0.0270 world
  units; p95 was 0.2354, and hit/miss disagreement was 0.0246%.
- Depth images were visually inspected. Voxel stair-stepping and geometric
  approximations remain; reduced median depth bias is partly due to the changed
  field encoding and does not establish exact mesh intersection or safer steps.

Only the sampling/encoding/step/hit-threshold behavior is aligned. This remains
an original standalone compute implementation using full-resolution JFA and
compute triangle-box voxelization, not Godot's renderer. No cascade, scrolling,
probe integration, probe-origin bias, materials, alpha cutouts, or GI is used.
Camera primary rays are retained so the prior benchmark is comparable. We also
retain a 512-step diagnostic safety cap that the inspected Godot probe loop does
not have. Approximate JFA plus direct distance steps has no strict no-overshoot
guarantee; the measured error statistics are finite-sample observations.
