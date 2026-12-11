# Final gather modes

The existing **Final gather > Mode** selector supports DDGI, LumenWorldCache,
SHaRC and Kajiya. AMD GI12 explicitly does not support RTDGI. Raster probe updates
also remain unsupported. RTDGI is experimental and retains the scene/material
limitations described by the Kajiya RTDGI implementation; this selector does not
expand its fidelity or geometry coverage.

- **Traditional FG + Accumulation** uses the existing gather, guided reconstruction
  and external Accumulate node. The Accumulate Enabled checkbox still decides
  whether traditional output is accumulated. With final gather enabled, interactive
  graphs use the same motion reprojection / stationary FP32 progressive accumulation
  as Screen Probe. This covers full-resolution one-ray diffuse FG and half-resolution
  FG after reconstruction. Direct probe lookup without FG retains legacy accumulation.
- **Kajiya RTDGI** uses the native-style internal diffuse screen pipeline and its
  internal indirect-light temporal filtering. Its complete composed color bypasses
  traditional reconstruction. With GI enabled and RTDGI executed, external
  accumulation is bypassed to avoid filtering indirect light twice. Primary direct
  light is composed after the internal indirect filter; it is not itself temporally
  filtered by RTDGI. With GI disabled, the complete direct-only color still skips
  reconstruction but external Accumulate remains usable. Traditional FG enable, resolution,
  ReSTIR, direct-light, WRC, common-cache and diffuse/specular preferences are saved
  independently of forced effective RTDGI settings. Switching back restores them.
  Property edits while RTDGI is active edit those saved preferences. Serialization
  preserves the preferences, not the forced settings.
- **Screen Probe Gather + Accumulation** uses a 16-pixel base grid and adaptive
  8/4-pixel placement on surfaces lacking compatible support. All rays originate
  from probes; there is no per-pixel ray fallback. Each valid probe traces 64 rays.
  `screenProbeAdaptiveAllocationFraction` (default 2, range 0..8) bounds the extra
  probe pool relative to the base grid. Its complete color bypasses reconstruction
  and uses lightweight per-pixel reprojection while moving in interactive graphs
  (16-frame bounded history, depth/normal rejection and a loose color clamp).
  Once stationary, FP32 progressive accumulation resumes without a history cap,
  color clamp or FP16 feedback. Static/offline factories retain progressive sums.
  Budget edits reset accumulation. See
  [placement details and limitations](ScreenProbeGather.txt).
- **Lumen Screen Probe Gather** is the fourth, independently filtered directional
  probe path. Hit lighting is selected independently: `gatherLightingMode='CommonCache'`
  is the default shared backend consumer for Traditional, Lumen and RTDGI;
  `FixedDepth` retains the cache-free direct-only experiment, and `KajiyaNative`
  retains RTDGI's original screen GI feedback. See
  [source mapping, lighting modes and validation](LumenScreenProbeGather.md).
  The legacy `comparisonLighting=True` selects FixedDepth; an explicit new mode
  takes precedence for serialization round trips.

Use the existing pass instance, not `graph.updatePass()` (which recreates it):

```python
p = graph.getPass('WorldCache')  # 'DDGI' for DDGIAccumulated
p.set_properties({'finalGatherMode': 'KajiyaRTDGI'})
p.set_properties({'finalGatherMode': 'Traditional'})
```

The legacy `kajiyaRTDGI` boolean remains supported. Supplying both properties with
conflicting values is an error. The selector does not recreate the GI pass or
scene, but changes shader programs and reflection when required. Dedicated RTDGI
textures/program references are allocated lazily and released on exit. Re-entry
starts fresh screen history. Program rebuilding can reset native cache lifecycle
state, as in the existing shader rebuild path; no promise of uninterrupted cache
history is made. In particular, mode program rebuilding clears Kajiya cache
lifecycle state, and DDGI with useWRC=true can reset probes on both entry and exit
because the effective WRC setting changes. update=false does not guarantee cache
preservation during these transitions.

### Existing limits outside this integration

