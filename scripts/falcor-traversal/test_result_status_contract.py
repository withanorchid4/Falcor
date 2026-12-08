"""CPU/source-contract tests only: no Slang compilation, GPU or Falcor validation."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
SHADERS = ROOT / 'Source/RenderPasses/RayTraversalExperiment'


def source(name):
    return (SHADERS / name).read_text(encoding='utf-8')


def uncomment(text):
    return re.sub(r'//[^\n]*', '', text)


class ResultStatusContractTests(unittest.TestCase):
    def setUp(self):
        self.helper = uncomment(source('ResultStatus.slang'))
        # Recognize the entire small production function, not a Python copy of it.
        # Fail closed if its syntax/control flow changes beyond this interpreter.
        pattern = r'''uint\s+resultStatus\(uint algorithm, float4 result\)\s*\{
            \s*uint flags = uint\(result.w\);
            \s*if \(algorithm == (\d+)u\)\s*\{
            \s*if \(\(flags & (\d+)u\) != 0u\) return (\d+)u;
            \s*if \(\(flags & (\d+)u\) != 0u\) return (\d+)u;
            \s*\}
            \s*if \(\(flags & (\d+)u\) != 0u\) return (\d+)u;
            \s*return (\d+)u;\s*\}'''
        # Whitespace is irrelevant to this deliberately narrow source grammar.
        pattern = re.sub(r'\s+', '', pattern).replace(r'\s*', '').replace(r'\s+', '')
        match = re.search(pattern, re.sub(r'\s+', '', self.helper))
        self.assertIsNotNone(match, 'Update contract interpreter for changed production helper')
        values = tuple(map(int, match.groups()))
        self.special = values[0]
        self.rules = [(values[1], values[2]), (values[3], values[4])]
        self.common = (values[5], values[6])
        self.normal = values[7]

    def classify(self, algorithm, flags):
        rules = self.rules if algorithm == self.special else []
        for mask, status in rules + [self.common]:
            if flags & mask:
                return status
        return self.normal

    def test_production_helper_all_flag_combinations_and_algorithm_isolation(self):
        for algorithm in range(22):
            for flags in range(32):
                with self.subTest(algorithm=algorithm, flags=flags):
                    expected = (16 if flags & 16 else 4 if flags & 4 else 2 if flags & 2 else 0) if algorithm == 17 else (2 if flags & 2 else 0)
                    self.assertEqual(self.classify(algorithm, flags), expected)

    def test_trace_gates_hitmiss_but_preserves_budget_slot_and_abi(self):
        trace = uncomment(source('Trace.cs.slang'))
        self.assertIn('#include "ResultStatus.slang"', trace)
        self.assertRegex(trace, r'if\(ALGORITHM != 17 \|\| resultStatus\(ALGORITHM,gResult\[id.xy\]\) == 0u\)\s*\{\s*if\(gResult\[id.xy\].z>0\) WC\(20\); else WC\(21\);\s*\}')
        self.assertIn('if((uint(gResult[id.xy].w)&2u)!=0) WC(22);', trace)
        # Non-normal ID17 is excluded even if a malformed result carries z>0.
        for flags in range(32):
            for hit in (False, True):
                status = self.classify(17, flags)
                counters = [0] * 24
                if status == 0:
                    counters[20 if hit else 21] += 1
                if flags & 2:
                    counters[22] += 1
                self.assertEqual(sum(counters[20:22]), int(not (flags & 22)))
                self.assertEqual(counters[22], int(bool(flags & 2)))
        workload = source('Workload.slang')
        self.assertIn('static uint wc[24];', workload)
        self.assertIn('for(uint i=0;i<24;i++)', workload)
        cpp = source('RayTraversalExperiment.cpp')
        self.assertIn('FALCOR_CHECK(mAlgorithm==15 || mAlgorithm==16,"Workload diagnostics only support native and Snap16")', cpp)

    def test_visualize_status_precedes_both_modes_and_host_binds_algorithm(self):
        vis = uncomment(source('Visualize.cs.slang'))
        self.assertIn('#include "ResultStatus.slang"', vis)
        self.assertIn('uint gAlgorithm;', vis)
        self.assertIn('uint status=resultStatus(gAlgorithm,r);', vis)
        colors = {16: '1,1,0,1', 4: '0,1,1,1', 2: '1,0,0,1'}
        positions = []
        for status, color in colors.items():
            branch = f'if(status=={status}u){{gColor[id.xy]=float4({color});return;}}'
            self.assertIn(branch, vis)
            positions.append(vis.index(branch))
        self.assertEqual(positions, sorted(positions))
        self.assertLess(max(positions), vis.index('if(gDisplay==1)'))
        self.assertLess(max(positions), vis.index('if(r.z==0)'))
        cpp = source('RayTraversalExperiment.cpp')
        binding = 'vis["DisplayCB"]["gAlgorithm"] = mAlgorithm;'
        self.assertIn(binding, cpp)
        # The uniform is refreshed every draw, not only while creating the program.
        self.assertLess(cpp.index('auto vis = mpVisualize->getRootVar();'), cpp.index(binding))
        self.assertLess(cpp.index(binding), cpp.index('mpVisualize->execute'))
        self.assertIn('ResultStatus.slang', source('CMakeLists.txt'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
