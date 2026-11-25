"""Launch isolated Falcor processes per scene/grid; keep dense build peaks separate."""
import argparse,json,os,subprocess,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--executable',type=Path,default=ROOT/'build/falcor-traversal/runtime/Mogwai.exe')
    parser.add_argument('--output',type=Path,default=ROOT/'build/falcor-traversal/brixelizer-integrated')
    parser.add_argument('--scenes',nargs='+',default=['sponza','emerald-square'])
    parser.add_argument('--cells',nargs='+',type=float,default=[.2,.4,.8,1.6])
    parser.add_argument('--build-runs',type=int,default=3)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True);cases=[];started=time.time()
    for scene in args.scenes:
        for cell in args.cells:
            for repeat in range(args.build_runs):
                folder=out/f'run-{repeat}';config=out/f'config-{scene}-{cell:g}-{repeat}.json'
                config.write_text(json.dumps(dict(output=str(folder),scenes=[scene],cells=[cell],buildWarmup=0,buildFrames=1,generationOnly=repeat>0)),encoding='utf-8')
                env=dict(os.environ,TRAVERSAL_EXPERIMENT_CONFIG=str(config));log=out/f'{scene}-{cell:g}-{repeat}.log'
                cmd=[str(args.executable.resolve()),'--headless','--script',str(ROOT/'scripts/falcor-traversal/benchmark.py'),'--logfile',str(log.with_suffix('.falcor.log'))]
                print('RUN',scene,cell,repeat,flush=True)
                with log.open('w',encoding='utf-8') as f:subprocess.run(cmd,env=env,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,check=True)
                case=json.loads((folder/scene/f'cell-{cell:g}/timings.json').read_text(encoding='utf-8'))
                if repeat==0:cases.append(case)
                else:cases[-1]['generation']+=case['generation']
                (out/'suite.json').write_text(json.dumps(dict(cases=cases,buildRuns=args.build_runs,build_method='One build per fresh process; no build warmup; avoids overlapping dense scratch and atlas lifetimes',elapsedSeconds=time.time()-started),indent=2),encoding='utf-8')
                print('PASS',scene,cell,repeat,flush=True)
    print('COMPLETE',len(cases),time.time()-started,flush=True)
if __name__=='__main__':main()
