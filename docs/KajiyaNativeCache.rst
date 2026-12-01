Kajiya native irradiance cache
==============================

Provenance and scope
--------------------

The source of truth is Embark Studios kajiya, commit
``9fdec0f074f9f822d395f9cfd041b58749e32303``.  The reference checkout in
``build/kajiya-reference-9fdec0f`` is read-only and is not a build dependency.
The port uses its MIT license; ``external/kajiya/LICENSE-MIT`` is deployed as
``Kajiya-License-MIT.txt``. No Messiah source is copied into this integration.

Select ``render_graph_CacheNativeComparison(backend='kajiya')`` in
``scripts/CacheNativeComparison.py``. Kajiya requires commonCacheGather=true,
gatherDiffuse=true, gatherSpecular=false, and is mutually exclusive with SHaRC.
The existing worldCache property is a host umbrella only; the Lumen shader,
programs, resource updates, resolve and UI are strictly excluded for Kajiya.
It has its own resources, update frame index, scroll state and programs.
No common path bank is used. WC/SHaRC source files and historical results are
not modified.

Native stages
-------------

The clipmap has 12 cascades of 32 cubed cells, base diameter .02 world units,
and a 65536-entry pool. Camera movement computes floor-based integer origins
and scrolls between two grid buffers without resetting history. Each update
ages rank lifetimes (three ranks, four updates per rank), applies the voted
reposition proposal, scans occupancy and compacts active entry indices. A
stable block prefix scan replaces the engine-specific scan dispatcher, not
the active-entry semantics.

For active entries, cold aux state is reset, 16 accessibility segments are
traced, four old samples are ray-revalidated, four fresh samples are traced,
and 16 octahedral-bin reservoirs are summed into RGB L1 SH with .25 new-history
weight. The native checkerboard sample schedule, Jenkins RNG, R2 offsets,
11/10/11-bit unnormalized packed normals, half-float M/W, M=30 clamp, old
packed-probe aux plane and self-lighting limiter are retained.

Accessibility is ENABLED in the official pin: ``ircache.rs`` lines 396-414
schedule ``trace_accessibility.rgen.hlsl``; its active body multiplies M by
.8 when the segment is occluded. The direction is the non-unit old-minus-new
origin vector and segment t is [.001,.999], not a normalized distance ray.

Falcor keeps scroll, aging, scan, compaction, reset, accessibility, validation,
fresh tracing, summation and consumption in sequential dispatch order.
``ParameterBlock::prepareResource()`` automatically inserts per-resource UAV
ordering at each Compute/RT dispatch, so no explicit blanket barriers are needed.
This serializes the official render graph's write_no_sync opportunities;
it does NOT copy/snapshot aux data. Precise recursive queries intentionally
read live reservoirs while other invocations may update them, preserving the
original asynchronous intra-dispatch assumptions rather than substituting a
different previous-frame estimator. Query publication follows the native
OCCUPIED/JUST_ALLOCATED scheme; newly allocated cells return a miss until the
next lifecycle update.

Known platform difference: the available Falcor API has no indirect RT dispatch.
The three RT stages dispatch fixed capacity and reject inactive lanes in-shader;
there is no CPU active-count readback or invented indirect RT API.

Queries and the Falcor bridge
-----------------------------

The common FG passes the actual primary A position to the B query. B uses
rank 1. The recurrent cache trace uses one hit and queries rank+1 with the
original probe position as origin. These are live allocate/keepalive/voting
queries, including recursive hits. Just-scrolled cells postpone indirect
allocations for one frame. No unproven rank-0 screen seeding is added.

With ``update=false``, the explicitly bound ``gKjMutationEnabled`` disables
all query allocation, allocation publication, lifetime revival, votes and
reposition proposals. Existing ready cells remain readable and query/hit
statistics remain observational. Camera clipmap scrolling still runs while
paused: translation can release off-grid entries, whereas rotation without
translation must leave allocated entry counts unchanged. An explicit reset
still clears the cache while paused.

Direct-light sampling in a cache trace replays solely from the saved sample
payload: a Jenkins hash is split into two 16-bit pixel coordinates and a
separately salted hash supplies Falcor's sample-number argument. Both Falcor
uniform generators interleave the pixel coordinates, so passing an unsplit
32-bit payload coordinate is avoided. Validation therefore does not change
analytic/emissive samples just because the current frame or life changed.
The recursive lookup rank still uses ``1 + life/4`` and retains native feedback.

