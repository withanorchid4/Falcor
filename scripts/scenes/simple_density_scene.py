"""Independent synthetic closed boxes; no source-scene geometry or enclosing surfaces.

Reference bounds describe a fixed experiment domain, NOT the automatic Falcor scene AABB.
Density is an ordered prefix: it never resizes/repositions existing objects.
"""
import math
import random

SEED = 12032026
MAX_OBJECTS = 1024
PRESETS = {"low": 64, "medium": 256, "high": 1024}
# Sponza: actual Falcor float export audited in source-topology-audit-1203.
# Square: source FBX parent@local world expansion, not actual Falcor float export.
REFERENCE_BOUNDS = {
    "sponza": ((-15.367568016052246, -1.0115400552749634, -9.462457656860352),
               (14.39926528930664, 11.435466766357422, 8.843408584594727)),
    "square": ((-115.11763763427734, -4.928024768829346, -115.1091079711914),
               (115.01768493652344, 108.25066375732422, 115.05901336669922)),
}
LATTICE = (16, 4, 16)


def layout(scale="sponza", count=256):
    if scale not in REFERENCE_BOUNDS or not 1 <= count <= MAX_OBJECTS:
        raise ValueError("scale must be sponza/square and count must be 1..1024")
    lo, hi = REFERENCE_BOUNDS[scale]
    extent = [hi[k] - lo[k] for k in range(3)]
    pitch = [extent[k] / LATTICE[k] for k in range(3)]
    # Anisotropic relative scale preserves identical normalized layout/density.
    size = [0.56 * p for p in pitch]
    amplitude = [0.06 * p for p in pitch]
    rng = random.Random(SEED)
    cells = [(x, y, z) for x in range(16) for y in range(4) for z in range(16)]
    rng.shuffle(cells)
    objects = []
    for i, cell in enumerate(cells):
        center = [lo[k] + (cell[k] + 0.5 + rng.uniform(-0.07, 0.07)) * pitch[k] for k in range(3)]
        objects.append({"id": i, "cell": cell, "center": center, "size": size[:],
                        "motionAmplitude": amplitude[:], "phase": (i * 0.6180339887498949) % 1.0})
    return objects[:count]


def motion_position(obj, seconds):
    # Same piecewise-linear, periodic translation as the Falcor Animation keys.
    phase = obj["phase"] * 2 * math.pi
    keys = [[obj["center"][k] + obj["motionAmplitude"][k] * math.sin(phase + j * math.pi / 2 + k * 0.7)
             for k in range(3)] for j in range(5)]
    frame = (seconds % 8.0) / 2.0
    i = int(frame)
    alpha = frame - i
    return [keys[i][k] * (1 - alpha) + keys[i + 1][k] * alpha for k in range(3)]


def populate(builder, scale="sponza", count=256, motion=False):
    from falcor import Animation, Camera, DirectionalLight, StandardMaterial, Transform, TriangleMesh, float3, float4
    objects = layout(scale, count)
    materials = []
    for i, color in enumerate(((0.65, 0.22, 0.10), (0.12, 0.45, 0.65), (0.58, 0.57, 0.26), (0.35, 0.22, 0.52))):
        material = StandardMaterial("SyntheticBoxMaterial" + str(i))
        material.baseColor = float4(*color, 1)
        material.roughness = 0.7
        materials.append(material)
    for obj in objects:
        mesh = builder.addTriangleMesh(TriangleMesh.createCube(float3(*obj["size"])), materials[obj["id"] % 4])
        node = builder.addNode("SyntheticBox_%04d" % obj["id"], Transform(translation=float3(*obj["center"])))
        builder.addMeshInstance(mesh, node)
        if motion:
            animation = Animation("SafePeriodicTranslation_%04d" % obj["id"], node, 8.0)
            animation.interpolationMode = Animation.InterpolationMode.Linear
            for j in range(5):
                animation.addKeyframe(j * 2.0, Transform(translation=float3(*motion_position(obj, j * 2.0))))
            builder.addAnimation(animation)
    lo, hi = REFERENCE_BOUNDS[scale]
    center = [(lo[k] + hi[k]) * 0.5 for k in range(3)]
    extent = [hi[k] - lo[k] for k in range(3)]
    camera = Camera("Synthetic overview (open sky and real miss rays)")
    camera.position = float3(center[0] + extent[0] * 0.72, center[1] + extent[1] * 1.05, center[2] + extent[2] * 1.25)
    camera.target = float3(*center)
    camera.up = float3(0, 1, 0)
    camera.frameHeight = 24
    camera.focalLength = 18
    builder.addCamera(camera)
    builder.selectedCamera = camera
    builder.cameraSpeed = max(extent) * 0.15
    sun = DirectionalLight("Synthetic sun")
    sun.direction = float3(-0.4, -1, -0.3)
    sun.intensity = float3(3)
    builder.addLight(sun)


def populate_entry(builder, default_scale):
    # Config is only a bridge from the live GUI's explicit Rebuild button.
    import json
    import os
    from pathlib import Path
    config = os.environ.get("SIMPLE_DENSITY_CONFIG")
    values = json.loads(Path(config).read_text(encoding="utf-8")) if config else {}
    populate(builder, values.get("scale", default_scale), int(values.get("count", 256)), bool(values.get("motion", False)))
