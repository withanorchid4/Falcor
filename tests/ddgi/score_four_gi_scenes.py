"""CPU-only scoring of one four-method GI scene against an exact existing PT EXR.

No Falcor import, rendering, PT work, or reference-noise qualification is performed.
Each complete.json run supplies a method name (list or method-keyed mapping).
Captures are <method>-accum-<frame>.<channel>.0.exr (legacy <method>-<frame>
accepted), plus optional <method>-single.<channel>.0.exr in scene_dir. Timing files
are <method>-timing.json, containing batches with events[scope].records.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build/final-gather-python"))
import numpy as np
import OpenEXR
import flip_evaluator
from PIL import Image, ImageDraw

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float64)
# Keep the historical report's 256 display colors independent of build-time
# plotting packages and their filesystem permissions.
MAGMA = np.asarray(json.loads(Path(__file__).with_name('magma_palette.json').read_text(encoding='utf-8'))['rgb'], dtype=np.float64) / 255.
BACKGROUND = (23, 26, 31)


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_rgb(path):
    """Keep decoded channel precision for geometry's bitwise check."""
    with OpenEXR.File(str(path)) as image:
        channels = image.channels()
        if "RGB" in channels:
            result = channels["RGB"].pixels.copy()
        elif "RGBA" in channels:
            result = channels["RGBA"].pixels[:, :, :3].copy()
        elif all(c in channels for c in "RGB"):
            result = np.stack([channels[c].pixels for c in "RGB"], axis=-1)
        else:
            raise ValueError(f"No RGB channels: {path}")
    if result.ndim != 3 or result.shape[-1] != 3 or not np.isfinite(result).all():
        raise ValueError(f"Invalid/nonfinite RGB image: {path}")
    return np.ascontiguousarray(result)


def assert_bitwise_equal(a, b, label):
    if a.shape != b.shape or a.dtype != b.dtype or a.tobytes() != b.tobytes():
        raise ValueError(f"Geometry not bitwise equal: {label}")


def linear_metrics(test, reference, mask):
    x = test[mask].astype(np.float64)
    r = reference[mask].astype(np.float64)
    mse = float(np.mean(np.square(x - r)))
    power = float(np.mean(np.square(r)))
    mean_ref = float(np.mean(r @ LUMA))
    if power <= 0 or mean_ref <= 0:
        raise ValueError("Reference surface power and mean luminance must be positive")
    return {"mse_linear_hdr": mse,
            "relative_l2": float(np.sqrt(mse / power)),
            "mean_luminance_ratio": float(np.mean(x @ LUMA) / mean_ref)}


def display_rgb(image, exposure):
    v = np.maximum(image.astype(np.float64) * exposure, 0)
    v = np.clip(v * (2.51 * v + .03) / (v * (2.43 * v + .59) + .14), 0, 1)
    v = np.where(v <= .0031308, 12.92 * v, 1.055 * v ** (1 / 2.4) - .055)
    return np.uint8(np.clip(v * 255 + .5, 0, 255))


def heatmap_rgb(values, mask, maximum):
    t = np.clip(values / maximum, 0, 1)
    indices = np.minimum((t * len(MAGMA)).astype(np.int32), len(MAGMA) - 1)
    rgb = np.uint8(np.rint(MAGMA[indices] * 255))
    rgb[~mask] = BACKGROUND
    return rgb


def save_legend(path, title, maximum, units):
    image = Image.new("RGB", (760, 124), "white")
    draw = ImageDraw.Draw(image)
    draw.text((16, 10), title, fill="black")
    ramp = np.linspace(0, maximum, 728)[None, :].repeat(24, axis=0)
    image.paste(Image.fromarray(heatmap_rgb(ramp, np.ones(ramp.shape, bool), maximum)), (16, 36))
    draw.text((16, 66), f"0 {units}", fill="black")
    label = f"{maximum:g} {units} (clipped above)"
    draw.text((744 - draw.textlength(label), 66), label, fill="black")
    draw.rectangle((16, 94, 29, 107), fill=BACKGROUND)
    draw.text((38, 94), "Outside common surface mask", fill="black")
    image.save(path)


