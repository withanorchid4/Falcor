# Camera-side final gather contract

`Source/RenderPasses/RTXGIDDGI/UnifiedFinalGather.slang` is included after the existing scene/material/cache helpers. It introduces no material imports. `gatherReflection()` still samples A, traces A→B, handles miss/distance, and multiplies the returned B outgoing radiance by A's sampled BSDF weight exactly once. The adapter does not change training, sampling, reconstruction, or defaults.

## Result units and validity

`FinalGatherCacheResult` carries `value`, `valid`, and `representation`. Validity means the backend accepted the lookup, not that the value is nonzero, finite, or sufficiently confident. Accepted black remains a hit. Existing backend sanitization/clamp sites remain authoritative. A miss must use its backend's fallback; do not compose an invalid value.

| Representation | Conversion to B outgoing radiance |
| --- | --- |
| `kFgOutgoingRadiance` | value, without local addition or another B albedo factor |
| `kFgIncidentIndirect` | B local + B diffuse albedo × value (Kajiya already includes the cosine integration / π normalization) |
| `kFgDiffuseIrradiance` | B local + B diffuse albedo × value / π |

DDGI `queryIrradiance()` exposes no acceptance bit. Its existing returned irradiance is treated as available, including zero/history-invalid results, without introducing a new rejection or fallback. Camera B shading remains sanitized emission + `evaluateDirect(..., false)` + sanitized diffuse albedo × irradiance / π. The probe-training-only 0.9 albedo cap is deliberately not applied here.

## Backend policies retained

- Common WC: raw `wcLookupValid`, complete outgoing value; miss is emission + analytic diffuse direct. No optional WC spatial filtering/clamp in common mode.
- Common SHaRC: raw SDK lookup/demodulation, complete outgoing value; same common local fallback. No native segment/footprint/throughput gate in common mode.
- Common Kajiya: two-sided B, independent lookup hash RNG; incident indirect is composed with `kjCacheLocal` (analytic then emissive NEE) on hits. Local is evaluated once on both hit and miss; a miss returns local without adding a new sanitizer.
- Common AMD opt-in: original emission/zero-segment/cell/direct-weight rejection, query geometry, counters, and direct+indirect normalization are retained. Cache values already include BRDF weighting; miss uses common local. Native AMD screen-probe gather is outside this interface and unchanged.
- `commonCacheGather=false`: WC retains optional filtered lookup, its RNG draw, and clamped local fallback. SHaRC retains `sharcQueryPath`, including continuation, native footprint and cutoff rules. Kajiya/AMD retain the original preprocessor fall-through rather than gaining a new legacy estimator.
- DDGI optional screen cache remains first, WRC second, only for eligible diffuse hits. Screen values already contain emission; WRC hits add B emission under the existing emissive flag. Cache counters and glossy exact-shading policy remain unchanged.

## Extension rules

New backends should explicitly declare units and acceptance policy, keep cache reads separate from local lighting where possible, and preserve local RNG order. A backend requiring continuation should keep a dedicated policy rather than masquerading as a raw lookup. Do not move camera sampling, miss evaluation, training, or reconstruction into this adapter. CPU contracts live in `tests/ddgi/test_unified_final_gather.py` and `test_cache_native_comparison.py`; shader compilation and fixed-seed GPU equivalence remain required integration checks.
