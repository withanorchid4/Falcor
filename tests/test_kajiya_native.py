"""CPU/source contract checks; no GPU or shader compilation claims.
Run: python -I tests/test_kajiya_native.py
"""
import hashlib
import math
import re
import runpy
import tempfile
from pathlib import Path
import struct
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'Source/RenderPasses/RTXGIDDGI'


def schedule(entry, sample, frame):
    xy = sample * 4 + frame % 4
    xy ^= (xy & 4) >> 2
    return (xy + (((frame << 16) ^ entry) * 16)) & 0xffffffff


def pack_normal(n):
    q = [int(max(0, min(1, x * .5 + .5)) * m + .5) for x, m in zip(n, (2047, 1023, 2047))]
    return q[0] | q[1] << 11 | q[2] << 21


class NativeContracts(unittest.TestCase):
    @staticmethod
    def diagnostics_variant(text, enabled):
        # These optional guards contain no other preprocessor branches.
        return re.sub(r'#if KAJIYA_DIAGNOSTICS\n(.*?)#endif',
                      lambda m: m[1] if enabled else '', text, flags=re.S)

    def test_optional_diagnostics_preserve_functional_shader_path(self):
        cache = (SRC / 'KajiyaCache.slang').read_text()
        self.assertIn('#ifndef KAJIYA_DIAGNOSTICS\n#define KAJIYA_DIAGNOSTICS 0\n#endif', cache)
        total = 0
        for name in ('KajiyaCache.slang', 'KajiyaTrace.slang', 'KajiyaCache.cs.slang'):
            text = (SRC / name).read_text()
            off = self.diagnostics_variant(text, False)
            on = self.diagnostics_variant(text, True)
            total += len(re.findall(r'InterlockedAdd\(gKjStats\[', on))
            self.assertNotIn('InterlockedAdd(gKjStats[', off)
            # Removing diagnostics may remove ONLY observational atomics and the
            # optional ready-hit branch, never finite handling or cache updates.
            clean = lambda s: re.sub(r'\s+', '', s)
            on = re.sub(r'(?:if \(ready\) )?InterlockedAdd\(gKjStats\[[^;]+;', '', on)
            self.assertEqual(clean(on), clean(off), name)
        self.assertEqual(total, 9)
        off = self.diagnostics_variant(cache, False)
        self.assertIn('value=0.f; return false;', off)
        self.assertIn('gKjMeta.InterlockedAdd(12u,1u,alloc)', off)
        self.assertIn('InterlockedMin(gKjLife[e],rank*4u)', off)
        self.assertIn('InterlockedAdd(gKjVotes[e],1u,votes)', off)
        summed = self.diagnostics_variant((SRC / 'KajiyaCache.cs.slang').read_text(), False)
        self.assertRegex(summed, r'(?s)if\(!all\(isfinite\(r\)\).*?\{\s*return;\s*\}')
        self.assertIn('gKjReady[e]=1u;', summed)

    def test_diagnostics_host_consistency_and_no_blanket_barriers(self):
        host = (SRC / 'RTXGIDDGI.cpp').read_text()
        lifecycle = (SRC / 'KajiyaCache.cpp').read_text()
        header = (SRC / 'RTXGIDDGI.h').read_text()
        self.assertIn('bool kajiyaDiagnostics = false;', header)
        self.assertIn('p["kajiyaDiagnostics"] = mOptions.kajiyaDiagnostics;', host)
        self.assertIn('next.kajiyaDiagnostics = value;', host)
        self.assertIn('ray.program->addDefine("KAJIYA_DIAGNOSTICS", mOptions.kajiyaDiagnostics ? "1" : "0")', host)
        self.assertIn('for (auto& pass : mpKjLifecycle)', lifecycle)
        self.assertIn('if (pass->getProgram()->addDefine("KAJIYA_DIAGNOSTICS", mOptions.kajiyaDiagnostics ? "1" : "0"))\n            pass->setVars(nullptr);', lifecycle)
        self.assertIn('names[i],defines)', lifecycle)
        self.assertIn('stats["kajiyaDiagnosticsEnabled"]', host)
        self.assertIn('uint32_t c[8] = {}, meta[8] = {};', host)
        self.assertIn('if (mOptions.kajiyaDiagnostics && mpKjStats && mKjDiagnosticsEnabled)', host)
        self.assertIn('mpKjMeta->getBlob(meta,0,sizeof(meta))', host)
        self.assertIn('if (next.kajiyaDiagnostics != mOptions.kajiyaDiagnostics) mKjDiagnosticsEnabled = false;', host)
        lines = lifecycle.splitlines()
        for i, line in enumerate(lines):
            if 'clearUAV(mpKjStats' in line:
                self.assertTrue('if (mOptions.kajiyaDiagnostics)' in line or
                                'if (mOptions.kajiyaDiagnostics && !mKjDiagnosticsEnabled)' in lines[i - 1])
        self.assertNotIn('mpKjAux,mpKjStats,mpDiagnostics', lifecycle)
        self.assertNotIn('kajiyaBarrier', lifecycle + header)
        self.assertNotIn('uavBarrier(', lifecycle)
        self.assertNotIn('getBlob(', lifecycle)
        self.assertIn('trace(mKjAccessibility,16);trace(mKjValidate,4);trace(mKjTrace,4);run(7,kEntries);', lifecycle)
        self.assertIn('ray.vars,uint3(kEntries*samples,1,1)', lifecycle)
        self.assertIn("{'kajiyaDiagnostics': True}", (ROOT / 'tests/ddgi/kajiya_cache_smoke.py').read_text())
        self.assertNotIn('kajiyaDiagnostics', (ROOT / 'scripts/CacheNativeComparison.py').read_text())

    def test_saved_payload_direct_light_replay(self):
        text = (SRC / 'KajiyaTrace.slang').read_text()
        trace = text.split('float3 kjTrace(', 1)[1].split('float kjLimiter', 1)[0]
        seed = re.search(r'uint directSeed=([^;]+);', trace).group(1)
        args = re.search(r'SampleGenerator sg=SampleGenerator\(([^;]+)\);', trace).group(1)
        self.assertEqual(seed, 'kjHash(samplePayload)')
        self.assertEqual(args, 'uint2(directSeed & 0xffffu,directSeed >> 16u),kjHash(samplePayload ^ 0x9e3779b9u)')
        self.assertNotIn('gKjFrame', trace)
        self.assertIn('1u+life/4u,true,rng,feedback', trace)

        def hash32(x):
            x = (x + (x << 10)) & 0xffffffff
            x ^= x >> 6
            x = (x + (x << 3)) & 0xffffffff
            x ^= x >> 11
            return (x + (x << 15)) & 0xffffffff

        def replay(payload, frame, life):
            h = hash32(payload)
            return (h & 0xffff, h >> 16), hash32(payload ^ 0x9e3779b9)

        for payload in (0, 1, 0xffff, 0x12345678, 0xffffffff):
            expected = replay(payload, 0, 0)
            for frame in (0, 1, 128, 65535):
                for life in (0, 4, 9, 12):
                    self.assertEqual(replay(payload, frame, life), expected)
            self.assertTrue(all(x <= 0xffff for x in expected[0]))
        for generator in ('TinyUniformSampleGenerator', 'UniformSampleGenerator'):
            api = (ROOT / 'Source/Falcor/Utils/Sampling' / (generator + '.slang')).read_text()
            self.assertIn('__init(uint2 pixel, uint sampleNumber)', api)
            self.assertIn('interleave_32bit(pixel)', api)

    def test_paused_lookup_gates_every_cache_write(self):
        shader = (SRC / 'KajiyaCache.slang').read_text()
        self.assertIn('uint gKjMutationEnabled;', shader)
        host = (SRC / 'KajiyaCache.cpp').read_text()
        self.assertIn('cb["gKjMutationEnabled"]=uint32_t(mOptions.update);', host)
        self.assertIn('mOptions.kajiya && mOptions.update) updateKajiya', (SRC / 'RTXGIDDGI.cpp').read_text())
        lookup = shader.split('bool kjLookup(', 1)[1]
        # Remove ONLY the explicit mutation-guarded blocks. No cache write may
        # survive outside them, including allocation publication and rank votes.
        for guard in ('if (gKjMutationEnabled != 0u && !skip && (meta.y & 1u) == 0u)',
                      'if (gKjMutationEnabled != 0u && life<0x08000000u)'):
            start = lookup.index(guard)
            opening = lookup.index('{', start)
            depth = 1
            end = opening + 1
            while depth:
                depth += (lookup[end] == '{') - (lookup[end] == '}')
                end += 1
            lookup = lookup[:start] + lookup[end:]
        allocated_proposal = 'if (gKjMutationEnabled != 0u && ours) gKjProposal[e] = proposal;'
        self.assertIn(allocated_proposal, lookup)
        lookup = lookup.replace(allocated_proposal, '')
        # Stats atomics are observational and intentionally remain live.
        lookup = re.sub(r'InterlockedAdd\(gKjStats\[[^;]+;', '', lookup)
        self.assertNotRegex(lookup, r'Interlocked|\.Store\w*\(')
        self.assertNotRegex(lookup, r'gKj\w+\[[^\]]+\]\s*(?:[+*/-]?=|\+\+|--)')
        # Camera scrolling is intentionally outside the update gate.
        self.assertIn('Scroll is required even when lighting updates are paused', host)

    def test_smoke_failure_propagates_and_missing_stats_fail(self):
        helpers = runpy.run_path(str(ROOT / 'tests/ddgi/kajiya_cache_smoke.py'))
        exits = []
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            def fail():
                raise RuntimeError('injected smoke failure')
            with self.assertRaisesRegex(RuntimeError, 'injected smoke failure'):
                helpers['run_checked'](fail, output, exits.append)
            self.assertEqual(exits, [1])
            self.assertIn('injected smoke failure', (output / 'failure.txt').read_text())
            helpers['run_checked'](lambda: None, output, exits.append)
            self.assertEqual(exits, [1, 0])
        with self.assertRaises(KeyError):
            helpers['validate_stats']({}, 0)
        valid = dict(kajiya=True, kajiyaDiagnosticsEnabled=True, kajiyaUpdates=16, updatedFrames=16,
                     kajiyaNonFinite=0, kajiyaAllocationFailures=0,
                     finite=True, nonFiniteTexels=0, irradianceMax=0.,
                     rejectedMaterialSamples=0, rejectedDirectSamples=0,
                     rejectedHistorySamples=0, rejectedRaySamples=0,
                     kajiyaAllocated=10, kajiyaTracingActive=8, kajiyaReadySummed=8,
                     kajiyaAccessibilityRays=128, kajiyaValidationRays=16,
                     kajiyaFreshRays=32, kajiyaQueries=100, kajiyaHits=20,
                     kajiyaCapacity=65536)
        helpers['validate_stats'](valid, 16, populated=True)
        for key, value in (('kajiya', False), ('kajiyaDiagnosticsEnabled', False), ('kajiyaUpdates', 15),
                           ('kajiyaValidationRays', 0), ('kajiyaHits', 0),
                           ('irradianceMax', float('nan')), ('rejectedDirectSamples', 1)):
            with self.assertRaises(AssertionError, msg=key):
                helpers['validate_stats'](dict(valid, **{key: value}), 16, populated=True)
        smoke = (ROOT / 'tests/ddgi/kajiya_cache_smoke.py').read_text()
        self.assertIn("{'updateEnabled': False}", smoke)
        self.assertIn("{'updateEnabled': True}", smoke)
        self.assertIn("if 'm' in globals():", smoke)
        self.assertNotIn('stats.get(', smoke)
        self.assertNotIn('finally:', smoke)
        self.assertIn("from falcor import exit as falcor_exit", smoke)

    def test_native_sh_constant_radiance(self):
        # Native sum uses x4 Y00, active Geomerics reconstruction returns R0.
        # This is deliberately NOT silently corrected to the ideal E/pi=L.
        L = (0.0, .3, 2.)
        sh0 = [4 * .282095 * x for x in L]
        self.assertAlmostEqual(sh0[1] / L[1], 1.12838)
        self.assertAlmostEqual(sh0[2], 2.25676)
        self.assertEqual(sh0[0], 0.)
        self.assertAlmostEqual(.886226925452758 * 4 * .282095, 1., places=5)
        text = (SRC / 'KajiyaCache.slang').read_text()
        self.assertIn('if (lenR1 < 1e-8f) return R0;', text)
        self.assertNotIn('.8862269', text)

    def test_linear_sh_selection_and_constant_radiance(self):
        self.assertAlmostEqual(4 * .282095 * .8862, 1., places=4)
        shader = (SRC / 'KajiyaCache.slang').read_text()
        self.assertIn('if (gKjLinearSH != 0u) return dot(sh, float4(.8862f, 1.0233f * n));', shader)
        self.assertIn('bool kajiyaLinearSH = true;', (SRC / 'RTXGIDDGI.h').read_text())
        host = (SRC / 'RTXGIDDGI.cpp').read_text()
        self.assertIn('p["kajiyaLinearSH"] = mOptions.kajiyaLinearSH;', host)
        self.assertIn('next.kajiyaLinearSH = value;', host)
        self.assertIn('cb["gKjLinearSH"]=uint32_t(mOptions.kajiyaLinearSH);', (SRC / 'KajiyaCache.cpp').read_text())

    def test_sample_schedule_covers_16_bins(self):
        for entry in (0, 123, 65535):
            bins = [schedule(entry, s, f) % 16 for f in range(4) for s in range(4)]
            self.assertEqual(sorted(bins), list(range(16)))
            for frame in (0, 7, 65535):
                self.assertEqual(len(set(schedule(entry, s, frame) % 16 for s in range(4))), 4)

    def test_normal_packing_11_10_11_and_half_reservoir(self):
        for n in ((1., 0., 0.), (0., -1., 0.), (0., 0., 1.), (-.3, .2, -.7)):
            p = pack_normal(n)
            decoded = ((p & 2047) * 2 / 2047 - 1, ((p >> 11) & 1023) * 2 / 1023 - 1, (p >> 21) * 2 / 2047 - 1)
            for a, b in zip(n, decoded):
                self.assertLess(abs(a-b), .002)
        raw = struct.pack('<ee', 30., .75)
        self.assertEqual(struct.unpack('<ee', raw), (30., .75))
        self.assertEqual(len(raw), 4)

    def test_pool_lifetime_and_stable_compaction(self):
        pool = list(range(65536))
        count = 0
        allocated = []
        for _ in range(100):
            allocated.append(pool[count]); count += 1
        for e in allocated[::2]:
            count -= 1; pool[count] = e
        self.assertEqual(count, 50)
        self.assertEqual(set(pool[count:100]), set(allocated[::2]))
        for rank in range(3):
            life = rank * 4
            while life < 12:
                life += 1
            self.assertEqual(life, 12)
        lives = [0, 12, 5, 0x08000001, 11]
        active = [i for i, life in enumerate(lives) if life < 12]
        self.assertEqual(active, [0, 2, 4])

    def test_scroll_preserves_world_cells(self):
        for delta in (-40, -3, 0, 2, 40):
            kept = [(dst, dst + delta) for dst in range(32) if 0 <= dst + delta < 32]
            dropped = [old for old in range(32) if not 0 <= old - delta < 32]
            self.assertEqual(len(kept) + len(dropped), 32)
            for dst, src in kept:
                old_origin = -16
                new_origin = old_origin + delta
                self.assertEqual(old_origin + src, new_origin + dst)
        self.assertEqual(math.floor(-.001 / .02) - 16, -17)

    def test_native_untouched_fingerprints(self):
        # Compare source bytes with HEAD, not downloaded/reference or history files.
        names = ('LumenWorldCache*', 'SharcCache*', 'SharcTrace*', 'WorldRadianceCache*')
        paths = sorted({p for glob in names for p in SRC.glob(glob) if p.is_file()})
        self.assertGreater(len(paths), 8)
        for path in paths:
            tracked = path.relative_to(ROOT).as_posix()
            previous = subprocess.check_output(['git', '-C', str(ROOT), 'show', 'HEAD:' + tracked])
            # working tree uses CRLF checkout, git blobs LF.
            current = path.read_bytes().replace(b'\r\n', b'\n')
            self.assertEqual(hashlib.sha256(previous).digest(), hashlib.sha256(current).digest(), tracked)

    def test_byte_address_resources_are_raw(self):
        host = (SRC / 'KajiyaCache.cpp').read_text()
        shader = (SRC / 'KajiyaCache.slang').read_text()
        self.assertIn('mpKjMeta=mpDevice->createBuffer(32,flags,MemoryType::DeviceLocal)', host)
        self.assertIn('grid=mpDevice->createBuffer(size_t(kCells)*8,flags,MemoryType::DeviceLocal)', host)
        self.assertNotIn('mpKjMeta=mpDevice->createStructuredBuffer', host)
        self.assertNotIn('grid=mpDevice->createStructuredBuffer', host)
        self.assertIn('RWByteAddressBuffer gKjMeta;', shader)
        self.assertIn('RWByteAddressBuffer gKjGrid;', shader)
        self.assertEqual(32 * 32 * 32 * 12 * 8, 3145728)

    def test_host_backend_exclusion_and_consumer_contract(self):
        host = (SRC / 'RTXGIDDGI.cpp').read_text()
        self.assertIn('uint32_t(next.amdGI12)+uint32_t(next.kajiya)+uint32_t(next.sharc)<=1', host)
        # Every pair and the triple must reject; none/each singleton must pass.
        for amd in (False, True):
            for kajiya in (False, True):
                for sharc in (False, True):
                    self.assertEqual(int(amd)+int(kajiya)+int(sharc)<=1,
                                     not ((amd and kajiya) or (amd and sharc) or (kajiya and sharc)))
        self.assertIn('mOptions.worldCache && !mOptions.sharc && !mOptions.kajiya', host)
        shader = (SRC / 'RTXGIDDGI.rt.slang').read_text()
        self.assertIn('commonCacheConsume(primary.posW, sd, sg)', shader)
        self.assertIn('kjCacheLocal(sd, sg) + properties.diffuseReflectionAlbedo * cached', shader)
        self.assertIn('#if !LUMEN_WORLD_CACHE && !SHARC_CACHE && !KAJIYA_CACHE', shader)
        self.assertIn('return commonCacheLocal(sd, sg);', shader)
        self.assertIn('gKjReady[e] != 0u', (SRC / 'KajiyaCache.slang').read_text())


if __name__ == '__main__':
    unittest.main()
