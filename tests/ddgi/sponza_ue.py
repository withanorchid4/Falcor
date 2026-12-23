"""Mogwai --device-type d3d12 --headless --deferred --width 1436 --height 850 --script tests/ddgi/sponza_ue.py

Exercise both gather paths and their live toggles. PT graphs are inspected only.
"""
import os
from pathlib import Path
import runpy
import sys
import traceback

root = Path(__file__).resolve().parents[2]
sys.path.append(str(root / "build/parity-python"))
import numpy as np

output = root / "build/SponzaUE/check"
output.mkdir(parents=True, exist_ok=True)
log = output / "result.txt"
log.write_text("Running\n")


def check_view(graph, mode, view):
    gi = graph.getPass("WorldCache")
    gi.set_properties({"worldCacheView": mode})
    for frame in range(128):
        m.renderFrame()
        if frame in (0, 127):
            image = graph.getOutput("Accumulate.output").to_numpy()[..., :3]
            assert np.isfinite(image).all()
            if view == 0:
                mirror = image[740:780, 928:990]
                if mode == "DiffuseOnly":
                    assert not mirror.any(), "Previous reflection survived a mode switch"
                elif frame > 0:
                    assert mirror.mean() > 0.005, "Missing mirror illumination"
    display = graph.getOutput("Display.dst").to_numpy().reshape(850, 1436, 4)[:, :, 2::-1]
    assert np.abs(np.clip(image, 0, 1) ** (1 / 2.2) * 255 - display).mean() < 0.55
    with log.open("a") as stream:
        print(graph.name, view, mode, image.mean(axis=(0, 1)), file=stream)


try:
    os.environ["FALCOR_START_RENDERER"] = "WorldCache"
    graphs = runpy.run_path(str(root / "scripts/SponzaUE.py"), init_globals={"m": m})["graphs"]
    assert m.activeGraph.name == "WC_Traditional"
    for key, ev in (("PTZeroEV", 0.0), ("PathTracer", 0.75)):
        assert graphs[key].getPass("PT").properties["maxSurfaceBounces"] == 8
        assert graphs[key].getPass("Display").properties["exposureCompensation"] == ev
    m.loadScene(str(root / "scripts/scenes/SponzaUE.pyscene"))
    cameras = {cam.name: cam for cam in m.scene.cameras}
    for name in ("WorldCache", "LumenScreenProbe"):
        graph = graphs[name]
        m.setActiveGraph(graph)
        graph.markOutput("Accumulate.output")
        for view, camera_name in enumerate(("UE Floor mirror", "UE Banners")):
            m.scene.camera = cameras[camera_name]
            for mode in ("Reflections", "DiffuseOnly", "Reflections"):
                check_view(graph, mode, view)
    with log.open("a") as stream:
        print("PASS", file=stream)
except Exception:
    with log.open("a") as stream:
        traceback.print_exc(file=stream)
    raise
finally:
    exit()
