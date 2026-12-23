"""Run via Mogwai --headless --deferred --width 320 --height 192 --script.

FG_MODE selects the gather. INDIRECT_ONLY=1 exercises the auxiliary direct channel.
LAMBERT=1 runs SponzaUELambert with both specular controls off.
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
indirect = os.environ.get("INDIRECT_ONLY") == "1"
lambert = os.environ.get("LAMBERT") == "1"
scene = "SponzaUELambert" if lambert else "SponzaUE"
out = root / "build/SponzaUE/diffuse-hit"
out.mkdir(parents=True, exist_ok=True)
log = out / f"{mode}-{int(indirect)}{'-lambert' if lambert else ''}.txt"
log.write_text("Running\n")
try:
    os.environ["FALCOR_START_SCENE"] = scene
    graph = runpy.run_path(str(root / "scripts/SponzaUE.py"))["graphs"]["WorldCache"]
    gi = graph.getPass("WorldCache")
    gi.set_properties(dict(finalGatherMode=mode, cacheIndirectOnly=indirect, gatherRayStats=True))
    assert gi.properties["diffuseHitLightingMode"] == ("AlwaysHitLighting" if indirect else "CacheOnly")
    gi.set_properties(dict(reflectionHitLighting=False, traditionalReflections=not lambert))
    for name in ("WorldCache.gatherSpecular", "Accumulate.output"):
        graph.markOutput(name)
    m.addGraph(graph)
    m.setActiveGraph(graph)
    m.clock.pause()
    m.loadScene(str(root / "scripts/scenes" / (scene + ".pyscene")))
    for _ in range(24):
        m.renderFrame()
    local_hits = []
    for choice, cells in (("CacheOnly", 0), ("NearHitLighting", 1), ("NearHitLighting", 16),
                          ("AlwaysHitLighting", 16), ("CacheOnly", 16)):
        epoch = gi.stats["gatherMethodEpoch"]
        updates = gi.stats["worldCacheUpdates"]
        options = dict(diffuseHitLightingMode=choice)
        if cells == 16 and choice == "NearHitLighting":
            options["worldCacheNearHitCells"] = cells
        gi.set_properties(options)
        m.renderFrame()
        stats = gi.stats
        local_hits.append(stats["worldCacheNearHits"])
        with log.open("a") as f:
            print(choice, cells, "local", local_hits[-1], "shadows", stats["gatherShadowRays"],
                  "reflection rays", stats["gatherPrimarySpecularRays"], "updates", stats["worldCacheUpdates"], file=f)
        assert stats["diffuseHitLightingMode"] == choice and stats["worldCacheNearHitCells"] == cells
        assert not gi.properties["reflectionHitLighting"] and gi.properties["traditionalReflections"] == (not lambert)
        assert gi.properties["worldCacheView"] == ("DiffuseOnly" if lambert else "Reflections")
        if not lambert or (not indirect and mode in ("Traditional", "LumenScreenProbeGather")):
            assert stats["worldCacheUpdates"] == updates + 1
        assert (stats["gatherPrimarySpecularRays"] > 0) == (not lambert)
        if choice == "CacheOnly":
            assert stats["gatherShadowRays"] == 0
        if len(local_hits) > 1:
            assert stats["gatherMethodEpoch"] > epoch
        for name in ("WorldCache.gatherSpecular", "Accumulate.output"):
            image = graph.getOutput(name).to_numpy()[..., :3]
            assert np.isfinite(image).all()
            if name == "Accumulate.output" or not lambert:
                assert image.mean() > 0
    assert local_hits[0] == local_hits[-1] == 0
    assert 0 < local_hits[1] < local_hits[2] < local_hits[3]
    gi.set_properties(dict(reflectionHitLighting=True))
    m.renderFrame()
    assert gi.stats["worldCacheNearHits"] == 0
    assert (gi.stats["gatherShadowRays"] > 0) == (not lambert)
    with log.open("a") as f:
        print("PASS", file=f)
except Exception:
    with log.open("a") as f:
        traceback.print_exc(file=f)
    raise
finally:
    exit()
