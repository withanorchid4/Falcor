from pathlib import Path
import os,shutil,subprocess,json,hashlib
R=Path(r'C:/workspace/1116GitFalcor/Falcor');O=Path(__file__).resolve().parent
PROD=R/'build/windows-vs2022/bin/Release';RUN=O/'runtime';SRC=O/'source'
O.mkdir(exist_ok=True);RUN.mkdir(exist_ok=True);SRC.mkdir(exist_ok=True)
protected=[R/'Source/RenderPasses/RTXGIDDGI'/n for n in ['RTXGIDDGI.cpp','RTXGIDDGI.h','KajiyaRTDGI.cpp','KajiyaRTDGI.slang','RTXGIDDGI.rt.slang']]+[PROD/'plugins/RTXGIDDGI.dll',PROD/'shaders/RenderPasses/RTXGIDDGI/KajiyaRTDGI.slang',R/'run-falcor.cmd',R/'Run-Falcor.ps1']
manifest=O/'production-before.json'
if not manifest.exists():manifest.write_text(json.dumps({str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in protected},indent=2))
for f in PROD.iterdir():
    dst=RUN/f.name
    if f.is_file() and f.suffix.lower() in ['.ini','.json','.log','.cfg','.toml']:
        if not dst.exists():shutil.copy2(f,dst)
        elif os.stat(dst).st_nlink>1:
            temp=dst.with_name(dst.name+'.isolated-tmp');shutil.copy2(dst,temp);os.replace(temp,dst)
        continue
    if dst.exists() or f.name in ['plugins','shaders','.shadercache']:continue
    if f.is_dir():subprocess.run(['cmd','/c','mklink','/J',str(dst),str(f.resolve())],check=True,capture_output=True)
    else:os.link(f,dst)
if not (RUN/'shaders').exists():shutil.copytree(PROD/'shaders',RUN/'shaders')
(RUN/'plugins').mkdir(exist_ok=True)
for f in (PROD/'plugins').iterdir():
    dst=RUN/'plugins'/f.name
    if dst.exists() or f.name=='RTXGIDDGI.dll':continue
    if f.is_file():os.link(f,dst)
for name in ['RTXGIDDGI.cpp','KajiyaRTDGI.cpp']:
    if not (SRC/name).exists():shutil.copy2(R/'Source/RenderPasses/RTXGIDDGI'/name,SRC/name)
print('Independent diagnostic source, shaders, plugin destination:',O)
