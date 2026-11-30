"""Offline CPU extraction of the pinned UE WorldCache Vec2 blue-noise asset.

Does not launch UE or use a GPU. Requires explicit permission to execute the
locally installed Oodle DLL. Uses no third-party Python packages.

Example:
  python -I tests/ddgi/extract_ue_worldcache_bluenoise.py --engine D:/Unreal/UnrealEngine/Engine

The PNG is a LINEAR RGBA8 atlas, not an sRGB image. Read RG with integer Load at
(x & 127, (frame & 63) * 128 + (y & 127)); do not flip, filter or generate mips.
"""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import struct
import zlib

SOURCE_SHA256 = "2ec202c29d53cf9955449bd2a26c7cc7be88c78e36c43c167ac6b20eff630169"
SOURCE_REL = "Content/EngineMaterials/FastBlueNoise_vec2_128x128x64.uasset"
DLL_REL = "Binaries/DotNET/UnrealBuildTool/runtimes/win-x64/native/oo2core.dll"
UE_SHA = "f914da43d1d0536efac934ed3e68f808d48475ff"
WIDTH, HEIGHT, CHANNELS = 128, 8192, 4
BULK_OFFSET = 12942
BULK_BYTES = 2252092
RAW_BYTES = WIDTH * HEIGHT * CHANNELS


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def decompress_source(asset, dll_path):
    """FCompressedBuffer: pinned Oodle stream, big-endian header/block sizes."""
    require(sha256(asset) == SOURCE_SHA256, "Asset hash differs from inspected UE source; refusing heuristic extraction")
    stream = asset[BULK_OFFSET:BULK_OFFSET + BULK_BYTES]
    header = struct.unpack(">IIBBBBIQQ", stream[:32])
    magic, crc, method, compressor, level, exponent, count, raw_size, compressed_size = header
    require((magic, method, compressor, level, exponent, count, raw_size, compressed_size) ==
            (0xb7756362, 3, 3, 3, 18, 16, RAW_BYTES, BULK_BYTES), "Unexpected compressed-buffer header")
    header_size = 64 + 4 * count
    require(zlib.crc32(stream[8:header_size]) & 0xffffffff == crc, "Compressed-buffer header CRC mismatch")
    sizes = struct.unpack(f">{count}I", stream[64:header_size])
    require(header_size + sum(sizes) == len(stream), "Compressed-buffer size mismatch")
    library = ctypes.CDLL(str(dll_path.resolve()))
    decode = library.OodleLZ_Decompress
    decode.restype = ctypes.c_ssize_t
    decode.argtypes = [ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_ssize_t,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                       ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_ssize_t, ctypes.c_int]
    raw = bytearray()
    cursor = header_size
    for size in sizes:
        raw_block_size = min(1 << exponent, raw_size - len(raw))
        encoded = stream[cursor:cursor + size]
        require(0 < size <= raw_block_size, "Invalid Oodle block size")
        if size == raw_block_size:
            raw.extend(encoded)
        else:
            src = ctypes.create_string_buffer(encoded)
            dst = ctypes.create_string_buffer(raw_block_size)
            # FuzzSafe_Yes, CheckCRC_No, verbosity None, Decode_ThreadPhaseAll.
            actual = decode(src, size, dst, raw_block_size, 1, 0, 0,
                            None, 0, None, None, None, 0, 3)
            require(actual == raw_block_size, "Oodle decompression size mismatch")
            raw.extend(dst.raw)
        cursor += size
    require(len(raw) == RAW_BYTES, "Unexpected source byte count")
    return bytes(raw)


def inverse_delta(delta):
    """ImageCoreDelta BGRA8 inverse: byte-wise vertical sums, reset each cut.

    At 128x8192: stride 512 <= CutStrideBytes 4096, pixels/32768 = 32
    cuts, ceil(8192/32) = 256 rows per cut. First row is verbatim.
    These cuts are NOT the independent Oodle compression block boundaries.
    """
    require(len(delta) == RAW_BYTES, "Unexpected UEDELTA byte count")
    stride = WIDTH * CHANNELS
    result = bytearray(delta)
    for y in range(HEIGHT):
        if y % 256:
            start = y * stride
            for x in range(stride):
                i = start + x
                result[i] = (delta[i] + result[i - stride]) & 255
    # Independent forward roundtrip catches inverse/cut boundary mistakes.
    for y in range(HEIGHT):
        start = y * stride
        for x in range(stride):
            i = start + x
            value = result[i] if y % 256 == 0 else (result[i] - result[i - stride]) & 255
            require(value == delta[i], "UEDELTA forward roundtrip failed")
    return bytes(result)


def bgra_to_rgba(bgra):
    rgba = bytearray(len(bgra))
    rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = bgra[2::4], bgra[1::4], bgra[0::4], bgra[3::4]
    return bytes(rgba)


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)


def encode_png(rgba):
    stride = WIDTH * 4
    scanlines = b"".join(b"\0" + rgba[y * stride:(y + 1) * stride] for y in range(HEIGHT))
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 6, 0, 0, 0)) +
            png_chunk(b"IDAT", zlib.compress(scanlines, 9)) + png_chunk(b"IEND", b""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True, help="Local Unreal Engine/ directory")
    parser.add_argument("--dll", type=Path, help="Override local Oodle DLL path (executed on CPU)")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[2] / "data/worldcache/ue_vec2_128x128x64.png")
    parser.add_argument("--check", action="store_true", help="Re-extract in memory and compare existing PNG/metadata without writing")
    args = parser.parse_args()
    asset_path = args.engine / SOURCE_REL
    dll_path = args.dll or args.engine / DLL_REL
    delta = decompress_source(asset_path.read_bytes(), dll_path)
    bgra = inverse_delta(delta)
    rgba = bgra_to_rgba(bgra)
    png = encode_png(rgba)
    goldens = []
    for x, y in [(0, 0), (1, 0), (127, 0), (0, 1), (0, 127), (0, 128), (0, 255), (0, 256), (17, 2311), (127, 8191)]:
        i = (y * WIDTH + x) * 4
        goldens.append({"atlas_xy": [x, y], "rgba8": list(rgba[i:i + 4])})
    metadata = {
        "ue_commit": UE_SHA, "source_asset": SOURCE_REL,
        "source_sha256": SOURCE_SHA256, "source_bulk_offset": BULK_OFFSET,
        "source_bulk_bytes": BULK_BYTES, "source_format": "TSF_BGRA8 / UEDELTA + Oodle",
        "oodle_dll_relative": DLL_REL, "oodle_dll_sha256": sha256(dll_path.read_bytes()),
        "delta_sha256": sha256(delta), "bgra8_sha256": sha256(bgra),
        "rgba8_sha256": sha256(rgba), "png_sha256": sha256(png),
        "width": WIDTH, "height": HEIGHT, "dimensions": [128, 128, 64],
        "format": "RGBA8_UNORM", "srgb": False, "mips": 1,
        "vertical_flip": False, "lookup": "Load(int3(path.x & 127, (frame & 63)*128 + (path.y & 127), 0)).rg",
        "golden_texels": goldens,
    }
    metadata_bytes = (json.dumps(metadata, indent=2) + "\n").encode("utf-8")
    metadata_path = args.output.with_suffix(".json")
    if args.check:
        require(args.output.read_bytes() == png, "Existing PNG differs from source extraction")
        require(metadata_path.read_bytes() == metadata_bytes, "Existing metadata differs from source extraction")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(png)
        metadata_path.write_bytes(metadata_bytes)
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
