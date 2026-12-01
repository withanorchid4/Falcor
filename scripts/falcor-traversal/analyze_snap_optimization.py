"""Archive source fingerprints, full workspace diff and process-level timing summaries."""
import json,hashlib,subprocess,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];base=ROOT/'build/traversal-investigation-1201/02-snap-optimization'
files=list((ROOT/'Source/RenderPasses/RayTraversalExperiment').glob('*'))+list((ROOT/'scripts/falcor-traversal').glob('*optimization.py'))
files=[p for p in files if p.is_file()]
manifest={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
manifest['runtime/plugins/RayTraversalExperiment.dll']=hashlib.sha256((base/'runtime/plugins/RayTraversalExperiment.dll').read_bytes()).hexdigest()
(base/'source-sha256.json').write_text(json.dumps(manifest,indent=2))
(base/'working-tree.patch').write_bytes(subprocess.check_output(['git','diff','--binary'],cwd=ROOT))
(base/'git-status.txt').write_bytes(subprocess.check_output(['git','status','--short'],cwd=ROOT))
(base/'git-head.txt').write_bytes(subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT))
rows=[]
for seed in (1201,2201,3201):
    r=json.loads((base/f'timing-{seed}-r2/results.json').read_text());assert r['complete']
    med=r['medians'];rows.append({'seed':seed,'mediansMs':med,'relativeChangePercent':{v:(med[v]/med['0']-1)*100 for v in med},'samplesPerVariant':180,'blocksPerVariant':6})
summary={'independentProcesses':3,'processes':rows,'medianOfProcessMediansMs':{v:statistics.median(x['mediansMs'][v] for x in rows) for v in rows[0]['mediansMs']},'notes':['Within-process frames are not independent replicates.','Paired process-level relative changes are descriptive; no significance claim.','No ISA/disassembly inspection; source hoisting is not proof of hardware instruction reduction.']}
(base/'summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
(base/'reproduce.txt').write_text('From C:/workspace/1124RayTracing; ensure no GPU workloads concurrent. All Mogwai cwd are isolated.\npython scripts/falcor-traversal/build_plugin.py --reference-root C:/workspace/1116GitFalcor/Falcor --output build/traversal-investigation-1201/02-snap-optimization --native-sdk build/amd-native/FidelityFX-SDK\npython scripts/falcor-traversal/run_snap_optimization.py --phase qa --tag NEW_UNIQUE_TAG\npython scripts/falcor-traversal/run_snap_optimization.py --phase timing --tag NEW_UNIQUE_TAG\npython scripts/falcor-traversal/analyze_snap_optimization.py\nAnalysis currently names original r2 tags; change inputs explicitly for a reproduction, never overwrite original records.\n')
