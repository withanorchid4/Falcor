"""Read-only CPU ray evidence analysis; no plots, performance claims or gate waiver."""
import argparse, hashlib, json
from pathlib import Path
def metric(rows, result_key, truth_key):
    out=dict(rays=len(rows),truthHits=0,truthMisses=0,decidedHits=0,decidedMisses=0,unresolved=0,FN=0,FP=0,maxDepthError=0,flags={})
    for r in rows:
        q=r[result_key];hit,t,flags=q[:3];truth=r[truth_key];out['truthHits' if truth>=0 else 'truthMisses']+=1
        k=str(flags);out['flags'][k]=out['flags'].get(k,0)+1
        # Hybrid result may contain a candidate AND flag 16 when the other query
        # is unresolved. Such a candidate is never classified as a decided hit.
        unresolved=(flags!=0 and not hit) if result_key!='result' else ((r['sheetResult'][2]!=0 and not r['sheetResult'][0]) or (r['closedResult'][2]!=0 and not r['closedResult'][0]))
        if unresolved:out['unresolved']+=1;continue
        out['decidedHits' if hit else 'decidedMisses']+=1
        if hit:
            if truth<0:out['FP']+=1
            else:out['maxDepthError']=max(out['maxDepthError'],abs(t-truth))
        elif truth>=0:out['FN']+=1
    return out
def main():
    p=argparse.ArgumentParser();p.add_argument('directories',nargs='+',type=Path);a=p.parse_args()
    for d in a.directories:
        rows=[json.loads(l) for l in (d/'rays.jsonl').read_text(encoding='utf-8').splitlines()]
        report={'sheetVsCell':metric(rows,'sheetResult','sheetCellGT'),'closedVsOpaqueClosedTriangle':metric(rows,'closedResult','closedTriangleGT'),'hybridVsModel':metric(rows,'result','modelGT'),'hybridVsOpaqueTriangle':metric(rows,'result','opaqueTriangleGT'),'interpretation':'Unresolved is excluded from decided FN/FP, never treated as miss. Zero decided FN/FP does not establish quality. CPU timings are resource preflight only.','sourceHashes':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir() if p.suffix in ('.cpp','.h','.py')},'raySHA256':hashlib.sha256((d/'rays.jsonl').read_bytes()).hexdigest()}
        (d/'query-analysis.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(str(d));print(json.dumps(report,indent=2))
if __name__=='__main__':main()
