"""CPU quadrature and source contracts only; no GPU device or training dispatch."""
import math
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'Source/RenderPasses/RTXGIDDGI'


def direction(i, count):
    bits = int(f'{i:032b}'[::-1], 2)
    u, v = (i + .5) / count, bits / 2**32
    r, phi = math.sqrt(u), 2 * math.pi * v
    return r * math.cos(phi), r * math.sin(phi), math.sqrt(1 - u)


class DenseWorldCache(unittest.TestCase):
    def test_constant_lambert_integral_albedo_once(self):
        for count in (64, 256):
            incoming, albedo = 7.25, .37
            estimate = albedo * sum(incoming for _ in range(count)) / count
            self.assertAlmostEqual(estimate, incoming * albedo)

    def test_linear_cosine_integral(self):
        # Integral L(w) cos(theta)/pi = c + 2*bz/3; transverse terms vanish.
        for count, tol in ((64, .012), (256, .003)):
            c, bx, by, bz = 1.7, .2, -.3, .8
            estimate = sum(c + bx*x + by*y + bz*z for x, y, z in
                           (direction(i, count) for i in range(count))) / count
            self.assertAlmostEqual(estimate, c + 2*bz/3, delta=tol)

    def test_hemisphere_and_cosine_moments(self):
        for count in (64, 256):
            samples = [direction(i, count) for i in range(count)]
            for x, y, z in samples:
                self.assertGreater(z, 0)
                self.assertAlmostEqual(x*x + y*y + z*z, 1)
            self.assertAlmostEqual(sum(z*z for x, y, z in samples)/count, .5)
            self.assertEqual(sum(x >= 0 for x, y, z in samples), count//2)

    def test_read_only_source_contract(self):
        shader = (SRC/'WorldCacheDenseEvaluate.cs.slang').read_text()
        cpp = (SRC/'WorldCacheDenseEvaluate.cpp').read_text()
        self.assertIn('StructuredBuffer<uint> gKeys;', shader)
        self.assertIn('Buffer<float4> gLighting;', shader)
        # The separate mouse-hover entry point shares the lookup helpers. Only
        # that entry may write diagnostic rows, never the dense measurement.
        debug = 'RWStructuredBuffer<float4> gDebugRows;'
        self.assertEqual(shader.count(debug), 1)
        shader = shader.replace(debug, '')
        before, body = shader.split('void hashCacheDebug()', 1)
        self.assertNotIn('gDebugRows', before + body.split('\n}', 1)[1])
        for forbidden in ('Interlocked', 'gWCStats', 'commonScaleRecord', 'wcSlot(',
                          'RWBuffer', 'RWStructuredBuffer', 'LumenWorldCache'):
            self.assertNotIn(forbidden, shader)
        self.assertEqual(shader.count('RWTexture2D'), 3)
        self.assertIn('SceneRayQuery<1> query', shader)
        self.assertNotIn('SceneRayQuery<0>', shader)
        self.assertIn('Ray(origin,direction,0.f,FLT_MAX)', shader)
        self.assertIn('fallbackSum+=denseFallback', shader)
        self.assertIn('gCoverage[pixel]=float(cacheHits)/float(gSamples)', shader)
        self.assertIn('Bitmap::ExportFlags::ExportAlpha, false', cpp)
        self.assertIn('sidecar("-coverage")', cpp)
        self.assertIn('sidecar("-fallback")', cpp)
        self.assertIn('!mpScene->hasProceduralGeometry()', cpp)
        self.assertIn('computeRayPinhole(pixel,gDim,false)', shader)
        self.assertIn('propertiesA.diffuseReflectionAlbedo/float(gSamples)', shader)
        self.assertIn('denseFallback(b,propertiesB)', shader)
        for forbidden in ('++mFrame', '++mWorldCacheFrames', 'updateWorldCache(context',
                          'prepareWorldCache(context', 'clearUAV', 'mOptions.update ='):
            self.assertNotIn(forbidden, cpp)
        self.assertIn('Bitmap::ExportFlags::None, false', cpp)
        # getRootVar dereferences ProgramVars, so standalone pass must create them.
        self.assertIn('ComputePass::create(mpDevice, desc, defines, true)', cpp)
        for buffer in ('mpWCKeys', 'mpWCState', 'mpWCLighting', 'mpWCAccumulation',
                       'mpWCStats', 'mpDiagnostics', 'mpCommonScaleStats'):
            self.assertIn('hash(', cpp)
            self.assertIn(buffer, cpp)

    def test_three_backend_readonly_and_component_contract(self):
        shader = (SRC/'WorldCacheDenseEvaluate.cs.slang').read_text()
        cpp = (SRC/'WorldCacheDenseEvaluate.cpp').read_text()
        host = (SRC/'RTXGIDDGI.cpp').read_text()
        self.assertIn('StructuredBuffer<DenseSharcKey> gSharcHashRead', shader)
        self.assertIn('StructuredBuffer<uint4> gSharcResolvedRead', shader)
        self.assertIn('ByteAddressBuffer gKjGridRead', shader)
        self.assertIn('hash%(gSize-16u+1u)', shader)
        self.assertIn('count>0.f', shader)
        self.assertIn('max(albedo,.05f)+.02f/21.f', shader)
        self.assertIn('value=incident*albedo', shader)
        self.assertIn('propertiesB.guideNormal', shader)
        self.assertIn('1.0233f*n', shader)
        self.assertIn('gKjReadyRead[e]==0u', shader)
        self.assertNotIn('#include "SHARC', shader)
        self.assertNotIn('#include "Kajiya', shader)
        self.assertIn('"evaluateCache"', host)
        self.assertIn('"cacheFingerprint"', host)
        self.assertIn('!mOptions.preserveLightHistory || is_set(flags, hardChanges)', host)
        self.assertNotIn('!mOptions.commonScaleEnabled || is_set(flags, hardChanges)', host)
        for name in ('sharcHash', 'sharcAccum', 'sharcResolved', 'sharcStats',
                     'kajiyaMeta', 'kajiyaGrid0', 'kajiyaGrid1', 'kajiyaCell',
                     'kajiyaLife', 'kajiyaPool', 'kajiyaVotes', 'kajiyaActive',
                     'kajiyaReady', 'kajiyaSpatial', 'kajiyaProposal', 'kajiyaSH',
                     'kajiyaAux', 'kajiyaStats', 'kajiyaOccupancy', 'kajiyaBlockSums'):
            self.assertIn('hash("'+name+'"', cpp)

    def test_sharc_packed_half_decode(self):
        import struct
        rgba = (3.25, .125, 16., 7.)
        packed = struct.pack('<4e', *rgba)
        x, y = struct.unpack('<2I', packed)
        halves = (x & 65535, x >> 16, y & 65535, y >> 16)
        decoded = tuple(struct.unpack('<e', struct.pack('<H', h))[0] for h in halves)
        self.assertEqual(decoded, rgba)

    def test_training_defaults_unchanged(self):
        header = (SRC/'RTXGIDDGI.h').read_text()
        self.assertIn('worldCacheDownsample = 8', header)
        self.assertIn('worldCacheHistory = 16', header)
        self.assertIn('worldCacheMaxIntensity = 40.f', header)


if __name__ == '__main__':
    unittest.main()
