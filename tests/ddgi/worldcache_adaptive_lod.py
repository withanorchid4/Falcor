"""Reproduce Lumen World Cache adaptive LOD experiments without tracing new PT paths.

Run from the repository root with the Falcor Release Python. --test score only needs
NumPy and flip_evaluator. Existing matching PT captures are required.
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
BIN = BUILD / "windows-vs2022/bin/Release"
REF = BUILD / "three-indirect-cache-comparison"
VIEWS = BUILD / "ao-sponza-pt-20261214"
PARSER = argparse.ArgumentParser(description=__doc__)
PARSER.add_argument("--out", type=Path, default=BUILD / "adaptive-lod")
PARSER.add_argument("--half", action="store_true", help="Include half-resolution gather and DDGIReconstruct in timing.")
PARSER.add_argument("--test", choices=["main", "views", "half", "timing", "cold", "motion", "sweep", "pure_sweep",
                                      "radii", "smoke", "score"],
                    default="main")
ARGS = PARSER.parse_args()
if ARGS.test == "score":
    sys.path.insert(0, str(BUILD / "final-gather-python"))
else:
    sys.path[:0] = [str(BIN / "python"), str(BUILD / "parity-python")]
import numpy as np

OUT = ARGS.out
OUT.mkdir(parents=True, exist_ok=True)
MODES = ["original", "near", "subdivide", "adaptive", "indirect"]
RADII = [33., 5.12, 31.]
LUMA = np.array([.2126, .7152, .0722])


def reference(view):
    if view == "pillar":
        pt = (149 * np.load(REF / "pt0.npy") + 148 * np.load(REF / "pt1.npy")) / 297
        return pt, np.load(REF / "ptPos.npy")
    with np.load(VIEWS / (view + "-pt.npz")) as data:
        return data["color"][..., :3], data["position"][..., :3]


def masks(position):
    x, y, z = position.transpose(2, 0, 1)
    plane = (x > -2.22) & (x < -2.2)
    return [plane & (z > left) & (z < right) & (y > bottom) & (y < top)
            for left, right, bottom, top in [(1.58, 1.64, 5.563, 5.6), (1.67, 1.76, 5.563, 5.6),
                                             (1.58, 1.64, 5.63, 5.695), (1.505, 1.535, 5.563, 5.65)]]


def luminance(image, regions):
    return [round(float((image[m] @ LUMA).mean()), 6) for m in regions]


def record(kind, **data):
    line = json.dumps(data)
    with (OUT / (kind + ".jsonl")).open("a", encoding="utf-8") as file:
        print(line, file=file)
    print(kind, line[:340], flush=True)


def score():
    import flip_evaluator as flip
    shadow = {}
    for path in sorted(OUT.glob("*__*.npy")):
        view, resolution, radius, mode = path.stem.split("__")
        pt, position = reference(view)
        valid = np.linalg.norm(position, axis=-1) > 0
        image = np.load(path)
        # One fixed exposure sweep shared by all variants.
        params = dict(ppd=67, tonemapper="ACES", startExposure=-2.468306064605713,
                      stopExposure=5.897754192352295, numExposures=9)
        error, _, _ = flip.evaluate(np.maximum(pt, 0), np.maximum(image, 0),
                                    "HDR", applyMagma=False, parameters=params)
        metrics = dict(flip=float(error[valid].mean()), mse=float(np.mean((image[valid]-pt[valid])**2)))
        if view == "pillar":
            metrics.update(roi=luminance(image, masks(position)), cropFlip=float(error[62:134, 1405:1537].mean()))
            if resolution == "full" and radius == "33.0":
                shadow[mode] = abs(metrics["roi"][0] - luminance(pt, masks(position))[0])
        record("scores", view=view, resolution=resolution, radius=radius, mode=mode, **metrics)
    if {"original", "adaptive", "subdivide"} <= shadow.keys():
        assert shadow["original"] > .15, "Original leak was not reproduced"
        assert shadow["subdivide"] < .08 and shadow["adaptive"] < .05, shadow


def options(mode, radius):
    return dict(cacheIndirectOnly=mode == "indirect", worldCacheFirstRadius=radius,
                worldCacheNearHitCells=float(mode == "near"), worldCacheAdaptiveLOD=mode in ("subdivide", "adaptive"),
                worldCacheMixedVariance=0. if mode == "subdivide" else .2, worldCacheAdaptiveLevels=5,
                worldCacheDirectVariance=.035, worldCacheNormalVariance=.04, worldCacheAdaptiveMinCell=.016,
                gatherRayStats=False)


def make_graph(testbed, half):
    graph = testbed.create_render_graph("WorldCacheLOD")
    graph.create_pass("Visibility", "GBufferRT", dict(samplePattern="Center", useAlphaTest=True, useDOF=False))
    gi = graph.create_pass("GI", "RTXGIDDGI", dict(worldCache=True, halfResolutionGather=half,
        finalGather=True, commonCacheGather=True, gatherDiffuse=True, gatherSpecular=False,
        useRTXDI=False, restirGather=False, worldCacheResolution=80))
    for channel in ["vbuffer", "viewW", "mvec"]:
        graph.add_edge("Visibility." + channel, "GI." + channel)
    output = "GI.color"
    if half:
        graph.create_pass("Reconstruct", "DDGIReconstruct", {"completedColorKey": "GI.completedColor"})
        graph.add_edge(output, "Reconstruct.completedColor")
        for lobe in ["diffuse", "specular"]:
            graph.add_edge("GI." + lobe + "RadianceHitDist", "Reconstruct." + lobe)
            graph.add_edge("GI." + lobe + "Reflectance", "Reconstruct." + lobe + "Reflectance")
        graph.add_edge("GI.unfilteredColor", "Reconstruct.direct")
        graph.add_edge("Visibility.normW", "Reconstruct.normal")
        graph.add_edge("Visibility.linearZ", "Reconstruct.depth")
        output = "Reconstruct.color"
    acc = graph.create_pass("Acc", "AccumulatePass", dict(enabled=True, autoReset=False, precisionMode="Single"))
    graph.add_edge(output, "Acc.input")
    for channel in ["Acc.output", "Visibility.posW", "GI.unfilteredColor"]:
        graph.mark_output(channel)
    graph.create_pass("Display", "ToneMapper", dict(autoExposure=False, useSceneMetadata=False,
        operator="Aces", filmSpeed=100., fNumber=1., shutter=1., outputFormat="RGBA32Float"))
    graph.add_edge("Acc.output", "Display.src")
    graph.mark_output("Display.dst")
    testbed.render_graph = graph
    return graph, gi, acc


def render():
    os.environ["PATH"] = str(BIN) + os.pathsep + os.environ["PATH"]
    from falcor import DeviceType, Logger, Testbed, float3
    Logger.outputs = Logger.OutputFlags.Console
    Logger.verbosity = Logger.Level.Error
    test = ARGS.test
    half = test == "half" or (test == "timing" and ARGS.half)
    width, height = (1280, 720) if test == "views" else (1920, 988)
    t = Testbed(width=width, height=height, create_window=False, device_type=DeviceType.D3D12)
    t.show_ui = False
    t.clock.pause()
    t.load_scene(ROOT / "scripts/scenes/SponzaLambert.pyscene")
    t.scene.animated = False
    camera = t.scene.camera
    camera.animated = False
    theta, pitch = -.262, -.128
    eye = np.array([-7.515, 3.903, -.064])
    direction = np.array([math.cos(theta)*math.cos(pitch), math.sin(pitch), math.sin(theta)*math.cos(pitch)])
    jobs = [dict(id="pillar", camera=dict(position=eye, target=eye+direction, focal=18.44))]
    if test == "views":
        jobs = json.loads((VIEWS / "jobs.json").read_text(encoding="utf-8-sig"))
    graph, gi, acc = make_graph(t, half)

    def frames(n):
        for _ in range(n):
            t.frame()

    def read(channel="Acc.output"):
        image = np.asarray(graph.get_output(channel).to_numpy())[..., :3].astype(np.float32)
        assert np.isfinite(image).all(), channel
        return image

    def set_pose(pose, offset=0.):
        shift = np.array([0., 0., offset])
        camera.position = float3(*(np.array(pose["position"])+shift))
        camera.target = float3(*(np.array(pose["target"])+shift))
        camera.up = float3(0, 1, 0)
        camera.aspectRatio = width/height
        camera.frameHeight = 24.
        camera.focalLength = pose["focal"]

    def measure():
        profiler = t.profiler
        profiler.enabled = True
        frames(16)
        profiler.start_capture()
        frames(256)
        events = profiler.end_capture()["events"]
        profiler.enabled = False
        keys = {"RenderGraphExe::execute()", "WorldCacheUpdate", "PrimaryShading", "Backprop", "CacheUpdate"}
        times = {k.split("/")[-2]: v["records"] for k, v in events.items()
                 if k.endswith("/gpu_time") and k.split("/")[-2] in keys | {"AdaptiveRefine"}}
        assert keys <= times.keys()
        return {key: [float(np.mean(v)), float(np.median(v)), float(np.percentile(v, 95)), len(v)]
                for key, v in times.items()}

    for job in jobs:
        view, pose = job["id"], job["camera"]
        set_pose(pose)
        frames(4)
        pt, position = reference(view)
        rendered = read("Visibility.posW")
        delta = np.max(np.abs(position - rendered), axis=-1)
        print("Position check", view, float(delta.max()), float(np.mean(delta > 1e-5)), flush=True)
        assert delta.max() < 1e-5, "Reference view mismatch"
        regions = masks(position) if view == "pillar" else []
        if regions:
            assert [m.sum() for m in regions] == [35, 55, 140, 70]
            assert luminance(read("GI.unfilteredColor"), regions)[0] == 0.
            print("PT", luminance(pt, regions), flush=True)

        if test == "smoke":
            graph.mark_output("GI.surfaceCache")
            for mode in ["adaptive", "original", "adaptive"]:
                gi.set_properties({**options(mode, 33.), "hashCacheDebugView": True, "gatherRayStats": True})
                frames(64)
                stats = dict(gi.stats)
                assert stats["worldCacheAdaptiveLOD"] == (mode == "adaptive")
                if mode == "adaptive":
                    assert stats["adaptiveChildren"] > 0 and stats["adaptiveSplit"] > 0
                assert np.any(read("GI.surfaceCache") > 0.)
                evaluation = gi.evaluateWorldCache(2, 64, 36, 0).to_numpy()
                assert np.isfinite(evaluation).all() and np.any(evaluation[..., :3] > 0.)
                assert gi.benchmarkCacheQueries(64, 36, 1, 0, 2, 3, 1)["validQueries"] > 0
                print("Debug view", mode, stats.get("hashDebugCell"), flush=True)
            graph.unmark_output("GI.surfaceCache")
            gi.set_properties(dict(hashCacheDebugView=False, updateEnabled=False))
            frames(4)
            frozen = gi.stats["worldCacheUpdates"]
            frames(10)
            assert gi.stats["worldCacheUpdates"] == frozen
            gi.set_properties(dict(updateEnabled=True, gatherRayStats=False))
            for fg in ["KajiyaRTDGI", "LumenScreenProbeGather", "ScreenProbeGather", "Traditional"]:
                gi.set_properties(dict(finalGatherMode=fg))
                acc.reset()
                frames(16)
                assert read().mean() > 0.001 and gi.stats["worldCacheAdaptiveLOD"]
                print("Gather", fg, flush=True)
            gi.set_properties(dict(worldCacheNearHitCells=1., gatherRayStats=True))
            frames(32)
            assert gi.stats["worldCacheNearHits"] > 0
            gi.set_properties(dict(cacheIndirectOnly=True))
            frames(8)
            assert not gi.stats["worldCacheAdaptiveLOD"]
            print("Smoke PASS", flush=True)
        elif test == "timing":
            # Alternating order compensates for warmup and clock drift.
            for i, order in enumerate([MODES, MODES[::-1], MODES[2:] + MODES[:2]]):
                for mode in order:
                    for radius in (RADII[:2] if i != 1 else RADII[:2][::-1]):
                        gi.set_properties(options(mode, radius))
                        gi.reset()
                        frames(192)
                        record("timing-half" if half else "timing", run=i, mode=mode, radius=radius, times=measure())
        elif test in ["cold", "motion"]:
            for mode in MODES:
                for radius in RADII[:2]:
                    gi.set_properties(options(mode, radius))
                    trials = []
                    for _ in range(6):
                        gi.reset()
                        if test == "motion":
                            set_pose(pose, 1.5)
                            frames(96)
                            for n in range(32, -1, -1):
                                set_pose(pose, n*1.5/32)
                                t.frame()
                        bins = []
                        for _ in range(16):
                            acc.reset()
                            frames(4)
                            bins.append(luminance(read(), regions))
                        trials.append(bins)
                    record(test, mode=mode, radius=radius, bins=np.mean(trials, axis=0).round(6).tolist())
        elif test == "radii":
            # Shift the grid boundary through the same sun-shadow transition. Keep
            # an identical reference and measure nearby dark areas independently.
            for mode in ["original", "subdivide", "adaptive", "indirect"]:
                for radius in [5.12, 10.24, 20.48, *[30 + i / 4 for i in range(17)], 40., 50.]:
                    gi.set_properties(options(mode, radius))
                    gi.reset()
                    frames(192)
                    acc.reset()
                    frames(384)
                    record(test, radius=radius, mode=mode, roi=luminance(read(), regions))
        elif test in ("sweep", "pure_sweep"):
            for radius in RADII[:2]:
                for depth, direct, normal in ([(d, .035, .04) for d in range(1, 7)]
                                               + [(5, .035, 0.), (5, 0., .04), (5, 0., 0.)]):
                    config = options("adaptive" if test == "sweep" else "subdivide", radius)
                    config.update(worldCacheAdaptiveLevels=depth, worldCacheDirectVariance=direct,
                                  worldCacheNormalVariance=normal, gatherRayStats=True)
                    gi.set_properties(config)
                    gi.reset()
                    frames(192)
                    acc.reset()
                    frames(384)
                    a = read()
                    stats = dict(gi.stats)
                    record(test, radius=radius, depth=depth, direct=direct, normal=normal,
                           roi=luminance(a, regions), children=stats["adaptiveChildren"],
                           split=stats["adaptiveSplit"], failures=stats["adaptiveInsertFailures"])
                    if direct == normal == 0.:
                        assert stats["adaptiveChildren"] == stats["adaptiveSplit"] == 0
        else:
            for mode in MODES:
                for radius in (RADII if test == "main" else RADII[:2]):
                    gi.set_properties({**options(mode, radius), "gatherRayStats": True})
                    gi.reset()
                    frames(192)
                    acc.reset()
                    frames(512)
                    image = read()
                    name = "__".join([view, "half" if half else "full", str(radius), mode])
                    np.save(OUT / (name + ".npy"), image)
                    memory = gi.cacheResourceStats["algorithmBytes"] / 2**20
                    counters = ["worldCacheGatherHits", "worldCacheNearHits", "worldCacheGatherMisses",
                                "gatherShadowRays", "adaptiveParents", "adaptiveSplit", "adaptiveChildren",
                                "adaptiveInsertFailures"]
                    samples = []
                    for _ in range(16):
                        t.frame()
                        stats = dict(gi.stats)
                        samples.append([stats.get(key, 0) for key in counters])
                    values = dict(zip(counters, np.mean(samples, axis=0).tolist()))
                    record("images", name=name, roi=luminance(image, regions), MiB=memory, **values)


if __name__ == "__main__":
    if ARGS.test == "score":
        score()
    else:
        render()
