Independent open synthetic density scenes
=========================================
These are NOT Cornell boxes, Sponza subsets, Emerald Square geometry, or GI scenes.
Only separated closed outward boxes are present. There is no ground, wall, ceiling,
background mesh, or hidden bounds geometry. A wide overview leaves actual ray misses.

CPU prepare (no GPU):
  python -I scripts/simple-density-scenes/prepare.py
  python -I scripts/simple-density-scenes/cpu_qa.py
Explicit viewer launch (coordinate GPU availability first):
  python -I scripts/simple-density-scenes/launch.py
  python -I scripts/simple-density-scenes/launch.py --scale square --count 64
Four static previews plus six motion replays (both scales x time0/2/8, 64 objects):
  python -I scripts/simple-density-scenes/launch.py --smoke

Open the Density render-pass UI. Object count is an integer 1..1024 with 64/256/1024
presets. Settings are pending until Rebuild real Scene is clicked. This calls actual
Mogwai loadScene, replaces scene geometry and HWRT acceleration structures, and resets
time to zero, paused. It is not a raster-only visibility change and uses no scale-zero
meshes. Any attached distance field must be rebuilt after scene replacement.
The viewer uses SceneDebugger FlatShaded with its own primary inline HWRT query
(useVBuffer=false), NOT a claim of SDF/BDF dynamic update support or performance/quality
validation. A separate display-only compute pass traces the same primary opaque ray
and replaces true miss pixels with dark gray, coloring hit objects by material-ID
palette times unchanged FlatShaded face shading. These are display colors, not a
physical lighting result or a BSDF-albedo measurement; no geometry is changed.
It has no GBuffer/Whitted channel-link assumptions. Smoke uses --headless,
a 180-second timeout, ten nonempty-PNG checks and an explicit completion marker;
interactive launch keeps the normal window and unlimited session duration.
Motion smoke reads actual m.scene.stats, m.scene.bounds and clock.time after rendering
with a fixed camera. The launcher requires actual 64 instances/768 triangles,
time0 PNG equal to time8 and time0 different from time2. Full readback and image
comparison evidence is preserved; no field/BDF test is performed. Global20/21 testing
can load the independent .pyscene entries later; their 20000-triangle limit is unchanged.
No production algorithm or default is modified.

Motion is optional at rebuild. It adds native Falcor linear Animation tracks with an
8-second deterministic periodic translation, no rotation or scaling. Motion starts
paused. Play/Pause and reset-time controls are in the same GUI; Falcor's normal time
controls also work. Per-object swept AABBs are strictly separated for ALL times.
Existing object positions, size, IDs, phase, and material do not change with density.
The layout is a fixed-seed shuffled 16x4x16 lattice with bounded center jitter.
Density is the prefix count, not a size change. Every object has 12 triangles:
64=768, 256=3072, 1024=12288, all below the current global field 20000 limit.
No mixed sphere preset was added in this initial simple version.

Reference extents (world units):
Sponza: min (-15.367568,-1.011540,-9.462458), max (14.399265,11.435467,8.843409).
Source is audited actual Falcor world float triangle export:
build/global-bdf-fullscene-viewer-1203/actual-export-r2/world-triangles-f32x4.bin.
Square: min (-115.117638,-4.928025,-115.109108), max (115.017685,108.250664,115.059013).
Source is EmeraldSquare_Day.fbx with sha256
19e44211a976276b10fa68e5c89930f999ae6a729f0a378cee130a594fb3fda8,
matching source-topology-audit-1203 and existing parent@local Assimp world expansion
in build/brixelizer-comparison/emerald-square/cell-0.2/results.json.
Square is source world-space bounds, NOT a complete actual Falcor float export.
The two layouts are identical in normalized reference coordinates, including relative
box size and motion. Scaling is per-axis to match the two different aspect ratios.

Fixed reference bounds are METADATA, not actual geometry or an override of Falcor's
scene bounds. Actual scene AABB varies with prefix and motion. A later controlled
field experiment must explicitly use this metadata for a fixed sampling domain;
this viewer does not silently force a production grid to use it. Box minimum thickness
is about 0.64 (Sponza) / 8.05 (Square); coarse fields can still fail to resolve objects,
and this CPU geometry validation does not promise field-resolution correctness.

Evidence is isolated under build/simple-density-scenes-1203: CPU QA JSON, build.log,
plugin, source snapshot, header/runtime SHA manifest and per-run cwd/log/captures.
Runtime is a junction to an existing compatible runtime, not a copied reference build.
Header ABI drift stops prepare; source/runtime SHA drift stops launch.
GPU screenshots, HWRT miss counts and runtime GUI acceptance must be validated by the
coordinating main session. CPU miss rates in cpu-qa.json are analytic box rays only.
