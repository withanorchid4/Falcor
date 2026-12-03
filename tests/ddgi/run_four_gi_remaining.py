"""Serial host orchestration after the Sponza process has finished."""
from pathlib import Path
import os, subprocess, json, time, sys
R=Path(__file__).resolve().parents[2]
O=R/'build/four-gi-scenes-20261202'
EXE=R/'build/windows-vs2022/bin/Release/Mogwai.exe'
def run(script, env, label):
    variables=dict(os.environ);variables.update(env)
    command=[str(EXE),'--headless','--width=1920','--height=1080','--script='+str(R/'tests/ddgi'/script),'--logfile='+str(O/(label+'.log'))]
    with (O/(label+'-console.log')).open('w',encoding='utf-8') as log:
        p=subprocess.run(command,env=variables,stdout=log,stderr=subprocess.STDOUT,timeout=1800)
    if p.returncode:raise RuntimeError((label,p.returncode))
    print(label,'complete',flush=True)
if __name__=='__main__':
    O.mkdir(parents=True,exist_ok=True)
    run('four_gi_pt_reference.py',{'GI_PT_OUTPUT':str(O/'emerald-reference-r2'),'GI_PT_SCENE':str(R/'scripts/scenes/EmeraldSquareLambert.pyscene'),'GI_PT_SUN':'Day','GI_PT_BUDGET_SECONDS':'240'},'emerald-pt')
    assert (O/'emerald-reference-r2/complete.json').is_file()
    assert (O/'emerald/complete.json').is_file(), 'Run the Emerald benchmark before this serial PT/capture batch'
    subprocess.run([sys.executable,'-I',str(R/'tests/ddgi/capture_four_gi_nsight.py'),str(R/'tests/ddgi/four_gi_nsight_config.json')],check=True,timeout=7200)
