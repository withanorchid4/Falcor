"""No-GPU negative regression tests for VVGI QA completion/input gates."""
import argparse
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('gate',Path(__file__).with_name('run_vvgi_sync_qa.py'))
gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)
spec_cpu=importlib.util.spec_from_file_location('cpu',Path(__file__).with_name('vvgi_sync_cpu_qa.py'))
cpu=importlib.util.module_from_spec(spec_cpu);spec_cpu.loader.exec_module(cpu)


class FiniteSegmentTests(unittest.TestCase):
    def check_case(self,cells,o,d,lo,hi,expected_hit,expected_flag,dims=(5,5,5),h=1):
        pool,infos=cpu.build(dims,cells)
        actual=cpu.adapter(dims,pool,infos,h,o,d,lo,hi)
        self.assertEqual(actual,cpu.literal(dims,cells,h,o,d,lo,hi))
        self.assertEqual((actual[2],actual[3]),(expected_hit,expected_flag))
        oracle=cpu.voxel_oracle(dims,cells,h,o,d,lo,hi)
        if actual[2]:
            self.assertLessEqual(abs(float(actual[0])-oracle),2e-6)
            self.assertGreaterEqual(actual[0],cpu.F(lo))
            self.assertLessEqual(actual[0],cpu.F(hi))
        return actual

    def test_occupied_inside_tail_and_epsilon(self):
        for hi in (.1,.01,1e-5,1e-7,0):
            with self.subTest(hi=hi):
                self.check_case({(0,0,0)},[.75]*3,[1,0,0],0,hi,True,0)

    def test_tmin_shift_singleton_and_safety_border(self):
        self.check_case({(0,0,0)},[.55,.75,.75],[1,0,0],.2,.2,True,0)
        self.check_case({(0,0,0)},[.25]*3,[1,0,0],0,.01,True,0)
        self.check_case({(0,0,0)},[.75]*3,[-1,0,0],0,1e-7,True,0)
        self.check_case({(0,0,0)},[.75]*3,[1,0,0],0,.1,True,0,dims=(1,1,1))

    def test_biased_leaf_must_not_be_clamped(self):
        self.check_case({(1,0,0)},[.95,.75,.75],[1,0,0],0,.01,False,16)

    def test_short_unconfirmed_is_unresolved(self):
        self.check_case(set(),[.75]*3,[1,0,0],0,0,False,16)
        self.check_case({(1,0,0)},[1,.75,.75],[-1,0,0],0,1e-7,True,0)
        self.check_case({(0,0,0)},[1,.75,.75],[-1,0,0],0,1e-7,False,16)

    def test_normal_reference_depth_is_unchanged(self):
        pool,infos=cpu.build((5,5,5),{(0,0,0)})
        r=cpu.adapter((5,5,5),pool,infos,1,[.75]*3,[1,0,0],0,10)
        self.assertTrue(r[2]);self.assertAlmostEqual(r[0],.12501,places=6)


class GateTests(unittest.TestCase):
    def fixture(self,root):
        folder=Path(root)/'fixture';folder.mkdir()
        (folder/'header.bin').write_bytes(struct.pack('<4I',1,1,1,1))
        (folder/'occupied.bin').write_bytes(struct.pack('<I',1))
        (folder/'rays.bin').write_bytes(struct.pack('<8f',.5,.5,.5,0,1,0,0,10))
        for prefix in ('cpu','gpu'):
            (folder/(prefix+'-result.bin')).write_bytes(struct.pack('<4f',.125,4,1,0))
            (folder/(prefix+'-masks.bin')).write_bytes(struct.pack('<8I',1,0,1,0,1,0,1,0))
        return folder

    def test_empty(self):
        with self.assertRaises(ValueError): gate.validate([])

    def test_duplicate(self):
        with tempfile.TemporaryDirectory() as root:
            folder=self.fixture(root)
            with self.assertRaises(ValueError): gate.validate([str(folder),str(folder/'.')])

    def test_valid_single_fixture(self):
        with tempfile.TemporaryDirectory() as root:
            folder=self.fixture(root)
            self.assertEqual(len(gate.validate([str(folder)])),1)

    def test_invalid_header_and_sizes(self):
        mutations=[('header.bin',b''),('header.bin',struct.pack('<4I',1,1,1,0)),
                   ('header.bin',struct.pack('<4I',0,1,1,1)),
                   ('header.bin',struct.pack('<4I',1,1,1,2)),
                   ('rays.bin',b''),('occupied.bin',b''),('cpu-result.bin',b''),
                   ('cpu-masks.bin',b''),('gpu-result.bin',b''),('gpu-masks.bin',b'')]
        for name,value in mutations:
            with self.subTest(name=name,size=len(value)),tempfile.TemporaryDirectory() as root:
                folder=self.fixture(root);(folder/name).write_bytes(value)
                with self.assertRaises(ValueError): gate.validate([str(folder)])


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cpu-report',type=Path)
    args=ap.parse_args()
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (GateTests,FiniteSegmentTests))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful(): raise SystemExit(1)
    if args.cpu_report:
        cfg=json.loads(args.cpu_report.read_text(encoding='utf-8'))
        folders=gate.check_inputs(cfg['fixtures'])
        print('CPU_FIXTURE_INPUT_SIZES_PASS',len(folders))
