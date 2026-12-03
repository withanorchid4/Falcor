"""CPU-only source/contract checks; also validate captured cacheResourceStats JSON.

Run: python -I tests/ddgi/test_cache_resource_accounting.py [stats.json ...]
No Falcor import, GPU run, or build is required. Source checks are not a C++ test.
"""
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "Source/RenderPasses/RTXGIDDGI"


def validate_stats(stats):
    """Check internal consistency of a direct cacheResourceStats dictionary."""
    resources = stats["resources"]
    assert stats["resourceCount"] == len(resources)
    categories = {key: 0 for key in ("persistent", "scratch", "diagnostic")}
    kinds = {key: 0 for key in ("Buffer", "Texture")}
    for name, entry in resources.items():
        assert entry["name"] == name
        assert isinstance(entry["bytes"], int) and entry["bytes"] > 0
        categories[entry["category"]] += entry["bytes"]
        kinds[entry["kind"]] += entry["bytes"]
    for category, size in categories.items():
        assert stats[category + "Bytes"] == size
    assert stats["algorithmBytes"] == categories["persistent"] + categories["scratch"]
    assert stats["totalBytes"] == sum(categories.values()) == sum(kinds.values())
    assert stats["bufferBytes"] == kinds["Buffer"]
    assert stats["textureBytes"] == kinds["Texture"]
    assert stats["gpuReadbackRequired"] is False
    assert stats["residentCapacity"] is True
    if not stats["supported"]:
        assert stats["totalBytes"] == 0


class AccountingSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (SOURCE / "CacheResourceAccounting.cpp").read_text(encoding="utf-8")

    def test_all_backend_owned_allocations_are_enumerated(self):
        # Extract allocation assignments rather than assuming a fixed resource count.
        for filename, prefix in (("LumenWorldCache.cpp", "mpWC"),
                                 ("SharcCache.cpp", "mpSharc"),
                                 ("KajiyaCache.cpp", "mpKj")):
            text = (SOURCE / filename).read_text(encoding="utf-8")
            names = set(re.findall(r"\b(" + prefix + r"\w+)\s*=\s*(?:mpDevice->create(?:StructuredBuffer|TypedBuffer|Buffer|Texture\w+)|Texture::createFromFile|tex\(|u\(|v\()", text))
            self.assertTrue(names, filename)
            for name in names:
                self.assertIn('a.buffer("' + name + '"' if filename != "LumenWorldCache.cpp" else '"' + name + '"', self.source)
        for index in (0, 1):
            self.assertIn('a.buffer("mpKjGrid[' + str(index) + ']"', self.source)
        self.assertNotIn('a.texture("mpWCSkySource"', self.source)

    def test_no_gpu_readback_or_driver_allocation_query(self):
        code = re.sub(r"//[^\n]*", "", self.source)
        for call in ("getBlob(", "readTextureSubresource(", "getTextureSizeInBytes("):
            self.assertNotIn(call, code)
        self.assertIn("seen.insert(resource->getGfxResource())", code)
        self.assertIn("resource->getUAVCounter()", code)

    def test_actual_shape_and_backend_gates(self):
        for token in ("getMipCount()", "getWidth(mip)", "getHeight(mip)",
                      "getDepth(mip)", "getArraySize()", "getSampleCount()",
                      "Resource::Type::TextureCube", "resource->getSize()",
                      "!mOptions.amdGI12 && mOptions.kajiya",
                      "!mOptions.amdGI12 && !kajiya && mOptions.sharc",
                      "!mOptions.amdGI12 && !kajiya && !sharc && mOptions.worldCache"):
            self.assertIn(token, self.source)

    def test_contract_validator(self):
        stats = dict(resources={"test": dict(name="test", bytes=32,
                                            category="scratch", kind="Buffer")},
                     resourceCount=1, persistentBytes=0, scratchBytes=32,
                     diagnosticBytes=0, algorithmBytes=32, totalBytes=32,
                     bufferBytes=32, textureBytes=0, supported=True,
                     gpuReadbackRequired=False, residentCapacity=True)
        validate_stats(stats)
        stats["totalBytes"] = 31
        with self.assertRaises(AssertionError):
            validate_stats(stats)


if __name__ == "__main__":
    captures = sys.argv[1:]
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(AccountingSourceTests))
    for filename in captures:
        with open(filename, encoding="utf-8") as stream:
            validate_stats(json.load(stream))
        print("Validated", filename)
    sys.exit(0 if result.wasSuccessful() else 1)