The scene bridge reuses the common shader's exact PackedHitInfo payload,
alpha testing and material setup. It evaluates pure Lambert analytic and
emissive direct lighting, surface emission and cache feedback; no specular or
transmission path is added. Ray misses use the existing sanitized environment
lookup. Environment illumination is therefore sampled by native spherical
rays, not a second environment NEE term. Cache tracing does not use DDGI or
world radiance cache data. The shared common FG local fallback is unchanged:
local surface emission plus analytic direct lighting only, intentionally not
emissive-light NEE. The successful B expression is local(B)+albedo(B)*cache(B),
with no additional pi division. Explicit ready state preserves valid black
entries and makes allocation/uninitialized queries use that exact fallback.

Selectable SH reconstruction
----------------------------

``kajiyaLinearSH=true`` is the default, matching Messiah's active linear
cosine-convolved lookup: ``dot(sh, float4(.8862, 1.0233*normal))``. Constant
incident radiance L yields approximately L in this mode. Set it to false to
restore the pinned official Geomerics evaluator described below. The Kajiya
pass UI exposes this as ``Linear SH (Messiah)``. Clear screen accumulation
after switching to avoid blending two reconstruction modes. Cache samples,
reservoir updates, SH coefficients and precise recursive feedback do not change.

Native Geomerics normalization
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The pin's active ``lookup.hlsl`` lines 218-224 choose Geomerics reconstruction,
not the simplified cosine-lobe dot product. ``sum_up_irradiance.hlsl`` lines
19-24 construct ``float4(.282095, direction*.488603)*4``. The Geomerics code
sets R0=sh.x (line 201) without another normalization. Thus an exactly isotropic
constant incident radiance L yields native query value 1.12838*L, not the ideal
E/pi=L. The simplified (inactive) cosine-lobe evaluator would multiply by
.8862 and nearly cancel that factor. This integration preserves the ACTIVE
native scale; no implicit .886226925 conversion is applied. Its consumer has
no extra /pi. This discrepancy is an explicit native convention limitation,
not evidence of energy-normalized agreement with PT.

Two finite-limit fixes are deliberate: the Geomerics isotropic limit returns
R0 instead of dividing by zero, and black/black validation difference is zero
rather than 0/0. Explicit readiness also replaces numerical-black reset tests.
Raw SH summation and precise feedback (cosine-weighted reservoir sum/sumcos)
retain their distinct official conventions.

Validation and diagnostics
--------------------------

``python -I tests/test_kajiya_native.py`` checks native SH scaling, schedule
coverage, normal/reservoir packing, pool/lifetime/compaction/scroll invariants,
backend/consumer contracts and unchanged WC/SHaRC source fingerprints against
HEAD. It also checks saved-payload replay, every lookup mutation guard and
smoke failure propagation using an injected exception. These are CPU
analytic/source checks, not a GPU correctness claim. The GPU smoke in
``tests/ddgi/kajiya_cache_smoke.py`` requires the Kajiya backend, actual update
and trace counters, ready hits and finite common diagnostics; it records
warmup, paused rotation, separate paused scrolling, paused reset and resumed
updates, retaining captures and JSON histories. Failures write ``failure.txt``
and request a nonzero Falcor exit, never an unconditional successful exit.
The RTXGIDDGI C++ target can be built without GPU execution. Shader runtime
compilation, rendering, convergence, asynchronous behavior on hardware and
performance remain unvalidated in a no-GPU environment.

``kajiyaDiagnostics=false`` is the normal-rendering default. Enabling it compiles
``KAJIYA_DIAGNOSTICS=1`` consistently for all eight lifecycle and shared RT
programs. Only the nine optional stats atomics are compiled out when disabled;
finite rejection, allocator, lifetime and voting atomics are unchanged. Stats
clears occur only when enabled, including enable/reset while updates are paused.
The strict GPU smoke explicitly enables diagnostics and verifies
``kajiyaDiagnosticsEnabled``. Disabled optional stats return zero rather than
stale counters; actual allocated and frozen active metadata remain available.

When enabled, stats expose ready entries summed this
update, query/hit/allocation-failure/nonfinite counts and actual accessibility,
validation and fresh trace counts. Validation count increments only when an
old reservoir is retraced; accessibility and fresh count executed invocations.
The frame counters are Kajiya's own. The ready-summed count is not presented as
a persistent occupancy count. Native brightness bias and early rank-1-only
coverage must be considered before any comparison is described as faithful
energy agreement.
