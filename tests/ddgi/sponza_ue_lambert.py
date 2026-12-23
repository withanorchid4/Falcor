"""Mogwai --device-type d3d12 --headless --deferred --width 1436 --height 850 --script tests/ddgi/sponza_ue_lambert.py

Validate the three launcher presets. Only the two World Cache graphs render.
"""
import os
from pathlib import Path
import runpy
import sys
import traceback

root = Path(__file__).resolve().parents[2]
sys.path.append(str(root / "build/parity-python"))
import numpy as np

output = root / "build/SponzaUE/lambert"
output.mkdir(parents=True, exist_ok=True)
log = output / "smoke.txt"
log.write_text("Running\n")

try:
    os.environ["FALCOR_START_SCENE"] = "SponzaUELambert"
    os.environ["FALCOR_START_RENDERER"] = "WorldCache"
    graphs = runpy.run_path(str(root / "scripts/SponzaUE.py"), init_globals={"m": m})["graphs"]
    assert set(graphs) == {"WorldCache", "LumenScreenProbe", "PathTracer"}
    assert graphs["PathTracer"].name == "PT_ZeroEV"
    assert m.activeGraph.name == "WC_Traditional"
    for graph in graphs.values():
        display = graph.getPass("Display").properties
        assert not display["autoExposure"] and display["exposureCompensation"] == 0
    m.loadScene(str(root / "scripts/scenes/SponzaUELambert.pyscene"))
    cameras = {cam.name: cam for cam in m.scene.cameras}
    for key in ("WorldCache", "LumenScreenProbe"):
        graph = graphs[key]
        m.setActiveGraph(graph)
        options = graph.getPass("WorldCache").properties
        assert options["worldCacheView"] == "DiffuseOnly" and not options["lumenScreenProbeAO"]
        for name in ("Visibility.diffuseOpacity", "Visibility.specRough", "WorldCache.gatherSpecular", "Accumulate.output"):
            graph.markOutput(name)
        for camera_name in ("UE Floor mirror", "UE Banners"):
            m.scene.camera = cameras[camera_name]
            for _ in range(8):
                m.renderFrame()
            albedo = graph.getOutput("Visibility.diffuseOpacity").to_numpy()[..., :3]
            assert np.isclose(albedo.max(), 0.588, atol=1e-4)
            assert not graph.getOutput("Visibility.specRough").to_numpy()[..., :3].any()
            assert not graph.getOutput("WorldCache.gatherSpecular").to_numpy()[..., :3].any()
            image = graph.getOutput("Accumulate.output").to_numpy()[..., :3]
            assert np.isfinite(image).all() and image.mean() > 0
            with log.open("a") as stream:
                print(key, camera_name, image.mean(), file=stream)
    with log.open("a") as stream:
        print("PASS", file=stream)
except Exception:
    with log.open("a") as stream:
        traceback.print_exc(file=stream)
    raise
finally:
    exit()
