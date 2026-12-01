# WRC fast-path benchmark

This experiment modifies `useWRC` only; it is not the independent LumenWorldCache or SHaRC backend. Existing persistent-cache work is preserved and defaults off.

## Switch

`wrcFastPath=true` enables:

- Build/gather dispatch over the current probe batch instead of the whole grid, with the same wrapped logical-probe indices and original per-ray distances.
- Omission of observational per-ray WRC atomics and cross-geometry diagnostic fetches. Active-list counters, shader dispatch arguments, finite checks and fallback lighting remain. Camera-side Final Gather uses its original instrumentation and shader variant: the combined experimental variant (removed atomics plus masked lookup) regressed batched HalfGather and was rejected; these two changes were not separately attributed.
- Bit-mask wrapping in WRC producer compute shaders for the host-validated power-of-two hash table; camera-side lookup remains unchanged.

`false` preserves the original diagnostic path and is the default. Read `wrcDiagnosticCountersValid` and `fgCacheCountersValid` before interpreting counters. Disabled counters are not evidence of zero ray activity.

The shader CAS winner may differ with scheduling even though the estimator and spatial sharing rules do not change. Image differences must therefore be reported, not assumed bit-identical.

## Reproduce (PowerShell)

```powershell
& 'C:\workspace\1116GitFalcor\Falcor\tools\.packman\cmake\bin\cmake.exe' --build 'C:\workspace\1116GitFalcor\Falcor\build\windows-vs2022' --config Release --target RTXGIDDGI --parallel 8
python tests/ddgi/run_wrc_fastpath_benchmark.py --output build/wrc-fast-new-run --warmup 512 --timing 512 --quality-frames 1024
python tests/ddgi/compare_wrc_fastpath.py build/wrc-fast-new-run
```

Use a fresh output directory. Add `--batch` for 256 probes/update with wrapping, `--scene emerald` for a second scene, or `--persistent` to test interaction with the existing persistent implementation. Only one GPU benchmark process should run at a time.

The runner starts the real Mogwai application, in independent A/B/B/A processes at 1920x1080. It preserves ray/sample budgets and all rendering properties except `wrcFastPath`. Timing excludes screenshots and stats readback. Each window uses 512 frames by default; discard the first four timestamp records, take the median per window and average the two windows per mode. This is GPU render-graph interval time with profiling, not end-to-end presentation FPS.

Quality uses matched-budget accumulated linear HDR, validates finite values and reports relative RGB RMSE, mean change and max absolute difference. It is an A/B difference, not error against a ground-truth image. Static accumulated images do not establish dynamic quality or absence of ghosting. The graph uses progressive accumulation and half-resolution reconstruction, not NRD.

## Runtime-toggle validation

`wrc_fastpath_toggle_smoke.py` is a Mogwai script using `WRC_FAST_OUTPUT` for its existing output directory. It exercises repeated on/off toggles, non-divisor wrapped batches (255 probes out of 384), and both persistent modes. It asserts finite results and diagnostic conservation when counters are enabled.

## Scope not implemented

No reduction of rays per probe, no normal removal from cache keys, no radiance quantization, no fused compute geometry-trace/hash stage, no claim of faithfully replicating the full DOOM pipeline. Those changes have different correctness/quality risks and require separate experiments.
