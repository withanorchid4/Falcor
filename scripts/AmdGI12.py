"""AMD GI-1.2 diffuse core: native full-resolution screen-probe SH interpolation.
Official HAS_OCCLUSION-disabled path (no SSGI/bent-normal producer). No native
reflections/denoiser. Static geometry only; previous animated vertices unsupported.
common_fg=True explicitly selects the old shared FG comparison, not native output.
"""
from falcor import *


def render_graph_AmdGI12(bucket_bits=14, tile_bits=4, common_fg=False):
    g = RenderGraph("AmdGI12")
    g.addPass(createPass("GBufferRT", {"samplePattern": "Center", "useAlphaTest": True, "useDOF": False}), "Visibility")
    g.addPass(createPass("RTXGIDDGI", {"amdGI12": True,
        "amdGI12NativeGather": not common_fg,
        "amdGI12BucketBits": bucket_bits, "amdGI12TilesPerBucketBits": tile_bits,
        "amdGI12Resampling": False, "amdGI12Multibounce": True, "amdGI12Feedback": False,
        "commonCacheGather": True, "gatherDiffuse": True, "gatherSpecular": False,
        "finalGather": common_fg, "halfResolutionGather": False, "useRTXDI": False}), "WorldCache")
    g.addPass(createPass("AccumulatePass", {"enabled": True, "precisionMode": "Single"}), "Accumulate")
    g.addPass(createPass("ToneMapper", {"autoExposure": False}), "Display")
    g.addEdge("Visibility.vbuffer", "WorldCache.vbuffer")
    g.addEdge("Visibility.viewW", "WorldCache.viewW")
    g.addEdge("WorldCache.color", "Accumulate.input")
    g.addEdge("Accumulate.output", "Display.src")
    g.markOutput("Display.dst")
    return g
