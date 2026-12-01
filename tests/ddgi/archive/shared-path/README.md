# Retired shared-path experiment archive

Historical only; not the current native WC/SHaRC comparison or an active test suite.
The files here preserve the retired CacheExperiment shared-path/common-bank
runtime protocols and CPU source-contract tests byte-for-byte as of 2026-12-01.
`check_cache_experiment.py` validates the retired raw query-bank smoke outputs;
`cache_experiment_response_references.py` belongs to the old full protocol.

These scripts are **not runnable from this archive**. Their original
`Path(__file__).resolve().parents[2]` repository-root calculation and references
to old `tests/ddgi` entry points have deliberately not been rewritten. They also
refer to retired CacheExperiment graph/pass sources. The archived CPU contract
is not part of active unittest discovery (this archive is not a Python package).
Do not run the old fixed-frame PT protocols: any new reference experiment must
respect the repository's current total 300-second PT budget per round.

For current graphs and contracts use `scripts/CacheNativeComparison.py`,
`tests/ddgi/CACHE_NATIVE_COMPARISON.md` and
`tests/ddgi/test_cache_native_comparison.py` from the repository root.
`tests/ddgi/CACHE_EXPERIMENT.md` retains the retired historical protocol record.

Preserved files:

- cache_experiment_smoke.py
- cache_experiment_screen_smoke.py
- cache_experiment_screen_compare.py
- cache_experiment_full.py
- cache_experiment_camera_retest.py
- cache_experiment_response_references.py
- run_cache_experiment_full.py
- check_cache_experiment.py
- test_cache_experiment_contract.py

Scoring/report scripts, methodology HTML, reports, captures and build snapshots
remain in their existing locations and retain their original protocol labels.