def parse_timing(payload):
    """Never add parent/child scopes: aggregate each exact event key alone."""
    batches = payload if isinstance(payload, list) else payload.get("batches", [payload])
    by_scope = {}
    for index, batch in enumerate(batches):
        if not isinstance(batch, dict) or not isinstance(batch.get("events"), dict):
            raise ValueError(f"Timing batch {index} must contain events mapping")
        for scope, event in batch["events"].items():
            if not scope.endswith("/gpu_time"):
                continue
            records = event.get("records", [])
            if len(records) <= 4:
                raise ValueError(f"Timing batch {index}, {scope}: need >4 records")
            values = np.asarray(records, dtype=np.float64)
            if values.ndim != 1 or not np.isfinite(values).all() or (values < 0).any():
                raise ValueError(f"Invalid timing records: batch {index}, {scope}")
            retained = values[4:].tolist()
            by_scope.setdefault(scope, []).append({
                "batch_index": index, "record_count": len(records),
                "discarded_prefix_count": 4, "retained_records_ms": retained,
                "median_ms": statistics.median(retained),
                "min_ms": min(retained), "max_ms": max(retained)})
    if not by_scope:
        raise ValueError("No GPU timing scopes found")
    return {scope: {"batches": rows,
                    "batch_medians_ms": [r["median_ms"] for r in rows],
                    "median_ms": statistics.median(r["median_ms"] for r in rows),
                    "min_batch_median_ms": min(r["median_ms"] for r in rows),
                    "max_batch_median_ms": max(r["median_ms"] for r in rows),
                    "min_retained_record_ms": min(r["min_ms"] for r in rows),
                    "max_retained_record_ms": max(r["max_ms"] for r in rows)}
            for scope, rows in by_scope.items()}


def method_runs(meta):
    runs = meta["runs"]
    if isinstance(runs, dict):
        pairs = list(runs.items())
    elif isinstance(runs, list):
        pairs = [(run["method"], run) for run in runs]
    else:
        raise ValueError("complete.json runs must be list or mapping")
    names = [name for name, _ in pairs]
    if len(names) != 4 or len(set(names)) != 4:
        raise ValueError("Expected exactly four unique methods")
    for name in names:
        if not isinstance(name, str) or not name or Path(name).name != name or any(c in name for c in '/\\:'):
            raise ValueError(f"Unsafe method name: {name!r}")
    return pairs


def json_safe(value):
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    return value


