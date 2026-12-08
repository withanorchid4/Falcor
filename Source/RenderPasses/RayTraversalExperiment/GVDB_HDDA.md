# GVDB HDDA port

Current mode name: `gvdb-hdda` (UI: `GVDB HDDA`); `hdda` remains an input alias.
The separate `gvdb-source` mode uses a different 8³ topology adapter.

Upstream: NVIDIA/gvdb-voxels commit `8fa911ffbfd22c088cd5f003742b209bec83fb0c`.
Sources: `source/gvdb_library/kernels/cuda_gvdb_dda.cuh` (HDDAState) and
`cuda_gvdb_raycast.cuh` (rayCast and raySurfaceVoxelBrick). Apache-2.0;
see LICENSE-GVDB.txt. Upstream checkout/snapshots: build/gvdb-upstream and build/gvdb-port.

The existing `hdda` mode now uses GVDB's Prepare/Next/Step state, incremental
side times, per-level node origin/exit short stack, epsilon entry and re-Prepare
on ascent. The old absolute-time/XOR implementation is archived in
build/gvdb-port/HDDA-before.slang for this run.

Topology adapter: the existing binary OR hierarchy represents implicit nodes.
A node contains 2x2x2 children; the virtual root contains ceil(dims / 2^LEVELS)
children. Stored child IDs are replaced by aligned origins. At the bottom, an independent raySurfaceVoxelBrick-style loop uses PrepareLeaf,
retaining the parent DDA before Step. Occupancy bitset loads replace texture atlas/threshold sampling and the voxel
AABB entry is returned, corresponding to raySurfaceVoxelBrick. Volume integration,
transfer functions, smooth isosurfaces, normals, OptiX, and GVDB allocation are
outside this binary first-hit pass. No claim of porting the entire GVDB SDK.

Necessary differences from upstream:
- Index coordinates have voxel corners at integers (Falcor centers at LO).
  Direction is unchanged and returned t is multiplied by CELL. Thus default
  epsilon 0.001 is in index-ray parameter units.
- Prepare and PrepareLeaf select the entered child at exact negative boundaries.
  Local coordinate exits also trigger ascent when epsilon is lost at large t.
- Parallel directions explicitly disable their DDA axis; upstream arithmetic
  can form 0*infinity. All-three-equal Next falls back to z; upstream mask is zero.
- Stack bounds are checked before access, and valid child coordinates use <res.
- Dynamic visit budget replaces upstream fixed 256 iterations; exhaustion is
  reported in the existing output flag. Negative-only/outward rays are clipped.
- No scene depth buffer: this pass has no depth input. Color/normal callbacks
  are replaced by the existing (distance, visits, hit, flags) contract.

The upstream epsilon policy is preserved deliberately. It can skip intersections
shorter than the bias or change grazing-ray hits. This mode is therefore a GVDB
traversal experiment, not the old no-epsilon exact-occupancy baseline. Changing
epsilon or tie behavior later requires a separate documented experiment.

Validation:
1. Build isolated runtime with build_plugin.py --reference-root <compatible-build>
   --output build/gvdb-port (reference is read-only).
2. python scripts/falcor-traversal/validate_gvdb_hdda.py prepare
3. build/gvdb-port/runtime/Mogwai.exe --headless --enable-debug-layer --script
   <absolute-path>/scripts/falcor-traversal/gvdb_hdda_qa.py
4. python scripts/falcor-traversal/validate_gvdb_hdda.py score

Synthetic fixtures exercise the actual HDDA.slang and actual GPU reduceBinary,
20 grid/pattern combinations, 538 rays each, non-power-of-two dimensions through
129, CELL 1/.2/.17/.4/.04 and shifted LO. The independent double box oracle
reports differences rather than treating DDA as truth. Results remain under
build/gvdb-port/qa. No performance claim is made. Packed shaders are untouched.

World-to-index float rounding can move a parallel ray onto the excluded maximum
face. This is a separate precision limitation from epsilon. Voxel AABB tests
retain upstream closed-contact behavior; the independent positive-length world
box oracle therefore measures a different boundary contract.
## Final validation and review (2026-11-30)

Final HDDA SHA256: 3E9F43367E53B8F8C48A2624A15E676F76443797A79042AAFC5375C061FC4E6C.
Release plugin built successfully in the isolated runtime. Actual D3D12 debug-layer
synthetic execution: 21 fixtures / 10,764 rays, including large-t ascent regression
(expected world t=100128), negative directions, parallel axes, ties and zero ray.
CPU documented-port reference: hit/flags identical, hit t tolerance 1e-4 passed.
The CPU reference includes the documented safety fixes; it is not unmodified CUDA.

Independent double world-box oracle reports 18 hit differences. The report retains
full rays/intervals and a second float-index-space oracle; differences include
world-to-index boundary rounding and epsilon/contact semantics. These remain known
limitations, not a claim of strict geometry equivalence. See build/gvdb-port/qa/oracle.json
for fixture/output/source/DLL hashes, per-ray differences and gate results.

Four actual-scene smoke cases (Sponza and Emerald Square, CELL .2/.4, 321x179)
completed with finite output, zero exhaustion and zero hit differences against
absolute DDA. This is a smoke test, not a speed or full-resolution quality result.
Sponza .4 packed output repeated bit-identically (57,459 pixels). PackedHDDA,
PackedHDDA_Legacy and BuildGodot source hashes match pre-port snapshots.

Eight newly started agents reviewed source fidelity, short stack, numerical behavior,
boundaries, testing, scope isolation, host integration and independent overall design.
Issues fixed before final re-review: independent PrepareLeaf/retained parent DDA,
large-t coordinate-exit ascent, explicit stack bound guard, scene prerequisite check,
complete-fixture/CPU-reference correctness gates and per-ray geometry disclosure.
No commit or push was performed.
