# Native cache comparison with common screen consumption

## Primary architecture

Use `scripts/CacheNativeComparison.py` for the primary WC/SHaRC comparison.
`render_graph_CacheNativeComparison(backend='wc', compact=True)` selects WC;
`backend='sharc'` selects SHaRC. `compact=False` remains selectable for the
native 64-bit-key SHaRC baseline; `compact=True` uses the existing native
32-bit-key implementation consistently across Update/Resolve/Query.
Kajiya integration is outside this revision.

This graph reuses `DDGIAccumulated` in half-resolution FG mode, including its
existing DDGIReconstruct and accumulation passes. It uses the production
RTXGIDDGI pass, not CacheExperiment, a shared path bank, a fixed query bank,
or a three-vertex replay adapter. Specular gather, ReSTIR gather, RTXDI, WRC
and the WRC screen cache are disabled. Diffuse FG remains enabled.

The renderer retains each backend's **native training generator, update and
resolve**. WC still uses its native update/path/bootstrap/clamp policy;
SHaRC still uses its native camera-path UpdateHit/SetThroughput/UpdateMiss and
SDK resolve. Native path budgets, path start surfaces, RR/resampling,
allocation, spatial identity, entry counts and persistent bytes are not
made identical by this comparison. Defaults are not an equal-memory or
equal-update-work protocol. Report these differences and actual update,
resolve, FG and total graph costs separately before claiming a winner.

## Default shared screen contract

`RTXGIDDGI.commonCacheGather` defaults to **true**, is serialized and can be
changed through `set_properties`. It only selects the screen-side consumer
when WC or SHaRC is enabled; it does not select a training implementation.

With it enabled, the existing common primary material/proposal and half-FG
trace sample one camera-side segment **A -> B**. A true environment miss
uses the existing shared miss evaluation. At a valid front-facing or
double-sided surface B:

- WC performs its native `wcLookupValid` without the optional spatial filter,
  even if `worldCacheFilter` is requested elsewhere.
- SHaRC performs raw `sharcLookup`; SDK cache validity and material
  demodulation stay enabled. Segment-length, preceding-footprint and
  low-primary-weight gates are not applied to this consumer.
- A hit returns total outgoing cached radiance, without adding emission or
  direct a second time.
- A cache miss calls the **same single function** for both backends:
  finite emission plus diffuse `evaluateAnalyticDirect`, followed by the
  common finite-value sanitization. There is no extra WC intensity-40 clamp
  at this screen fallback. Native WC **update** clamping is unchanged.
- There is no B -> C continuation or second indirect estimator.

Common mode takes precedence over `sharcLocalOnlyGather`. With common mode
off, the existing SHaRC native continuation, its local-only compatibility
mode (including its segment/footprint gates), and the existing WC optional
filter and fallback clamp are preserved. Shared consumption is the default:
`commonCacheGather=true`; `sharcCompact` and `sharcLocalOnlyGather` still default
to false. The comparison graph explicitly requests shared consumption and compact
SHaRC. Historical native-FG reproduction must explicitly set
`commonCacheGather=false` (and `sharcLocalOnlyGather=false` for native SHaRC continuation).
The comparison graph disables specular gather: the new flag does not define
a new glossy-cache accuracy contract.

## Retired controlled-path ablation

The public `CacheExperiment` pass was unregistered and its CMake entries removed
on 2026-12-01. Its six source files, `CacheExperiment.py` /
`CacheExperimentScreen.py` graph files and four stale deployed shaders have been
deleted following explicit approval. Their old runtime test entry scripts and source-contract test are
preserved unchanged in `archive/shared-path/`, outside active CPU discovery.
Their original repository-relative path resolution is not runnable there; see
the archive README. Use `scripts/CacheNativeComparison.py` for current graphs.

The retired protocol replaced native training input with a pregenerated shared
supply and independent budget/endpoint contracts. Its preserved scoring/report
scripts, methodology HTML, reports, captures and build snapshots remain
historical **common-bank ablations**, not native-update behavior or timing
evidence. Do not relabel those results as this native comparison.
`CACHE_EXPERIMENT.md` is the retired historical protocol and limitations record.

## CPU validation and remaining runtime boundary

Run from the repository root:

```text
python -m unittest discover -s tests/ddgi -p "test_*.py"
tools/.packman/cmake/bin/cmake.exe --build build/windows-vs2022 --config Release --target RTXGIDDGI --parallel 2
```

`test_cache_native_comparison.py` checks default/serialization/define wiring,
one shared local fallback, raw lookup selection, single gather segment,
legacy compatibility branches, graph creation for WC/SHaRC and both compact
settings with a CPU Falcor stub, and frozen native update/resolve sources.
Fingerprints capture the pre-existing working-tree production sources, not
an assumption that git HEAD was clean; intentional future native update
changes must explicitly revisit these boundary tests.

Validation on 2026-12-01: all 31 DDGI CPU tests passed (including four new
native-comparison contract tests); the Release RTXGIDDGI target built
successfully with the command above.

No GPU execution, shader runtime compilation, images, PT references or quality
ranking is part of this revision. A successful plugin build compiles the C++
host and deploys shader sources; it does not validate the new shader branches
on a GPU. Future native comparisons require new captures and must follow the
repository's total PT reference budget (300 seconds per experiment round).
