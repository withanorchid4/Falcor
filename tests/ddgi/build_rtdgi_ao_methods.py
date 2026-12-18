"""Compare two RTDGI AO methods, with a separate full Screen Probe control.

Run ao_visual_capture.py with AO_VISUAL_METHODS=1 for each job in a fresh
capture directory. Pass that directory and the matching PT directory here.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "docs/images/rtdgi-ao-methods"
TAGS = ("rtdgi-on", "rtdgi-lumen", "lumen-on", "rtdgi-off", "lumen-off")
ERROR_COLORS = ["#10152c", "#3f3178", "#983e82", "#db515b", "#fa9a39", "#fff4ae"]
DELTA_COLORS = ["#18c6cb", "#157287", "#172032", "#a64b38", "#ff9b4d"]
ERROR_LIMIT, DELTA_LIMIT = .12, .03


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def display(rgb, exposure):
    x = np.maximum(rgb * exposure, 0)
    x = x / (1 + x)
    return np.where(x <= .0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - .055)


def heat(values, colors, limit, signed=False):
    t = (values / limit + 1) * .5 if signed else values / limit
    stops = np.linspace(0, 1, len(colors))
    palette = np.array([list(bytes.fromhex(c[1:])) for c in colors])
    return Image.fromarray(np.stack([np.interp(t, stops, c) for c in palette.T], -1).round().astype(np.uint8))


def font(size):
    return ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", size)


def chart(job, images, errors, crop=False, assets=ASSETS):
    # In the upper row the same PT reference sits between the two RTDGI variants.
    x, y, w, h = job["roi"]
    roi = (x, y, x+w, y+h)
    width = 780 if crop else 1280
    height = round(width*h/w) if crop else 720
    gap, bar = round(width*.012), round(width*.078)
    canvas = Image.new("RGB", (3*width+4*gap, 2*height+3*bar+3*gap), "#101724")
    draw = ImageDraw.Draw(canvas)
    white = "#f4f7fa"

    def label(column, row, title, color=white):
        cx = gap + column*(width+gap) + width//2
        cy = gap + row*(height+bar) + bar//2
        draw.text((cx, cy), title, fill=color, font=font(round(.037*width)), anchor="mm")

    def put(column, row, im):
        if crop:
            im = im.crop(roi).resize((width, height), Image.Resampling.LANCZOS)
        canvas.paste(im, (gap+column*(width+gap), gap+bar+row*(bar+height)))

    for i, (tag, title) in enumerate(zip(("rtdgi-on", "pt", "rtdgi-lumen"),
                                          ("RTDGI + Kajiya AO", "PT Reference", "RTDGI + Lumen AO"))):
        label(i, 0, title, "#ffe4a3" if i == 1 else white)
        put(i, 0, Image.fromarray(np.rint(images[tag]*255).astype(np.uint8)))
    for i, tag in [(0, "rtdgi-on"), (2, "rtdgi-lumen")]:
        label(i, 1, ("Kajiya AO" if i == 0 else "Lumen AO")+"  ·  与 PT 的误差")
        put(i, 1, heat(errors[tag], ERROR_COLORS, ERROR_LIMIT))
    label(1, 1, "换用 Lumen AO 后的误差变化")
    put(1, 1, heat(errors["rtdgi-lumen"] - errors["rtdgi-on"], DELTA_COLORS, DELTA_LIMIT, True))
    for i in range(3):
        center = gap + i*(width+gap) + width//2
        baseline = canvas.height - gap - bar//2
        colors = DELTA_COLORS if i == 1 else ERROR_COLORS
        ww = round(width*.44)
        strip = heat(np.linspace(0, 1, ww)[None, :], colors, 1).resize((ww, round(width*.019)))
        canvas.paste(strip, (center-ww//2, baseline-strip.height//2))
        left, right = ("更接近 PT", "更偏离 PT") if i == 1 else ("误差小", "误差大")
        for side, txt in [(-1, left), (1, right)]:
            draw.text((center+side*(ww//2+gap), baseline), txt, font=font(round(width*.029)),
                      anchor="rm" if side == -1 else "lm", fill=white)
    suffix = "-detail" if crop else "-full"
    canvas.save(assets / (job["id"] + suffix + ".png"))


def control(job, images, errors):
    width, height = 1280, 720
    canvas = Image.new("RGB", (3*width+64, 2*height+200), "#101724")
    draw = ImageDraw.Draw(canvas)
    for i, (tag, title) in enumerate(zip(("rtdgi-on", "pt", "lumen-on"),
                                         ("RTDGI + Kajiya AO", "PT Reference", "Screen Probe Gather + Lumen AO"))):
        x = 16 + i*(width+16)
        draw.text((x+640, 48), title, fill="#f4f7fa", font=font(48), anchor="mm")
        canvas.paste(Image.fromarray(np.rint(images[tag]*255).astype(np.uint8)), (x, 96))
        if i == 1:
            delta = errors["lumen-on"] - errors["rtdgi-on"]
            im = heat(delta, DELTA_COLORS, DELTA_LIMIT, True)
            text = "青色偏向 Screen Probe    /    橙色偏向 RTDGI"
        else:
            im = heat(errors[tag], ERROR_COLORS, ERROR_LIMIT)
            text = "与 PT 的误差    /    暗紫小，亮黄大"
        draw.text((x+640, 860), text, fill="#f4f7fa", font=font(42), anchor="mm")
        canvas.paste(im, (x, 904))
    canvas.save(ASSETS / (job["id"] + "-gathers.png"))

def compare(capture, references, job, metadata):
    name = job["id"]
    folder = capture / name
    manifest = read(folder / "complete.json")
    assert manifest["backend"] == "LumenWorldCache" and manifest["hitLighting"] == "CommonCache"
    assert manifest["resolution"] == metadata["resolution"] == [1280, 720]
    assert manifest["averagedFrames"] == 32 and manifest["frozenCacheUpdates"] == 4096
    records = {r["tag"]: r for r in manifest["records"]}
    assert set(records) == set(TAGS)
    for tag, record in records.items():
        props = record["properties"]
        assert not props["updateEnabled"] and record["stats"]["worldCacheUpdates"] == manifest["frozenCacheUpdates"]
        assert props["gatherLightingMode"] == "CommonCache"
        assert props["finalGatherMode"] == ("KajiyaRTDGI" if tag.startswith("rtdgi") else "LumenScreenProbeGather")
        frame = "kajiyaRTDGIFrame" if tag.startswith("rtdgi") else "lumenScreenProbeFrame"
        assert record["stats"][frame] == 544
        assert props["kajiyaRTDGITemporalPermutations"]
        assert props["kajiyaRTDGIAOMethod"] == ("Lumen" if tag == "rtdgi-lumen" else "Kajiya")
        assert props["kajiyaRTDGIAO" if tag.startswith("rtdgi") else "lumenScreenProbeAO"] == (not tag.endswith("off"))
    reference = next(r for r in metadata["records"] if r["view"] == name)
    assert reference["camera"] == job["camera"] and metadata["scene"] == job["scene"]
    with np.load(references / (name + "-pt.npz")) as pt, np.load(folder / "geometry.npz") as fg:
        np.testing.assert_array_equal(pt["position"], fg["position"])
        valid = pt["position"][..., 3] > 0
        raw = {"pt": pt["color"]}
    indirect, pre, ao = {}, {}, {}
    for tag in TAGS:
        with np.load(folder / (tag + ".npz")) as data:
            raw[tag] = data["color"]
            indirect[tag] = data["indirect"]
            if "preComposite" in data:
                pre[tag] = data["preComposite"]
            if "ao" in data:
                ao[tag] = data["ao"]
                assert 0 <= ao[tag].min() < .95 and ao[tag].max() <= 1.001
    assert all(np.isfinite(im).all() for im in raw.values())
    direct = {tag: raw[tag] - indirect[tag] for tag in TAGS}
    matching = np.all(pre["rtdgi-off"] == pre["rtdgi-lumen"], axis=-1)
    images = {tag: display(rgb, job["exposure"]) for tag, rgb in raw.items()}
    errors = {tag: np.abs(images[tag]-images["pt"]).mean(axis=-1) for tag in TAGS}
    for e in errors.values():
        e[~valid] = 0.
    x, y, w, h = job["roi"]
    roi = np.zeros_like(valid)
    roi[y:y+h, x:x+w] = True
    metrics = {}
    for key, mask in [("all", valid), ("detail", valid & roi), ("occluded", valid & (ao["rtdgi-lumen"] < .8))]:
        metrics[key] = {tag: float(e[mask].mean()) for tag, e in errors.items()}
    metrics["linearMAE"] = {tag: float(np.abs(raw[tag]-raw["pt"])[valid].mean()) for tag in TAGS}
    metrics["directMaxDelta"] = {tag: float(np.abs(direct[tag]-direct["rtdgi-off"]).max()) for tag in TAGS}
    metrics["preCompositeIdenticalFraction"] = float(matching.mean())
    metrics["occlusionMAEvsLSP"] = float(np.abs(ao["lumen-on"] - ao["rtdgi-lumen"])[valid].mean())
    assert metrics["preCompositeIdenticalFraction"] == 1., "AO must leave unoccluded RTDGI intact"
    assert metrics["directMaxDelta"]["rtdgi-lumen"] < 2e-5, "Unexpected direct-light change"
    metrics["cacheUpdates"] = manifest["frozenCacheUpdates"]
    metrics["maxPositionError"] = 0.
    print(name, json.dumps(metrics, indent=2), flush=True)
    chart(job, images, errors)
    chart(job, images, errors, True)
    control(job, images, errors)
    return metrics


def main(capture, references):
    ASSETS.mkdir(exist_ok=True, parents=True)
    metadata = read(references / "pt-complete.json")
    assert metadata["withinBudget"] and metadata["totalWallSeconds"] <= 300
    for filename, digest in metadata["sourceHashes"].items():
        assert hashlib.sha256((ROOT / filename).read_bytes()).hexdigest() == digest
    results = {}
    for job in read(capture / "jobs.json"):
        results[job["id"]] = compare(capture, references, job, metadata)
    (capture / "comparison.json").write_text(json.dumps(results, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("references", type=Path)
    args = parser.parse_args()
    main(args.capture, args.references)
