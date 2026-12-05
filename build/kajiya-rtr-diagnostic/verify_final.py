from pathlib import Path
import json,hashlib,subprocess
O=Path(__file__).resolve().parent;R=O.parents[1]
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest().upper()
before=json.loads((O/'production-before.json').read_text())
protected={p:sha(p)==h.upper() for p,h in before.items()}
manifest=json.loads((O/'revisions/final/hashes.json').read_text(encoding='utf-8-sig'))
frozen={r['Path']:sha(r['Path'])==r['Hash'].upper() for r in manifest}
runtime={p.name:sha(p)==sha(O/'runtime/shaders/RenderPasses/RTXGIDDGI'/p.name) for p in (O/'revisions/final/shaders').iterdir()}
result={'productionFilesUnchanged':all(protected.values()),'protectedFiles':protected,'finalSnapshotValid':all(frozen.values()),'snapshotFiles':frozen,'runtimeShadersMatch':runtime,'runtimePluginMatches':sha(O/'RTXGIDDGI.dll')==sha(O/'runtime/plugins/RTXGIDDGI.dll'),'formalGitStatus':subprocess.check_output(['git','status','--short'],cwd=R,text=True),'nativeGitStatus':subprocess.check_output(['git','status','--short'],cwd=R.parent/'kajiya',text=True),'nativeCommit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=R.parent/'kajiya',text=True).strip(),'PTSeconds':0}
(O/'verification-final.json').write_text(json.dumps(result,indent=2))
assert result['productionFilesUnchanged'] and result['finalSnapshotValid'] and all(runtime.values()) and result['runtimePluginMatches']
print('FORMAL_UNCHANGED; FINAL_SNAPSHOT_AND_RUNTIME_MATCH; PT=0',result['formalGitStatus'])
