"""Two pinhole views, one WorldCache update per frame. Intended for SponzaLambert."""
from falcor import *


def render_graph_LumenWorldCacheSplit():
    g = RenderGraph("LumenWorldCacheSplit")
    g.addPass(createPass("GBufferRT", {"samplePattern":"Center", "useAlphaTest":True, "useDOF":False}), "Visibility")
    g.addPass(createPass("RTXGIDDGI", {
        "worldCache":True, "worldCacheSplitView":True, "cacheIndirectOnly":True,
        "worldCacheViewB":float3(9, 1.6, 0), "worldCacheTargetB":float3(-8, 2.5, 0),
        "finalGather":True, "halfResolutionGather":False, "gatherDiffuse":True,
        "gatherSpecular":False, "useRTXDI":False, "restirGather":False,
    }), "WorldCache")
    for channel in ("vbuffer", "viewW"):
        g.addEdge("Visibility."+channel, "WorldCache."+channel)
    # The scene motion vectors cover A only. Use static accumulation, never reproject across the seam.
    g.addPass(createPass("AccumulatePass", {"enabled":True, "autoReset":True, "precisionMode":"Single",
                                           "temporalReprojection":False}), "Accumulate")
    g.addPass(createPass("ToneMapper", {"autoExposure":False}), "Display")
    g.addEdge("WorldCache.color", "Accumulate.input")
    g.addEdge("Accumulate.output", "Display.src")
    g.markOutput("Display.dst")
    return g


LumenWorldCacheSplit = render_graph_LumenWorldCacheSplit()
if "m" in globals():
    m.addGraph(LumenWorldCacheSplit)
