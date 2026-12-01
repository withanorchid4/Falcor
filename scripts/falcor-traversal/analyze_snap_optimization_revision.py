"""Independent recomputation from archived raw timing samples; preserves original summary."""
import json,statistics,hashlib,math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];base=ROOT/'build/traversal-investigation-1201/02-snap-optimization'
processes=[];all_values=[];sequences={v:[] for v in (0,1,2,4,8,15)}
for seed in (1201,2201,3201):
    path=base/f'timing-{seed}-r2/results.json';r=json.loads(path.read_text());assert r['complete']
    variants=r['variants'];assert len(variants)==6 and len(set(variants))==6
    orders=r['blockOrders'];assert len(orders)==6
    for order in orders:assert sorted(order)==sorted(variants)
    samples=r['samples'];assert len(samples)==1080
    assert len({(x['block'],x['opt'],x['frame']) for x in samples})==1080
    for block in range(6):
        observed=[]
        for x in samples:
            if x['block']==block and (not observed or observed[-1]!=x['opt']):observed.append(x['opt'])
        assert observed==orders[block]
        for opt in variants:
            subset=[x for x in samples if x['block']==block and x['opt']==opt]
            assert len(subset)==30 and sorted(x['frame'] for x in subset)==list(range(30))
    medians={};ranges={};sequence_hash={}
    for opt in variants:
        selected=[x for x in samples if x['opt']==opt];assert len(selected)==180
        assert all(x['buildCount']==1 and x['workloadCounterElements']==0 for x in selected)
        values=[x['traceMs'] for x in selected];assert all(math.isfinite(x) and x>0 for x in values)
        medians[str(opt)]=statistics.median(values);assert medians[str(opt)]==r['medians'][str(opt)]
        ranges[str(opt)]={'min':min(values),'max':max(values),'distinctValues':len(set(values))}
        h=hashlib.sha256(json.dumps(values).encode()).hexdigest();sequence_hash[str(opt)]=h;sequences[opt].append(h);all_values.extend(values)
    processes.append({'seed':seed,'rawResultsSha256':hashlib.sha256(path.read_bytes()).hexdigest(),'verifiedSamples':len(samples),'verifiedBlocks':6,'samplesPerOptPerBlock':30,'recomputedMediansMs':medians,'relativeChangePercent':{v:(medians[v]/medians['0']-1)*100 for v in medians},'retainedRanges':ranges,'orderedSampleSequenceSha256':sequence_hash})
step=.000256
summary={'analysisRevision':3,'independentProcesses':3,'verifiedTotalSamples':len(all_values),'processes':processes,'observedSampleGridMs':step,'maxDistanceToGridMs':max(abs(x-round(x/step)*step) for x in all_values),'combinationMedianDifferenceInObservedGridUnits':[(x['recomputedMediansMs']['0']-x['recomputedMediansMs']['15'])/step for x in processes],'distinctOrderedSequencesAcrossProcesses':{str(v):len(set(h)) for v,h in sequences.items()},'disclosures':['All raw outliers retained; medians recomputed, existing medians checked, no filtering.','Observed .000256 ms sample quantization is not a verified hardware timestamp resolution: device timestamp frequency was not archived.','opt in samples is requested opt with per-frame Pass property assertion, not independent GPU verification.','Original source/DLL fingerprints were collected after runs, not cryptographically bound at each process launch. Supplemental QA launch verified unchanged core source and DLL against that archive.','Three processes are independent repetitions; 180 within-process frames are not independent repetitions.','ISA not inspected; source hoisting is not proven hardware instruction reduction.']}
path=base/'summary-analysis-r3.json';assert not path.exists();path.write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
