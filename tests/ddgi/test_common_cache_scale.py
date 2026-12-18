"""CPU math/source contracts, not GPU validation of common spatial scale."""
import math
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'Source/RenderPasses/RTXGIDDGI'
MIN, FIRST = .128, 1.792

def level(r):
    return max(0, math.floor(math.log2(max(2*r/FIRST, 1e-30))))

class CommonScale(unittest.TestCase):
    def test_sdk_actual_formula(self):
        sdk = (ROOT/'external/sharc/include/HashGridCommon.h').read_text()
        self.assertIn('clamp(gridLevel, 1.0f', sdk)
        self.assertIn('float(gridLevel) - gridParameters.levelBias', sdk)
        bias, scale = 2-math.log2(FIRST), FIRST/(2*MIN)
        for k in range(12):
            edge = FIRST*2**k
            for factor in [.999999, 1.000001]:
                r = edge*factor
                sdk_level = int(max(1, math.log2(r)+bias))
                sdk_width = 2**(sdk_level-bias)/scale
                self.assertAlmostEqual(sdk_width, MIN*2**level(r), places=8)

    def test_kajiya_ball_fits_for_camera_phase_and_normal_bias(self):
        # r/cell < first/min <=14 for every selected level, including level0.
        # floor(frac(eye/cell)+delta/cell+n/2)+16 is in [1,31].
        for c in range(12):
            d = MIN*2**c
            r = FIRST*2**c*(1-1e-9)
            for frac in [0, 1e-8, .25, .5, .75, 1-1e-8]:
                for sign in [-1, 1]:
                    for normal in [-1, 0, 1]:
                        coord = math.floor(frac+sign*r/d+normal*.5)+16
                        self.assertTrue(0 <= coord <= 31, (c,frac,sign,normal,coord))
        self.assertEqual(level(FIRST*2**11*(1+1e-8)), 12)
        text = (SRC/'KajiyaCache.slang').read_text()
        self.assertIn('c >= 12u) return 0xffffffffu', text)
        self.assertIn('any(local < 0) || any(local > 31)', text)
        self.assertIn('InterlockedAdd(gKjStats[8],1u)', text)

    def test_amd_representation_not_equal_keys(self):
        s = (SRC/'AmdGI12HashGrid.slang').read_text()
        self.assertIn('uint(hit_distance < hit_tile_size)', s)
        self.assertIn('float3 signed_d = floor', s)
        self.assertIn('cell_offset = uint2(e.y, e.z)', s)
        self.assertIn('cell_offset = uint2(e.x, e.z)', s)
        self.assertIn('cell_offset = uint2(e.x, e.y)', s)
        self.assertIn('hit_cell_size = gAmdCommonMin * exp2(log_step_multiplier)', s)
        # Native mip0 cells are 2D direction-projected, not 3D WC/SH/KJ voxels.
        self.assertIn('tile_cell_ratio', s)

    def test_kajiya_unselected_keeps_cold_and_ready_state(self):
        shader = (SRC/'KajiyaCache.cs.slang').read_text().split('void sumIrradiance(', 1)[1]
        self.assertLess(shader.index('if(!kjUpdateSelected(e))return;'), shader.index('for(uint bin='))
        self.assertLess(shader.index('if(!kjUpdateSelected(e))return;'), shader.index('gKjReady[e]=1u;'))
        for stride in [1, 2, 3, 4, 16, 64]:
            for entry in [0, 1, 7, 63]:
                ready, sh, publications = False, 0., 0
                for frame in range(2*stride):
                    old = ready, sh
                    selected = entry % stride == frame % stride
                    if selected:
                        sh = 8. if not ready else sh*.75+8.*.25
                        ready = True
                        publications += 1
                    else:
                        self.assertEqual((ready, sh), old)
                    if frame < entry % stride:
                        self.assertFalse(ready)  # cold must not become ready-black
                self.assertEqual(publications, 2)
                self.assertEqual(sh, 8.)

    def test_kajiya_native_direction_budgets(self):
        cache = (SRC/'KajiyaCache.slang').read_text()
        trace = (SRC/'KajiyaTrace.slang').read_text()
        self.assertIn('uint period = 16u / samplesPerFrame;', cache)
        self.assertIn('uint xy = sample * period + frame % period;', cache)
        self.assertIn('uint neighbor=i^bit;', trace)
        self.assertIn('kajiyaSamplesPerFrame = 4, kajiyaValidationSamplesPerFrame = 4', (SRC/'RTXGIDDGI.h').read_text())

        def bins(count, frame):
            period = 16 // count
            for sample in range(count):
                xy = sample * period + frame % period
                yield xy ^ ((xy & 4) >> 2)

        for fresh in (1, 2, 4):
            self.assertEqual(sorted(b for f in range(16 // fresh) for b in bins(fresh, f)), list(range(16)))
            for validation in (1, 2, 4):
                for frame in range(16):
                    # Native validation can limit adjacent reservoirs. No two lanes may write one bin.
                    writes = list(bins(validation, frame))
                    bit = 16 // fresh
                    while bit < 16 // validation:
                        writes.extend(b ^ bit for b in bins(validation, frame))
                        bit *= 2
                    self.assertEqual(len(writes), len(set(writes)))
                    self.assertTrue(all(0 <= b < 16 for b in writes))

    def test_amd_each_tile_visits_all_halton_phases(self):
        shader = (SRC/'AmdGI12Probe.cs.slang').read_text()
        self.assertIn('gAmdUpdateStride == 1u ? g_FrameIndex : g_FrameIndex / gAmdUpdateStride + did * 73u', shader)
        for stride in range(1, 65):
            for tile in [0, 1, 7, 63, 256, 1023]:
                frames = [ordinal*stride+tile % stride for ordinal in range(256)]
                phases = [(f if stride == 1 else f//stride+tile*73) & 255 for f in frames]
                self.assertEqual(len(set(phases)), 256, (stride, tile))
                if stride == 1:
                    self.assertEqual(phases, list(range(256)))

    def test_budget_temporal_and_default_contracts(self):
        h = (SRC/'RTXGIDDGI.h').read_text()
        self.assertIn('bool commonScaleEnabled = false', h)
        self.assertIn('sharcUpdateDownsample = 5, kajiyaUpdateStride = 1, amdGI12UpdateStride = 1', h)
        kj = (SRC/'KajiyaTrace.slang').read_text()
        self.assertEqual(kj.count('gKjFrame/gKjUpdateStride'),2)
        self.assertIn('entry % gKjUpdateStride == gKjFrame % gKjUpdateStride', (SRC/'KajiyaCache.slang').read_text())
        amd = (SRC/'AmdGI12Probe.cs.slang').read_text()
        self.assertIn('did % gAmdUpdateStride != g_FrameIndex % gAmdUpdateStride', amd)
        sh = (SRC/'SharcCache.cpp').read_text()
        self.assertIn('cb["gSharcHistory"] = 20u', sh)
        self.assertIn('mOptions.sharcUpdateDownsample', sh)

if __name__ == '__main__':
    unittest.main()
