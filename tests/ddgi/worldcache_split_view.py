"""Headless D3D12 smoke test. Pass the Falcor runtime directory and a capture directory."""
import json
import struct
import zlib
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
runtime, output = (Path(p).resolve() for p in sys.argv[1:3])
sys.path[:0] = [str(runtime / "python"), str(root / "build/parity-python")]
import numpy as np
from falcor import DeviceType, Logger, Testbed, float3

Logger.outputs = Logger.OutputFlags.Console
Logger.verbosity = Logger.Level.Error
output.mkdir(parents=True, exist_ok=True)
w, h = 1024, 512
t = Testbed(width=w, height=h, create_window=False, device_type=DeviceType.D3D12)
t.show_ui = False
t.clock.pause()
t.load_scene(root / "scripts/scenes/SponzaLambert.pyscene")
t.scene.animated = False
camera = t.scene.camera
camera.animated = False
camera.position = float3(-8.192, 1.6, 0)
camera.target = float3(0, 2.5, 0)
camera.up = float3(0, 1, 0)
camera.aspectRatio, camera.frameHeight, camera.focalLength = w / h, 24., 18.
g = t.create_render_graph("WorldCacheSplit")
g.create_pass("Visibility", "GBufferRT", {"samplePattern":"Center", "useAlphaTest":True, "useDOF":False})
p = g.create_pass("GI", "RTXGIDDGI", {
    "worldCache": True, "worldCacheSplitView": True, "worldCacheViewB":camera.position,
    "worldCacheTargetB":camera.target, "worldCacheFirstRadius":2.56, "worldCacheResolution":80,
    "cacheIndirectOnly":True, "halfResolutionGather":False, "finalGather":True,
    "gatherDiffuse":True, "gatherSpecular":False, "useRTXDI":False, "restirGather":False,
})
for c in ["vbuffer", "viewW"]:
    g.add_edge("Visibility." + c, "GI." + c)
acc = g.create_pass("Acc", "AccumulatePass", {"enabled":True, "autoReset":True, "precisionMode":"Single"})
g.add_edge("GI.color", "Acc.input")
g.create_pass("Display", "ToneMapper", {"autoExposure":False, "useSceneMetadata":False, "operator":"Aces",
                                      "filmSpeed":100., "fNumber":1., "shutter":1., "outputFormat":"RGBA8UnormSrgb"})
g.add_edge("Acc.output", "Display.src")
g.mark_output("Display.dst")
g.mark_output("Acc.output")
g.mark_output("GI.indirect")
g.mark_output("GI.unfilteredColor")
t.render_graph = g

def pixels(channel):
    v = np.asarray(g.get_output(channel).to_numpy())[...,:3].astype(np.float32)
    assert np.isfinite(v).all()
    return v

def save_display(path):
    # Encode the GPU's sRGB output bytes directly. Falcor's embedded Python has no Pillow.
    def chunk(tag, payload):
        return struct.pack(">I",len(payload)) + tag + payload + struct.pack(">I",zlib.crc32(tag+payload))
    rgba = g.get_output("Display.dst").to_numpy().view(np.uint8).reshape(h,w,4)
    rows = b"".join(b"\0"+row.tobytes() for row in rgba)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,6,0,0,0))
                     + chunk(b"IDAT",zlib.compress(rows)) + chunk(b"IEND",b""))

records = []
def run(name, n):
    for _ in range(n):
        t.frame()
    stats = dict(p.stats)
    data = {k:int(v) for k,v in stats.items() if k.startswith("splitFine") or k=="worldCacheUpdates"}
    data["accumulated"] = int(acc.accumulatedFrameCount)
    image = pixels("Acc.output")
    indirect = pixels("GI.indirect")
    data["indirect"] = [float(i.mean()) for i in np.split(indirect, 2, axis=1)]
    print(name, data, flush=True)
    assert min(data["indirect"]) > 0
    assert image.max() > 0
    save_display(output / (name+".png"))
    records.append(dict(name=name, **data))
    (output/"stats.json").write_text(json.dumps(records,indent=2))
    return data

same = run("same", 64)
assert same["splitFineA"] == same["splitFineB"] == same["splitFineShared"] > 0
left, right = np.split(pixels("GI.unfilteredColor"), 2, axis=1)
print("coincident direct mean abs diff", float(np.abs(left-right).mean()), flush=True)
assert np.abs(left-right).mean() < .01 * max(.01, left.mean())
# 16.384 m / 0.064 m = 256 cells, exactly one wrap of the single-view key.
p.set_properties({"worldCacheViewB":float3(8.192,1.6,0)})
far = run("apart", 128)
assert far["worldCacheUpdates"] == same["worldCacheUpdates"] + 128
assert min(far["splitFineA"],far["splitFineB"],far["splitFineHistory"]) > 0 and far["splitFineShared"] == 0
p.set_properties({"worldCacheViewB":camera.position})
back = run("rejoin", 1)
assert back["splitFineA"] == back["splitFineB"] == back["splitFineShared"] > 0
assert back["splitFineHistory"] > 0 and back["worldCacheUpdates"] == far["worldCacheUpdates"]+1
# Move both cameras after restoring the default radius. No reset on movement.
p.set_properties({"worldCacheFirstRadius":5.12, "worldCacheTargetB":float3(-10,2.5,0)})
for i in range(64):
    camera.position = float3(-8.192-i*.01, 1.6, 0)
    p.set_properties({"worldCacheViewB":float3(-8.192+(i+1)*.256,1.6,0)})
    t.frame()
    assert int(p.stats["worldCacheUpdates"]) == i+1
moving = run("moving", 1)
assert min(moving["splitFineA"],moving["splitFineB"],moving["splitFineHistory"]) > 0
stable = run("default", 512)
assert stable["worldCacheUpdates"] == 577 and stable["splitFineShared"] == 0
assert stable["accumulated"] >= 512
p.set_properties({"worldCacheViewB":float3(-5,1.6,0), "worldCacheTargetB":float3(5,2.5,0)})
near = run("partial", 96)
assert 0 < near["splitFineShared"] < min(near["splitFineA"], near["splitFineB"])
assert near["worldCacheUpdates"] == 673 and near["accumulated"] <= 96
p.set_properties({"worldCacheSplitView":False})
assert run("single", 4)["worldCacheUpdates"] == 4
print("PASS", flush=True)
