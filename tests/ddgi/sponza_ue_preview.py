"""Mogwai --headless --deferred --width 1436 --height 850 --script tests/ddgi/sponza_ue_preview.py

Set FALCOR_START_SCENE and FALCOR_START_RENDERER as in Run-Falcor.ps1.
Check all preview presets, then render the selected cache through every FG.
Run each backend separately to bound shader compiler memory. No PT frames.
"""
import os
from pathlib import Path
import runpy
import sys
import traceback

root = Path(__file__).resolve().parents[2]
sys.path.append(str(root / "build/parity-python"))
import numpy as np

scene = os.environ.setdefault("FALCOR_START_SCENE", "SponzaUE")
renderer = os.environ.setdefault("FALCOR_START_RENDERER", "WorldCache")
out = root / "build/SponzaUE/unified"
out.mkdir(parents=True, exist_ok=True)
log = out / f"{scene}-{renderer}.txt"
log.write_text("Running\n")


def check_presets(graphs):
    lambert = scene == "SponzaUELambert"
    assert ("PTZeroEV" in graphs) == (not lambert)
    for name, graph in graphs.items():
        display = graph.getPass("Display").properties
        assert str(display["operator"]).split(".")[-1] == "Gamma22" and not display["autoExposure"]
        assert display["exposureCompensation"] == (0.75 if name == "PTReference" and not lambert else 0)
        if name in ("PTReference", "PTZeroEV"):
            assert graph.getPass("PT").properties["maxSurfaceBounces"] == 8
    for name in ("RTXGIDDGI", "DDGIKajiyaRTDGI", "LumenWorldCache", "LumenScreenProbeGather",
                 "SHaRC", "Kajiya", "KajiyaCacheRTDGI"):
        graph = graphs[name]
        pass_name = "DDGI" if name in ("RTXGIDDGI", "DDGIKajiyaRTDGI") else "WorldCache"
        p = graph.getPass(pass_name).properties
        assert p["worldCache"] == (pass_name == "WorldCache")
        assert p["sharc"] == (name == "SHaRC") and p["kajiya"] == name.startswith("Kajiya")
        assert p["finalGather"] and p["halfResolutionGather"] and not p["lumenScreenProbeAO"]
        assert p["gatherLightingMode"] == "CommonCache" and np.isclose(p["reflectionMaxRoughness"], 0.4)
        expected = "KajiyaRTDGI" if name.endswith("RTDGI") else "Traditional"
        if name in ("LumenWorldCache", "LumenScreenProbeGather"):
            assert p["worldCacheView"] == ("DiffuseOnly" if lambert else "Reflections")
            assert p["worldCacheFilter"] and not p["cacheIndirectOnly"]
            if name == "LumenScreenProbeGather":
                expected = name
        else:
            assert p["traditionalReflections"] == (not lambert)
        assert p["finalGatherMode"] == expected
        acc = graph.getPass("Accumulate").properties
        assert acc["temporalReprojection"] and acc["bypassDictionaryKey"] == pass_name + ".internallyFiltered"


try:
    assert scene in ("SponzaUE", "SponzaUELambert")
    assert renderer in ("DDGI", "WorldCache", "SHaRC", "Kajiya")
    preview = runpy.run_path(str(root / "scripts/GIPreview.py"), init_globals={"m": m})
    graphs = preview["graphs"]
    check_presets(graphs)
    graph = graphs[preview["RENDERERS"][renderer]]
    assert m.activeGraph.name == graph.name
    m.loadScene(str(root / f"scripts/scenes/{scene}.pyscene"))
    for candidate in graphs.values():
        m.setActiveGraph(candidate)
        assert m.activeGraph.name == candidate.name
    m.setActiveGraph(graph)
    name = "DDGI" if renderer == "DDGI" else "WorldCache"
    gather = graph.getPass(name)
    graph.markOutput("Accumulate.output")
    graph.markOutput(name + ".color")
    for mode in ("Traditional", "KajiyaRTDGI", "ScreenProbeGather", "LumenScreenProbeGather", "Traditional"):
        gather.set_properties({"finalGatherMode": mode})
        assert gather.properties["finalGatherMode"] == mode
        for frame in range(5):
            m.renderFrame()
            if frame in (0, 4):
                image = graph.getOutput("Accumulate.output").to_numpy()[..., :3]
                assert np.isfinite(image).all() and image.mean() > 0
                if mode in ("KajiyaRTDGI", "LumenScreenProbeGather"):
                    np.testing.assert_array_equal(image, graph.getOutput(name + ".color").to_numpy()[..., :3])
        with log.open("a") as stream:
            print(mode, image.mean(), file=stream)
    check_presets(graphs)
    with log.open("a") as stream:
        print("PASS", file=stream)
except Exception:
    with log.open("a") as stream:
        traceback.print_exc(file=stream)
    raise
finally:
    exit()