def score(args):
    directory = args.scene_dir.resolve()
    complete_path = directory / "complete.json"
    if (directory / "failure.txt").exists():
        raise ValueError("Scene contains failure.txt")
    meta = load_json(complete_path)
    protocol = meta.get("protocol", {})
    config = meta.get("config", {})
    accumulation = int(meta.get("accumulation", config.get("accumulation", protocol.get("accumulation", 16384))))
    warmup = meta.get("warmup", config.get("warmup", protocol.get("warmup")))
    if accumulation < 4 or accumulation % 2:
        raise ValueError("accumulation must be an even frame count >=4")
    frames = sorted({1, accumulation // 2, accumulation})
    runs = method_runs(meta)
    inputs = set()

    def track(path):
        path = Path(path).resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        inputs.add(path)
        return path

    track(complete_path)
    reference_meta = load_json(track(args.reference_meta))
    reference = read_rgb(track(args.reference)).astype(np.float32)
    normal = read_rgb(track(args.reference_normal))
    position = read_rgb(track(args.reference_position)) if args.reference_position else None
    if normal.shape != reference.shape or (position is not None and position.shape != reference.shape):
        raise ValueError("Reference RGB/normal/position shape mismatch")
    mask = np.linalg.norm(normal.astype(np.float64), axis=-1) > .5
    if not mask.any():
        raise ValueError("Reference has no valid surface pixels")
    lum_p99 = float(np.percentile((reference.astype(np.float64) @ LUMA)[mask], 99))
    if lum_p99 <= 0:
        raise ValueError("Reference surface luminance P99 must be positive")
    exposure = 1 / lum_p99
    # FLIP accepts nonnegative HDR; disclose clamping, never use display pixels.
    reference_flip = np.ascontiguousarray(np.maximum(reference, 0))
    _, _, flip_parameters = flip_evaluator.evaluate(
        reference_flip, reference_flip, "HDR", applyMagma=False,
        parameters={"ppd": 67, "tonemapper": "ACES"})
    flip_parameters = dict(flip_parameters)
    flip_parameters.update(ppd=67, tonemapper="ACES")
    if not all(key in flip_parameters for key in ("startExposure", "stopExposure", "numExposures")):
        raise ValueError("FLIP did not return reusable reference-derived exposure parameters")

    # Validate all input geometry and timing before emitting any images/results.
    capture_paths = {}
    method_frames = {}
    unchecked_single_geometry = []
    timings = {}
    for method, _ in runs:
        timings[method] = parse_timing(load_json(track(directory / f"{method}-timing.json")))
        method_frames[method] = list(frames)
        if (directory / f"{method}-single.Accumulate.output.0.exr").is_file():
            method_frames[method].append("single")
        for frame in method_frames[method]:
            tag = f"{method}-single" if frame == "single" else f"{method}-accum-{frame}"
            if frame != "single" and not (directory / f"{tag}.Accumulate.output.0.exr").is_file():
                tag = f"{method}-{frame}"
            if frame == "single" and not all((directory / f"{tag}.{channel}.0.exr").is_file()
                    for channel in ("Visibility.normW", "Visibility.posW")):
                # Single RGB is optional in the driver contract; do not claim its
                # geometry was checked when companion AOVs were not captured.
                for channel, expected in (("Visibility.normW", normal), ("Visibility.posW", position)):
                    candidate = directory / f"{tag}.{channel}.0.exr"
                    if candidate.is_file():
                        assert_bitwise_equal(read_rgb(track(candidate)), expected, tag + " " + channel)
                unchecked_single_geometry.append(method)
                capture_paths[(method, frame)] = track(directory / f"{tag}.Accumulate.output.0.exr")
                continue
            paths = {channel: track(directory / f"{tag}.{channel}.0.exr")
                     for channel in ("Accumulate.output", "Visibility.normW", "Visibility.posW")}
            actual_normal = read_rgb(paths["Visibility.normW"])
            actual_position = read_rgb(paths["Visibility.posW"])
            assert_bitwise_equal(actual_normal, normal, tag + " normal vs PT")
            if position is None:
                position = actual_position
            assert_bitwise_equal(actual_position, position, tag + " position")
            if actual_position.shape != reference.shape:
                raise ValueError(f"Position shape mismatch: {tag}")
            capture_paths[(method, frame)] = paths["Accumulate.output"]

    out = {"schema_version": 1, "scene_dir": str(directory), "complete": meta,
           "reference_metadata": reference_meta,
           "reference_noise_note": "Metadata preserved as supplied; no independent noise qualification or new PT performed.",
           "new_pt_seconds": 0, "accumulation": accumulation, "warmup": warmup,
           "frames": frames, "mask": {"definition": "length(reference normW) > 0.5; all capture normals bitwise identical",
             "surface_pixels": int(mask.sum()), "total_pixels": int(mask.size),
             "all_accumulation_normals_bitwise_equal": True, "all_accumulation_positions_bitwise_equal": True,
             "single_methods_without_complete_geometry_aovs": unchecked_single_geometry,
             "position_compared_to_pt": args.reference_position is not None},
           "display": {"exposure_multiplier": exposure, "reference_surface_luminance_p99": lum_p99,
             "pipeline": "max(linearHDR * exposure, 0) -> ACES fitted -> sRGB -> uint8; full resolution, no resizing"},
           "hdr_flip": {"parameters": json_safe(flip_parameters), "negative_hdr_policy": "clamp to zero for FLIP only",
             "aggregation": "mean over common surface mask; FLIP evaluated on full image"},
           "heatmaps": {"palette": "matplotlib Magma (historical report style)", "outside_mask_rgb": list(BACKGROUND),
             "hdr_flip": {"min": 0, "max": 1, "units": "HDR-FLIP error"},
             "linear_hdr_rmse": {"min": 0, "max": .1,
               "units": "sqrt(mean_RGB((test-reference)^2)) / reference surface luminance P99"}},
           "methods": {}, "timing": timings,
           "timing_policy": "Each exact scope separately: median(records[4:]) per batch, then median of batch medians; never sum parent/child scopes."}
    Image.fromarray(display_rgb(reference, exposure)).save(directory / "pt-final.png")
    save_legend(directory / "legend-hdr-flip.png", "HDR-FLIP (all methods, all checkpoints)", 1, "error")
    save_legend(directory / "legend-linear-hdr-rmse.png", "Linear HDR RGB RMSE / PT surface luminance P99", .1, "ratio")
    for method, run in runs:
        captures = {}
        arrays = {}
        for frame in method_frames[method]:
            image = read_rgb(capture_paths[(method, frame)]).astype(np.float32)
            if image.shape != reference.shape:
                raise ValueError(f"Capture shape mismatch: {method}-{frame}")
            metrics = linear_metrics(image, reference, mask)
            metrics["geometry_bitwise_verified"] = not (frame == "single" and method in unchecked_single_geometry)
            error = np.asarray(flip_evaluator.evaluate(reference_flip,
                np.ascontiguousarray(np.maximum(image, 0)), "HDR", applyMagma=False,
                parameters=flip_parameters.copy())[0])
            if error.ndim == 3:
                error = error[:, :, 0]
            if error.shape != mask.shape or not np.isfinite(error).all():
                raise ValueError("Invalid FLIP error map")
            rmse = np.sqrt(np.mean(np.square(image.astype(np.float64) - reference), axis=-1)) / lum_p99
            metrics.update(hdr_flip_mean=float(np.mean(error[mask])),
                hdr_flip_fraction_above_scale=float(np.mean(error[mask] > 1)),
                linear_hdr_rmse_fraction_above_scale=float(np.mean(rmse[mask] > .1)))
            tag = f"{method}-{frame}"
            outputs = {"image": tag + ".png", "hdr_flip": tag + "-hdr-flip.png",
                       "linear_hdr_rmse": tag + "-linear-hdr-rmse.png"}
            Image.fromarray(display_rgb(image, exposure)).save(directory / outputs["image"])
            for name, values, scale in (("hdr_flip", error, 1), ("linear_hdr_rmse", rmse, .1)):
                Image.fromarray(heatmap_rgb(values, mask, scale)).save(directory / outputs[name])
                if args.save_error_npy:
                    filename = tag + "-" + name.replace("_", "-") + ".npy"
                    np.save(directory / filename, values.astype(np.float32), allow_pickle=False)
                    outputs[name + "_npy"] = filename
            metrics["outputs"] = outputs
            captures[str(frame)] = metrics
            if frame in (accumulation // 2, accumulation):
                arrays[frame] = image
        previous, final = frames[-2:]
        change = linear_metrics(arrays[final], arrays[previous], mask)
        reference_power = float(np.mean(np.square(reference[mask].astype(np.float64))))
        change["relative_l2_over_pt_power"] = float(np.sqrt(change["mse_linear_hdr"] / reference_power))
        deltas = {key: captures[str(final)][key] - captures[str(previous)][key]
                  for key in ("mse_linear_hdr", "relative_l2", "mean_luminance_ratio", "hdr_flip_mean")}
        out["methods"][method] = {"run": run, "captures": captures,
            "checkpoint_change": {"from_frame": previous, "to_frame": final,
                                  "image_change": change, "metric_delta_final_minus_previous": deltas}}
    out["input_files"] = {str(path): {"sha256": file_hash(path), "bytes": path.stat().st_size}
                          for path in sorted(inputs)}
    output_path = directory / "scene-metrics.json"
    output_path.write_text(json.dumps(json_safe(out), indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return output_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene_dir", type=Path)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--reference-normal", type=Path, required=True)
    parser.add_argument("--reference-position", type=Path)
    parser.add_argument("--reference-meta", type=Path, required=True)
    parser.add_argument("--save-error-npy", action="store_true")
    args = parser.parse_args()
    print(score(args))


if __name__ == "__main__":
    main()
