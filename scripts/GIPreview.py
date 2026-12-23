"""Shared-scene D3D12 preview: choose an algorithm in Mogwai's Active Graph UI."""
from pathlib import Path
import os
import runpy


RENDERERS = {
    "PathTracer": "PTReference",
    "Probe": "TraditionalProbeGI",
    "DDGI": "RTXGIDDGI",
    "DDGI-KajiyaRTDGI": "DDGIKajiyaRTDGI",
    "LumenScreenProbe": "LumenScreenProbeGather",
    "WorldCache": "LumenWorldCache",
    "SHaRC": "SHaRC",
    "Kajiya": "Kajiya",
    "Kajiya-RTDGI": "KajiyaCacheRTDGI",
    "SurfelGI": "SurfelGI",
}


scene = os.environ.get("FALCOR_START_SCENE")
matched = scene in ("SponzaUE", "SponzaUELambert")


def create_preview_graphs():
    directory = Path(__file__).parent
    presets = {}
    if matched:
        ue = runpy.run_path(str(directory / "SponzaUE.py"))
        presets = ue["graphs"]
    graphs = {}
    for renderer, name in RENDERERS.items():
        if renderer in presets:
            graphs[name] = presets[renderer]
            if renderer == "WorldCache":
                graphs[name].name = name
        else:
            graphs[name] = runpy.run_path(str(directory / (name + ".py")))[name]
            if matched:
                ue["configure_preview_backend"](graphs[name], name)
    if "PTZeroEV" in presets:
        graphs["PTZeroEV"] = presets["PTZeroEV"]
    return graphs


graphs = create_preview_graphs()
if scene in ("Cornell", "CornellLambert"):
    cornell_setup = runpy.run_path(str(Path(__file__).parent / "scenes/cornell_rtxgi.py"))
    for name in ("RTXGIDDGI", "DDGIKajiyaRTDGI"):
        cornell_setup["configure_graph"](graphs[name])
    for graph in graphs.values():
        cornell_setup["configure_display"](graph)
if matched or scene in ("Sponza", "SponzaLambert"):
    sponza_setup = runpy.run_path(str(Path(__file__).parent / "scenes/sponza_rtxgi.py"))
    for name in ("RTXGIDDGI", "DDGIKajiyaRTDGI"):
        sponza_setup["configure_graph"](graphs[name])
if scene in ("Sponza", "SponzaLambert"):
    for graph in graphs.values():
        graph.updatePass("Display", {"autoExposure": False, "useSceneMetadata": False,
            "operator": "Aces", "filmSpeed": 100.0, "fNumber": 1.0, "shutter": 1.0})
if scene in ("EmeraldSquare", "EmeraldSquareLambert"):
    emerald_setup = runpy.run_path(str(Path(__file__).parent / "scenes/emerald_rtxgi.py"))
    for name in ("RTXGIDDGI", "DDGIKajiyaRTDGI"):
        emerald_setup["configure_graph"](graphs[name])
    for graph in graphs.values():
        emerald_setup["configure_display"](graph)
renderer = os.environ.get("FALCOR_START_RENDERER", "WorldCache" if matched else "PathTracer")
initial_graph = RENDERERS.get(renderer, "PTReference")
if "m" in globals():
    source = os.environ.get("FALCOR_PREVIEW_SCENE")
    if source and hasattr(m, "configureSceneVariant"):
        variant = str(Path(__file__).parent / "scenes/PreviewFloorMirror.pyscene")
        off, on = (variant, source) if scene == "SponzaUE" else (source, variant)
        m.configureSceneVariant("Floor mirror", off, on)
    for graph in graphs.values():
        m.addGraph(graph)
    m.setActiveGraph(graphs[initial_graph])
    m.clock.pause()
