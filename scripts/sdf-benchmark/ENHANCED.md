# Enhanced Sphere Tracing (2014): Sponza comparison

The same harness also supports the ORCA plaza scene with `--scene emerald-square`.
See [EMERALD.md](EMERALD.md) for geometry import, camera and measurements.

Original implementation of the over-relaxation + fallback technique in Section
3.1 / Listing 2 of [Keinert et al., Enhanced Sphere Tracing, STAG 2014](https://kev.town/raymarching/media/enhanced_sphere_tracing.pdf).
This is an experiment; it does not change the default Godot-style benchmark.

## Method

One Sponza GPU voxelization/JFA build produces a shared R8_UNORM texture. Every
variant uses that exact texture, hardware trilinear filtering, the same camera,
1920x1080 pixel-center rays, one grid, and a 512-evaluation cap. There are no
cascades or secondary rays. Marching is evaluated in world units after decoding
the field's voxel-unit distances.

The main comparison keeps the existing signed hit threshold of 0.05 voxel and
tests omega=1.1, 1.2, 1.4 and 1.6 against the unmodified Godot-style shader.
It isolates over-relaxation, rather than changing accuracy at the same time:

- Attempt `step = signed_radius * omega`.
- If the consecutive unbounding spheres do not overlap
  (`abs(current_radius) + previous_radius < previous_step`), use Listing 2's
  `step -= omega * step` correction and set omega=1 for the rest of this ray.
- Rejected samples cannot become hits; continue from the corrected location.

The stored fallback flag is one bit per output ray. A fallback can happen at
most once because omega stays 1 thereafter. The mean evaluation count includes
rejected samples. Sample generation is shader code adaptation, not copied paper
source. The camera begins outside the surface; interior-origin sign handling is
not part of this primary-ray experiment.

A second group adds the paper's screen-space candidate/termination metric, with
omega=1 and 1.2 as matched controls. The half-pixel radius at unit distance is
`tan(vertical_fov/2)/height = (12/18)/1080`. Candidate selection uses the smallest
`abs(radius)/t`, with `forceHit=false`. At t=0 a small denominator clamp avoids
division by zero. This group retains the same boundary and iteration guards.
Convex-object optimization, secondary-ray dynamic epsilon, and discontinuity
postprocessing are not applicable to the tested primary-ray setup and are not
included. This is not a reproduction of all paper techniques or paper scenes.

## Timing controls

All variants are compiled and warmed 20 times, then measured 100 times. Each
round dispatches the modes in a reproducible random order, with a GPU timestamp
pair around every pass. Shader compilation, distance-field generation, result
readback and reference queries are excluded. The baseline output is checked
against a separate dispatch of the original shader, with bit-identical depth,
iteration count and hit mask. Output is still one vec4 per pixel for all modes.

## Results: fixed 0.05-voxel threshold

RTX 5070, Vulkan, 2026-11-24. Times are median GPU milliseconds.

| Longest-axis cells | Original | omega=1.1 | omega=1.2 | omega=1.4 | omega=1.6 | Best time reduction |
|---|---:|---:|---:|---:|---:|---:|
|256|0.098112|0.093232|0.092832|0.099504|0.107248|5.38%|
|512|0.117648|0.111728|0.111152|0.114976|0.123696|5.52%|
|1024|0.157008|0.148784|0.146544|0.151824|0.159360|6.66%|

Omega=1.2 was best among the tested settings at all three resolutions. Average
evaluations changed 11.16 -> 10.38, 12.81 -> 11.80, and 14.37 -> 13.19 respectively.
About 66–71% of rays fell back at omega=1.2; about 100% did at omega=1.6. This
explains why increasing the multiplier does not keep reducing work: the extra
failed samples, corrections and control flow can offset early larger steps.

All fixed-threshold modes completed without exhausting the iteration cap. At
omega=1.2 the hit mask differed from the control at 3 / 1 / 2 of 2,073,600 pixels.
Depth locations are not bit-identical: p95 absolute differences on shared hits
were 0.03665 / 0.01991 / 0.00971 world units. Approximately 0.088% / 0.076% / 0.054%
of shared hits differed by more than one cell. Hit-mask agreement alone does not
prove that the first surface is identical, nor that oversteps cannot happen.

## Screen-space group: not suitable for this field as configured

| Cells | omega=1 ms | omega=1.2 ms | Exhausted rays, omega=1 / 1.2 |
|---|---:|---:|---:|
|256|0.610|0.895|7.65% / 13.85%|
|512|0.768|1.026|12.41% / 18.24%|
|1024|0.795|1.072|10.62% / 16.53%|

This group must not be interpreted as a useful performance optimization: many
rays fail the criterion and the hit masks change substantially. Our interpolated,
quantized JFA field does not satisfy a proven conservative signed-distance-bound
assumption. The screen-space stopping condition can also demand a much smaller
residual than the old 0.05-voxel threshold. Inference: these properties can cause
convergence difficulties when the signed marching update crosses/oscillates near
the surface. The exact contribution of quantization, interpolation and JFA error
has not been isolated; this is not evidence that the paper's method generally
fails. It is intentionally kept separate from the main fixed-threshold result.

## Validation and reproduction

```powershell
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/compare_enhanced.py --resolution 512
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_enhanced.py
```

Comparison reports and depth/hit-difference images are saved under
`build/sdf-enhanced-comparison/<resolution>/`. All per-round timestamp samples,
step counts, fallback fraction, exhaustion, mesh-reference errors and control
differences are recorded in `comparison.json`. The original occupancy/seed/R8
generation checks also run before tracing. Images were visually inspected.

The independent analytic-sphere GPU test replaces texture sampling with an exact
sphere SDF and dispatches the same enhanced loop for 10 cases: omega=1.0, 1.1,
1.2, 1.4 and 1.6, each under fixed and screen-space criteria, 20,736 rays each.
All cases passed: every exact sphere intersection was found, returned hits were
within the selected residual tolerance, no accepted hit penetrated the sphere
beyond floating-point tolerance, and no ray exhausted its iteration budget.
This verifies the loop on the tested analytic geometry, not on arbitrary fields.
Results: `build/sdf-enhanced-comparison/analytic-validation.json`.

Python compilation and Git whitespace checks passed. No commits are made by
these benchmark scripts.
