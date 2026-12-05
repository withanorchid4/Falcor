from pathlib import Path
import subprocess,os,json,time,sys
O=Path(__file__).resolve().parent
cases=[
 ('default-noise','capture_noise.py',{'RTR_NOISE_OUT':str(O/'noise-final'),'RTR_LINEAR_SH':'0','RTR_RAW_CHECK':'1','RTR_RESOLVE_TAPS':'0','RTR_SAMPLES':'128'}),
 ('motion','validate_motion.py',{}),
 ('perfect-mirror-traced-emitter','validate_fixture.py',{'RTR_VALIDATION_OUT':str(O/'fixture-final-traced'),'RTR_FIXTURE_NEE':'0','RTR_FIXTURE_PERFECT':'1'}),
 ('perfect-mirror-nee','validate_fixture.py',{'RTR_VALIDATION_OUT':str(O/'fixture-final-nee'),'RTR_FIXTURE_NEE':'1','RTR_FIXTURE_PERFECT':'1'}),
 ('diffuse-nee','validate_fixture.py',{'RTR_VALIDATION_OUT':str(O/'fixture-final-diffuse'),'RTR_FIXTURE_NEE':'1','RTR_FIXTURE_PERFECT':'0','RTR_FIXTURE_DIFFUSE':'1'}),
 ('gpu-profile','profile.py',{}),
 ('glossy-nee','validate_fixture.py',{'RTR_VALIDATION_OUT':str(O/'fixture-final-glossy'),'RTR_FIXTURE_NEE':'1','RTR_FIXTURE_PERFECT':'0','RTR_FIXTURE_ROUGHNESS':'.35'}),
]
if len(sys.argv)>1:cases=[c for c in cases if c[0] in sys.argv[1:]]
results=[]
for name,script,changes in cases:
    env=dict(os.environ);env.update({'FALCOR_KAJIYA_RTR':'1','FALCOR_DEVMODE':'0','FALCOR_KAJIYA_RTR_REUSE_DIFFUSE':'0'});env.update(changes)
    start=time.monotonic();print('START',name,flush=True)
    with (O/(name+'-final-console.log')).open('w',encoding='utf-8') as log:
        result=subprocess.run([str(O/'runtime/Mogwai.exe'),'--headless','--script',str(O/script),'--logfile',str(O/(name+'-final-Mogwai.log'))],cwd=O/'runtime',env=env,stdout=log,stderr=subprocess.STDOUT)
    results.append({'case':name,'exitCode':result.returncode,'wallSeconds':time.monotonic()-start})
    (O/('final-additional-suite.json' if len(sys.argv)>1 else 'final-suite.json')).write_text(json.dumps(results,indent=2));print('END',results[-1],flush=True)
    if result.returncode:sys.exit(result.returncode)
