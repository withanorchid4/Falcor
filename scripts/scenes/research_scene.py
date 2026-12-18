"""Pinned glTF research interiors; restore lighting omitted by core glTF.

Source and per-scene licenses: media/ResearchScenes/*/{README.md,source/LICENSE.txt}.
The core material conversion is approximate; see gltf/conversion.yaml.
"""
from pathlib import Path
import json
import hashlib
import os
from falcor import AlphaMode, DirectionalLight, EnvMap, float3, float4


def external_textures(asset):
    """AssimpImporter cannot load embedded images; cache an external-image glTF."""
    source = asset.read_bytes()
    data = json.loads(source)
    buffers = [(asset.parent / buffer['uri']).read_bytes() for buffer in data['buffers']]
    fingerprint = hashlib.sha256(source + b''.join(buffers)).hexdigest()
    folder = Path(__file__).resolve().parents[2] / 'build/scene-import' / asset.parent.parent.name
    target = folder / 'scene.gltf'
    stamp = folder / 'source.sha256'
    if target.is_file() and stamp.is_file() and stamp.read_text() == fingerprint:
        images = json.loads(target.read_text())['images']
        if all((folder / image['uri']).is_file() for image in images):
            return target
    folder.mkdir(parents=True, exist_ok=True)
    for index, image in enumerate(data.get('images', [])):
        view = data['bufferViews'][image.pop('bufferView')]
        offset = view.get('byteOffset', 0)
        extension = {'image/png': '.png', 'image/jpeg': '.jpg'}[image.pop('mimeType')]
        name = 'texture_%03d' % index + extension
        (folder / name).write_bytes(buffers[view['buffer']][offset:offset + view['byteLength']])
        image['uri'] = name
    for buffer in data['buffers']:
        buffer['uri'] = os.path.relpath(asset.parent / buffer['uri'], folder).replace('\\', '/')
    target.write_text(json.dumps(data), encoding='utf-8')
    stamp.write_text(fingerprint)
    return target


def build_scene(builder, scene_id):
    names = {'breakfast-room': 'BreakfastRoom', 'living-room-2': 'WhiteRoom',
             'staircase': 'WoodenStaircase'}
    folder = Path(__file__).resolve().parents[2] / 'media/ResearchScenes' / scene_id / 'gltf'
    stem = scene_id.replace('-', '_')
    asset = folder / (stem + '_core.gltf')
    extended = folder / (stem + '_extended.gltf')
    if not asset.is_file() or not extended.is_file():
        raise FileNotFoundError('Run Download-SceneAssets.ps1 -Scene ' + names[scene_id])
    builder.importScene(str(external_textures(asset)))
    metadata = json.loads(extended.read_text(encoding='utf-8'))
    materials = {m['name']: m for m in metadata['materials']}
    # AssimpImporter handles emissive RGB but not KHR emissive strength or
    # transmission. Restore those scalars without changing the downloaded glTF.
    for material in builder.materials:
        data = materials.get(material.name)
        if data is None:
            raise RuntimeError('Imported material name is missing from source: ' + material.name)
        extensions = data.get('extensions', {})
        material.emissiveColor = float3(*data.get('emissiveFactor', [0, 0, 0]))
        material.emissiveFactor = extensions.get('KHR_materials_emissive_strength', {}).get('emissiveStrength', 1.0)
        material.specularTransmission = extensions.get('KHR_materials_transmission', {}).get('transmissionFactor', 0.0)
        material.indexOfRefraction = extensions.get('KHR_materials_ior', {}).get('ior', 1.5)
        if material.specularTransmission > 0:
            # Core glTF uses alpha blending as a glass approximation. Once
            # physical transmission is restored, remove that extra opacity loss.
            color = material.baseColor
            material.baseColor = float4(color.x, color.y, color.z, 1.0)
            material.alphaMode = AlphaMode.Opaque
    # The pinned breakfast-room root is an identity transform. Its distant
    # light is omitted from core glTF; retain the extended variant's quaternion.
    lights = metadata.get('extensions', {}).get('KHR_lights_punctual', {}).get('lights', [])
    for node in metadata['nodes']:
        index = node.get('extensions', {}).get('KHR_lights_punctual', {}).get('light')
        if index is None:
            continue
        light = lights[index]
        if light['type'] != 'directional':
            raise ValueError('Unsupported source light: ' + light['type'])
        x, y, z, w = node.get('rotation', [0, 0, 0, 1])
        sun = DirectionalLight(light['name'])
        sun.direction = float3(-2 * (x*z + y*w), -2 * (y*z - x*w), -(1 - 2 * (x*x + y*y)))
        sun.intensity = float3(*light.get('color', [1, 1, 1])) * light.get('intensity', 1.0)
        sun.animated = False
        builder.addLight(sun)
    environment = folder / (stem + '_environment.hdr')
    if scene_id == 'breakfast-room':
        if not environment.is_file():
            raise FileNotFoundError('Missing environment map; run Download-SceneAssets.ps1 -Scene BreakfastRoom')
        builder.envMap = EnvMap(str(environment))
    cameras = list(builder.cameras)
    if not cameras:
        raise RuntimeError('The imported research scene has no camera.')
    for camera in cameras:
        camera.animated = False
    builder.selectedCamera = cameras[0]
    builder.cameraSpeed = 1.5