The supported interactive graph has one GI producer. Mode keys are instance-scoped,
but the existing reconstruction gatherOffset key is still shared; multiple GI
producers with different half-resolution jitter phases are not supported here.
Accumulate detects input resolution changes before maxFrameCount=Stop can return;
this fixes the stopped-history black output found by the Screen Probe resize matrix.
Accumulate also handles setScene(nullptr) without dereferencing the scene. Both copy paths
explicitly select mip 0 and array slice 0 rather than exposing all source mips.
The standalone DDGIKajiyaRTDGI and KajiyaCacheRTDGI interactive entries also use the
shared reconstruction/accumulation chain, so their mode selectors remain functional
when leaving RTDGI. RTDGI bypasses these stages through the same scoped protocol.

## Graph protocol

`DDGIAccumulated.py` is the shared factory for all four interactive graphs. Each GI
instance publishes `<pass name>.completedColor` to the graph dictionary every
execute, including false in traditional mode. The dictionary is shared by the
whole graph, **not edge-local**. Consumers must be explicitly configured with this
instance-scoped key and have a resource dependency on that same producer.

The resolve-mode DDGIReconstruct node accepts `completedColorKey` and a required
`completedColor` full-resolution texture input when configured. It copies that
input instead of running reconstruction when the key is true, checking dimensions.
The GI color resource edge establishes execution order even when the guided
inputs are unused. The prepare-mode node is unchanged.

AccumulatePass has a generic optional `bypassDictionaryKey`, default empty. True
requests an input copy without accumulating. The four GI graphs bind it to the
separate `<pass name>.rtdgiFiltered` key, initialized false at execute entry and
set true only after GI-enabled RTDGI successfully executes its indirect filter.
This key does not claim that primary direct light is temporally filtered.
Neither the producer name nor Kajiya semantics are hardcoded in AccumulatePass.
Bypass transitions reset accumulation before autoReset and max-frame Stop logic,
including when autoReset is false. The user's Enabled preference is never changed.
An arbitrary custom graph must opt in to both protocols; a bare GI color output
needs neither helper. Do not use alpha sentinels or rely on dictionary iteration
order. Two GI producers need two distinct keys and correctly ordered consumers.

## Validation

CPU contracts (no GPU):

```powershell
python tests/ddgi/test_final_gather_mode.py
python tests/ddgi/test_kajiya_rtdgi_contract.py
python tests/ddgi/test_unified_final_gather.py
```

Coordinator-only GPU exercise (no PT, no benchmark claims); run Mogwai from the
binary directory to avoid writing root imgui.ini. The output directory must not
already exist. Use absolute paths if launching from another directory:

```powershell
$env:FG_MODE_SMOKE_OUTPUT = 'C:/workspace/1116GitFalcor/Falcor/build/fg-mode-smoke'
& 'C:/workspace/1116GitFalcor/Falcor/build/windows-vs2022/bin/Release/Mogwai.exe' --script 'C:/workspace/1116GitFalcor/Falcor/tests/ddgi/final_gather_mode_smoke.py' --headless
python C:/workspace/1116GitFalcor/Falcor/tests/ddgi/check_final_gather_mode_smoke.py $env:FG_MODE_SMOKE_OUTPUT
```

The capture checker needs numpy/OpenEXR (existing `build/final-gather-python`
packages are reused). The exercise runs all four real interactive graphs, both
Accum Enabled preferences with autoReset=false and maxFrameCount=1, traditional →
RTDGI → GI off → GI on → odd-size resize → traditional → legacy RTDGI → legacy
traditional. DDGI is loaded through its real RTXGIDDGI.py entrypoint. It tests
active preference edits, serialized property round trips, invalid/conflicting
mode rejection, complete RTDGI stages/history, resource release and observable
Accum frame counts. Only marked outputs are captured, without temporary all-output
recompilation. The checker requires the exact four-backend × Enabled run set and
eight ordered stages each, finite nonblack full-resolution captures, exact bypass
routing equality and first-frame accumulation equality on GI-off/restoration.
CPU negative cases reject empty, missing-stage and duplicate metadata.
