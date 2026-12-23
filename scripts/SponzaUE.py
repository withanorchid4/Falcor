"""Matched Sponza views. The PT display adjustment never enters the linear buffers."""
import os
from pathlib import Path
import runpy


def configure_display(graph, stops=0.0):
    graph.updatePass("Display", {
        "autoExposure": False, "useSceneMetadata": False, "operator": "Gamma22",
        "filmSpeed": 100.0, "fNumber": 1.0, "shutter": 1.0, "exposureCompensation": stops,
    })


def configure_gather(graph, pass_name, options):
    # Support switching to either internally filtered gather without rebuilding the graph.
    graph.addEdge("Visibility.mvecW", pass_name + ".mvecW")
    graph.getPass(pass_name).set_properties({
        "finalGather": True, "gatherLightingMode": "CommonCache",
        "reflectionMaxRoughness": 0.4, "lumenScreenProbeAO": False,
        **options,
    })
    accumulation = dict(graph.getPass("Accumulate").properties)
    accumulation["bypassDictionaryKey"] = pass_name + ".internallyFiltered"
    graph.updatePass("Accumulate", accumulation)


def configure_preview_backend(graph, name):
    configure_display(graph)
    if name in ("RTXGIDDGI", "DDGIKajiyaRTDGI"):
        pass_name = "DDGI"
    elif name in ("SHaRC", "Kajiya", "KajiyaCacheRTDGI"):
        pass_name = "WorldCache"
    else:
        return  # Surfel and baked probes have their own lighting passes.
    configure_gather(graph, pass_name, {
        "traditionalReflections": os.environ.get("FALCOR_START_SCENE") == "SponzaUE",
    })


def create_graphs():
    directory = Path(__file__).parent
    lambert = os.environ.get("FALCOR_START_SCENE") == "SponzaUELambert"
    graphs = {}
    factory = runpy.run_path(str(directory / "DDGIAccumulated.py"))["render_graph_DDGIAccumulated"]
    for name, mode in (("WorldCache", "Traditional"), ("LumenScreenProbe", "LumenScreenProbeGather")):
        graph = factory("half", interactive=True, world_cache=True)
        graph.name = "WC_" + mode
        configure_gather(graph, "WorldCache", {
            "finalGatherMode": mode,
            "cacheIndirectOnly": False, "worldCacheFilter": True,
            "worldCacheView": "DiffuseOnly" if lambert else "Reflections",
        })
        configure_display(graph)
        graphs[name] = graph

    pt = runpy.run_path(str(directory / "PTReference.py"))
    # A display-only match estimated on the floor view. Keep a zero-EV control
    # so direct radiometric comparisons can use identical exposure in all modes.
    displays = [("PathTracer", 0.0)] if lambert else [("PathTracer", 0.75), ("PTZeroEV", 0.0)]
    for name, stops in displays:
        graph = pt["PTReference"] if name == "PathTracer" else pt["render_graph_PTReference"]()
        graph.name = "PT_DisplayPlus075EV" if stops else "PT_ZeroEV"
        graph.getPass("PT").set_properties({
            "maxSurfaceBounces": 8, "maxDiffuseBounces": 8, "maxSpecularBounces": 8,
            "primaryLodMode": "RayDiffs",
        })
        configure_display(graph, stops)
        graphs[name] = graph
    return graphs


graphs = create_graphs()
if "m" in globals():
    active = graphs[os.environ.get("FALCOR_START_RENDERER", "WorldCache")]
    if hasattr(m, "setActiveGraph"):
        for graph in graphs.values():
            m.addGraph(graph)
        m.setActiveGraph(active)
        m.clock.pause()
    else:
        m.addGraph(active)  # Testbed.load_render_graph()
