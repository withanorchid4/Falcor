"""Mogwai --device-type d3d12 --headless --deferred --width 320 --height 192 --script tests/ddgi/sponza_ue_mirror.py

Verify the mirror geometry and the FG ray are independent. No PT frames.
"""
import os
from pathlib import Path
import runpy
import sys
import traceback

root = Path(__file__).resolve().parents[2]
sys.path.append(str(root / "build/parity-python"))
import numpy as np

out = root / "build/SponzaUE/unified"
out.mkdir(parents=True, exist_ok=True)
log = out / "mirror-gather.txt"
log.write_text("Running\n")

try:
    source = root / "scripts/scenes/SponzaUELambert.pyscene"
    os.environ.update(FALCOR_START_SCENE="SponzaUELambert", FALCOR_PREVIEW_SCENE=str(source),
                      FALCOR_START_RENDERER="WorldCache")
    runpy.run_path(str(root / "scripts/GIPreview.py"), init_globals={"m": m})
    graph = m.activeGraph
    gi = graph.getPass("WorldCache")
    gi.set_properties({"gatherRayStats": True})
    for output in ("Visibility.specRough", "WorldCache.gatherSpecular", "Accumulate.output"):
        graph.markOutput(output)
    m.loadScene(str(source))
    assert not m.sceneVariant
    m.scene.camera.focalLength *= 1.01
    focal = m.scene.camera.focalLength
    m.sceneVariant = True
    assert m.sceneVariant and m.scene.camera.focalLength == focal
    for enabled in (False, True, False):
        gi.set_properties({"traditionalReflections": enabled})
        assert gi.properties["worldCacheView"] == "DiffuseOnly"
        for _ in range(5):
            m.renderFrame()
        mask = graph.getOutput("Visibility.specRough").to_numpy()[..., :3].min(axis=2) > 0.97
        spec = graph.getOutput("WorldCache.gatherSpecular").to_numpy()[..., :3]
        image = graph.getOutput("Accumulate.output").to_numpy()[..., :3]
        rays = gi.stats["gatherPrimarySpecularRays"]
        with log.open("a") as f:
            print(enabled, mask.sum(), rays, image[mask].mean(), file=f)
        assert mask.any() and np.isfinite(image).all() and not spec[~mask].any()
        assert rays == (mask.sum() if enabled else 0)
        assert bool(image[mask].any()) == enabled
    m.sceneVariant = False
    assert not m.sceneVariant and m.scene.camera.focalLength == focal
    assert not any(mat.name == "FloorMirror_Lumen" for mat in m.scene.materials)
    with log.open("a") as f:
        print("PASS", file=f)
except Exception:
    with log.open("a") as f:
        traceback.print_exc(file=f)
    raise
finally:
    exit()
