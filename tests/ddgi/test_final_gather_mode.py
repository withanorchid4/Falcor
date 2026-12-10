"""CPU graph/protocol contracts; runtime shader validation is a separate GPU smoke."""
from pathlib import Path
import runpy
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
HOST = (ROOT / 'Source/RenderPasses/RTXGIDDGI/RTXGIDDGI.cpp').read_text()


class Pass:
    def __init__(self, kind, properties):
        self.kind, self.properties = kind, dict(properties)

    def set_properties(self, properties):
        self.properties.update(properties)


class Graph:
    def __init__(self, name):
        self.name, self.passes, self.edges, self.outputs = name, {}, [], []

    def addPass(self, obj, name): self.passes[name] = obj
    def getPass(self, name): return self.passes[name]
    def addEdge(self, source, target): self.edges.append((source, target))
    def markOutput(self, name): self.outputs.append(name)
    def unmarkOutput(self, name): self.outputs.remove(name)


class FinalGatherModeContracts(unittest.TestCase):
    def test_four_interactive_graphs_have_ordered_bypass(self):
        mock = types.ModuleType('falcor')
        mock.RenderGraph, mock.createPass = Graph, Pass
        with patch.dict(sys.modules, falcor=mock):
            for script, variable, producer in (
                ('RTXGIDDGI.py', 'RTXGIDDGI', 'DDGI'),
                ('LumenWorldCache.py', 'LumenWorldCache', 'WorldCache'),
                ('SHaRC.py', 'SHaRC', 'WorldCache'),
                ('Kajiya.py', 'Kajiya', 'WorldCache'),
                ('DDGIKajiyaRTDGI.py', 'DDGIKajiyaRTDGI', 'DDGI'),
                ('KajiyaCacheRTDGI.py', 'KajiyaCacheRTDGI', 'WorldCache'),
            ):
                with self.subTest(script=script):
                    graph = runpy.run_path(str(ROOT / 'scripts' / script))[variable]
                    self.assertIn((producer + '.color', 'Reconstruct.completedColor'), graph.edges)
                    self.assertIn(('Reconstruct.color', 'Accumulate.input'), graph.edges)
                    key = producer + '.completedColor'
                    self.assertEqual(graph.passes['Reconstruct'].properties['completedColorKey'], key)
                    self.assertEqual(graph.passes['Accumulate'].properties['bypassDictionaryKey'], producer + '.rtdgiFiltered')
                    self.assertTrue(graph.passes['Accumulate'].properties['enabled'])
                    self.assertEqual(graph.passes['Accumulate'].properties['resetEpochDictionaryKey'], producer + '.gatherMethodEpoch')
                    self.assertTrue(graph.passes['Accumulate'].properties['temporalReprojection'])
                    self.assertEqual(graph.passes['Accumulate'].properties['reprojectionDictionaryKey'], producer + '.reprojectionGather')
                    for source, target in [('mvec','motionVectors'),('linearZ','depth'),('normW','normal')]:
                        self.assertIn(('Visibility.'+source,'Accumulate.'+target), graph.edges)
                    self.assertIn(('Accumulate.output', 'Display.src'), graph.edges)
                    self.assertEqual(graph.outputs, ['Display.dst'])
                    if 'RTDGI' in variable:
                        self.assertTrue(graph.passes[producer].properties['kajiyaRTDGI'])
                        self.assertTrue(graph.passes[producer].properties['halfResolutionGather'])

    def test_preferences_are_restored_before_property_overlay_and_forcing(self):
        begin = HOST.index('void RTXGIDDGI::setProperties')
        body = HOST[begin:HOST.index('RenderPassReflection RTXGIDDGI::reflect', begin)]
        self.assertLess(body.index('mGatherPreferences.restore(next)'), body.index('for (const auto& [name, value]'))
        self.assertLess(body.index('preferences.save(next)'), body.index('next.gatherSpecular = false'))
        self.assertIn('mGatherPreferences = preferences', body)
        self.assertIn('Conflicting final gather modes.', body)
        self.assertIn('!next.amdGI12 && !next.rasterProbeUpdate', body)
        self.assertIn('mKajiyaRTDGI = {};', body)
        self.assertIn('if (mOptions.kajiyaRTDGI || mOptions.screenProbeGather || mOptions.lumenScreenProbeGather) mGatherPreferences.restore(next)', body)
        self.assertIn('p["finalGatherMode"] = mOptions.lumenScreenProbeGather ? "LumenScreenProbeGather" : mOptions.screenProbeGather ? "ScreenProbeGather" : mOptions.kajiyaRTDGI', HOST)
        self.assertIn('p["gatherSpecular"] = mGatherPreferences.gatherSpecular', HOST)

    def test_protocol_is_opt_in_and_published_every_execute(self):
        body = HOST[HOST.index('void RTXGIDDGI::execute'):]
        self.assertIn('data.getDictionary()[getName() + ".completedColor"] = mOptions.kajiyaRTDGI || mOptions.screenProbeGather || mOptions.lumenScreenProbeGather;', body)
        self.assertLess(body.index('".rtdgiFiltered"] = false'), body.index('if (!mpScene || !mSupported)'))
        self.assertLess(body.index('executeKajiyaRTDGI(context, data);'), body.index('".rtdgiFiltered"] = true', body.index('executeKajiyaRTDGI(context, data);')))
        accum = (ROOT / 'Source/RenderPasses/AccumulatePass/AccumulatePass.cpp').read_text()
        self.assertNotIn('Kajiya', accum)
        execute = accum[accum.index('void AccumulatePass::execute'):]
        self.assertLess(execute.index('if (bypass != mWasBypassed) reset()'), execute.index('if (mAutoReset)'))
        self.assertLess(execute.index('if (bypass)'), execute.index('mFrameCount == mMaxFrameCount'))
        bypass = execute[execute.index('if (bypass)'):execute.index('if (mAutoReset)')]
        self.assertNotIn('mEnabled =', bypass)
        self.assertIn('return;', bypass)
        reconstruct = (ROOT / 'Source/RenderPasses/RTXGIDDGI/DDGIReconstruct.cpp').read_text()
        self.assertIn('source->getWidth() == output->getWidth()', reconstruct)
        self.assertLess(reconstruct.index('context->blit('), reconstruct.index('auto root=mpPass'))

    def test_bypass_views_are_single_mip_and_slice(self):
        for relative in ('Source/RenderPasses/AccumulatePass/AccumulatePass.cpp',
                         'Source/RenderPasses/RTXGIDDGI/DDGIReconstruct.cpp'):
            source = (ROOT / relative).read_text()
            self.assertIn('blit(source->getSRV(0, 1, 0, 1), output->getRTV(0, 0, 1))', source)
            self.assertNotIn('blit(source->getSRV(), output->getRTV())', source)

    def test_all_ui_branches_reach_shared_mode_selector(self):
        ui = HOST[HOST.index('bool RTXGIDDGI::renderFinalGatherModeUI'):]
        self.assertIn('mOptions.amdGI12 || mOptions.rasterProbeUpdate', ui)
        kj = ui[ui.index('if (mOptions.kajiya)'):ui.index('if (mOptions.worldCache)')]
        self.assertIn('renderFinalGatherModeUI(gather, p)', kj)
        self.assertIn('!options.kajiyaRTDGI && !options.screenProbeGather && !options.lumenScreenProbeGather && widgets.checkbox("Raster cubemap probe capture"', ui)
        wc = (ROOT / 'Source/RenderPasses/RTXGIDDGI/LumenWorldCache.cpp').read_text()
        self.assertIn('if (renderFinalGatherModeUI(gather, p))', wc)
        self.assertEqual(ui.count('renderFinalGatherModeUI(gather, p)'), 2)

    def test_checker_rejects_empty_missing_and_duplicate_runs(self):
        module = runpy.run_path(str(ROOT / 'tests/ddgi/check_final_gather_mode_smoke.py'))
        validate = module['validate_records']
        def evidence(stage, enabled):
            rtdgi = stage.startswith('rtdgi')
            gi = stage != 'rtdgi-gi-off'
            filtered = rtdgi and gi
            return {'stage': stage, 'properties': {'finalGatherMode': 'KajiyaRTDGI' if rtdgi else 'Traditional',
                    'kajiyaRTDGI': rtdgi, 'enableGI': gi},
                    'stats': {'kajiyaRTDGIStageMask': 131071 if filtered else 0,
                              'kajiyaRTDGIHistoryValid': filtered,
                              'kajiyaRTDGIAllocatedTextureBytes': 100 if rtdgi else 0},
                    'accumulatedFrameCount': 0 if filtered or not enabled else 1}
        records = [{'backend': b, 'enabled': e, 'stages': [evidence(s, e) for s in module['STAGES']]}
                   for b in module['BACKENDS'] for e in (True, False)]
        self.assertEqual(validate(records), 64)
        import copy
        for mutation in ('empty', 'missing', 'duplicate'):
            bad = copy.deepcopy(records)
            if mutation == 'empty':
                for record in bad: record['stages'] = []
            elif mutation == 'missing': bad[0]['stages'].pop()
            else: bad[-1] = copy.deepcopy(bad[0])
            with self.subTest(mutation=mutation), self.assertRaises(AssertionError): validate(bad)
        for field in ('properties', 'stats', 'accumulatedFrameCount'):
            bad = copy.deepcopy(records)
            del bad[0]['stages'][1][field]
            with self.subTest(missing=field), self.assertRaises(AssertionError): validate(bad)
        wrong = [('properties', 'finalGatherMode', 'Traditional'), ('properties', 'kajiyaRTDGI', False),
                 ('properties', 'enableGI', False), ('stats', 'kajiyaRTDGIStageMask', 0),
                 ('stats', 'kajiyaRTDGIHistoryValid', False), ('stats', 'kajiyaRTDGIAllocatedTextureBytes', 0)]
        for group, key, value in wrong:
            bad = copy.deepcopy(records)
            bad[0]['stages'][1][group][key] = value
            with self.subTest(wrong=key), self.assertRaises(AssertionError): validate(bad)
        for stage_index, group, key, value in ((0, 'stats', 'kajiyaRTDGIAllocatedTextureBytes', 100),
                (2, 'properties', 'enableGI', True)):
            bad = copy.deepcopy(records)
            bad[0]['stages'][stage_index][group][key] = value
            with self.assertRaises(AssertionError): validate(bad)
        bad = copy.deepcopy(records)
        bad[0]['stages'][2]['accumulatedFrameCount'] = 0
        with self.assertRaises(AssertionError): validate(bad)


if __name__ == '__main__':
    unittest.main()
