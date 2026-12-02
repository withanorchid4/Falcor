"""CPU dispatch and scene-lifecycle regression checks; no GPU needed."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]

class HostContracts(unittest.TestCase):
    def test_shadow_dispatch_boundary_and_4k(self):
        row = 65535 * 32
        for total in (1, row-1, row, row+1, 2*row-1, 4147200):
            x, y = min(total,row), (total+row-1)//row
            self.assertLessEqual((x+31)//32,65535)
            self.assertLessEqual(y,65535)
            self.assertGreaterEqual(x*y,total)
            # Flatten row starts exactly, and native count guard removes tail.
            self.assertEqual((y-1)*row+x, x*y)
        rays=((3840+15)//16)*((2160+15)//16)*64
        self.assertEqual(rays,2073600)
        self.assertLessEqual(rays,row)
        self.assertEqual((2*rays+row-1)//row,2)

    def test_scene_and_recompile_invalidate_compute_programs(self):
        source=(ROOT/'Source/RenderPasses/RTXGIDDGI/RTXGIDDGI.cpp').read_text()
        scene=source.split('void RTXGIDDGI::setScene',1)[1].split('void RTXGIDDGI::onSceneUpdates',1)[0]
        self.assertIn('mAmdGI12 = AmdGI12State{};',scene)
        update=source.split('void RTXGIDDGI::onSceneUpdates',1)[1].split('void RTXGIDDGI::buildRayProgram',1)[0]
        self.assertIn('mAmdGI12.passes.clear(); mAmdGI12.reset = true;',update)
        programs=source.split('void RTXGIDDGI::createPrograms()',1)[1].split('void RTXGIDDGI::',1)[0]
        self.assertIn('mAmdGI12.passes.clear();',programs)

    def test_parallel_reduction_schedule(self):
        source=(ROOT/'Source/RenderPasses/RTXGIDDGI/AmdGI12Cache.cpp').read_text()
        self.assertIn('g_LightSampler_PartialMinBounds',source)
        self.assertIn('g_LightSampler_PartialMaxBounds',source)
        schedule=source.split('void RTXGIDDGI::updateAmdGI12',1)[1]
        self.assertLess(schedule.index('run("ReduceBounds"'),schedule.index('run("FinalizeBounds"'))
        self.assertLess(schedule.index('run("FinalizeBounds"'),schedule.index('run("CalculateBounds"'))

if __name__ == '__main__':
    unittest.main()
