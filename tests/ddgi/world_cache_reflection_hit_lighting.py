"""Mogwai --device-type d3d12 --headless --deferred --width 320 --height 192 --script tests/ddgi/world_cache_reflection_hit_lighting.py

Run each FG separately with FG_MODE. Set INDIRECT_ONLY=1 to exercise the
indirect-only main cache. By default only the floor mirror is specular.
Set FALCOR_START_SCENE=SponzaUE to test the original scene materials.
"""
import os
from pathlib import Path
import runpy
import sys
import traceback

root = Path(__file__).resolve().parents[2]
sys.path.append(str(root / "build/parity-python"))
import numpy as np

mode = os.environ.get("FG_MODE", "Traditional")
indirect_only = os.environ.get("INDIRECT_ONLY") == "1"
scene = os.environ.get("FALCOR_START_SCENE", "SponzaUELambert")
lambert = scene == "SponzaUELambert"
out = root / "build/SponzaUE/hit-lighting"
out.mkdir(parents=True, exist_ok=True)
log = out / f"{mode}-{int(indirect_only)}{'-original' if not lambert else ''}.txt"
log.write_text("Running\n")
try:
    assert scene in ("SponzaUE", "SponzaUELambert")
    os.environ["FALCOR_START_SCENE"] = scene
    os.environ["FALCOR_PREVIEW_SCENE"] = str(root / "scripts/scenes/SponzaUELambert.pyscene")
    graph = runpy.run_path(str(root / "scripts/SponzaUE.py"))["graphs"]["WorldCache"]
    gi = graph.getPass("WorldCache")
    gi.set_properties({"finalGatherMode": mode, "cacheIndirectOnly": indirect_only,
                       "traditionalReflections": True, "gatherRayStats": True})
    assert gi.properties["reflectionHitLighting"] == (indirect_only or mode in ("Traditional", "LumenScreenProbeGather"))
    if mode == "Traditional" and indirect_only:
        # Isolate shadow rays from the reflection hit, including in indirect-only mode.
        gi.set_properties({"gatherDiffuse": False})
    for output in ("Visibility.specRough", "WorldCache.gatherSpecular", "Accumulate.output"):
        graph.markOutput(output)
    m.addGraph(graph)
    m.setActiveGraph(graph)
    m.clock.pause()
    m.loadScene(str(root / "scripts/scenes" / ("PreviewFloorMirror.pyscene" if lambert else "SponzaUE.pyscene")))
    for _ in range(32):
        m.renderFrame()
    mask = graph.getOutput("Visibility.specRough").to_numpy()[..., :3].min(axis=2) > 0.97
    assert mask.any()
    for enabled in (True, False, True):
        epoch = gi.stats["gatherMethodEpoch"]
        updates = gi.stats["worldCacheUpdates"]
        changed = gi.properties["reflectionHitLighting"] != enabled
        gi.set_properties({"reflectionHitLighting": enabled})
        assert gi.properties["reflectionHitLighting"] == enabled and gi.properties["traditionalReflections"]
        m.renderFrame()
        stats = gi.stats
        rays, shadows = stats["gatherPrimarySpecularRays"], stats["gatherShadowRays"]
        spec = graph.getOutput("WorldCache.gatherSpecular").to_numpy()[..., :3]
        image = graph.getOutput("Accumulate.output").to_numpy()[..., :3]
        with log.open("a") as f:
            print(enabled, mask.sum(), rays, shadows, spec[mask].mean(), image[mask].mean(), file=f)
        assert not changed or stats["gatherMethodEpoch"] > epoch
        assert stats["worldCacheUpdates"] == updates + 1
        assert np.isfinite(image).all() and spec[mask].mean() > 0 and rays >= mask.sum()
        if lambert:
            assert rays == mask.sum() and not spec[~mask].any()
        if mode == "Traditional" or (mode == "LumenScreenProbeGather" and not indirect_only):
            assert (shadows > 0) == enabled
            if changed and mode == "Traditional":
                np.testing.assert_allclose(image[mask], spec[mask], atol=1e-4)
    with log.open("a") as f:
        print("PASS", file=f)
except Exception:
    with log.open("a") as f:
        traceback.print_exc(file=f)
    raise
finally:
    exit()
