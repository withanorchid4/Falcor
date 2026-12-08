"""Run sequential independent processes; retain every sample and process log."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--out',type=Path,default=ROOT/'build/ast-village-1204')
    args=parser.parse_args(); args.out=args.out.resolve(); args.out.mkdir(parents=True,exist_ok=True)
    jobs=[(view,.001,i) for i in range(3) for view in ['overview','low']]
    jobs += [(view,.0001,0) for view in ['overview','low']]
    for view,eps,index in jobs:
        label=f'{view}-e{str(eps).split(".")[1]}-p{index}'
        out=args.out/label
        if (out/'report.json').exists():
            print(f'reusing completed {label}',flush=True); continue
        command=[sys.executable,'-B',str(HERE/'benchmark.py'),'--out',str(out),'--view',view,
                 '--eps',str(eps),'--reference-cache',str(args.out/f'reference-{view}.npz'),
                 '--frames','30','--warmup','10','--seed',str(1204+index)]
        print(f'starting {label}',flush=True)
        with (args.out/(label+'.log')).open('w',encoding='utf-8') as log:
            subprocess.run(command,cwd=args.out,stdout=log,stderr=subprocess.STDOUT,check=True)
        report=json.loads((out/'report.json').read_text())
        print(json.dumps({label:{a:round(s['ms_median'],4) for a,s in report['algorithms'].items()}}),flush=True)


if __name__=='__main__': main()
