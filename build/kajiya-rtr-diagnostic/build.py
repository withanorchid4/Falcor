from pathlib import Path
import re,subprocess,shutil,sys
R=Path(r'C:/workspace/1116GitFalcor/Falcor');O=Path(__file__).resolve().parent
P=R/'build/windows-vs2022/Source/RenderPasses/RTXGIDDGI'
lines=(P/'RTXGIDDGI.dir/Release/RTXGIDDGI.tlog/CL.command.1.tlog').read_text(encoding='utf-16').splitlines()
commands=[]
names=[p.stem for p in sorted((R/'Source/RenderPasses/RTXGIDDGI').glob('*.cpp'))]
assert 'mDiagnosticRTRState' in (O/'source/RTXGIDDGI.h').read_text(), 'Run patch_host.py first.'
for name in names:
    assert (O/'source'/(name+'.cpp')).exists(), 'Missing diagnostic CPU source: '+name
    idx=next(i for i,x in enumerate(lines) if x.startswith('^') and x.upper().endswith('\\'+name.upper()+'.CPP'))
    cmd=lines[idx+1]
    cmd=re.sub(r'/Fo"[^"]*"','/Fo"'+(O/(name+'.obj')).as_posix()+'"',cmd,flags=re.I)
    cmd=re.sub(r'/Fd"[^"]*"','/Fd"'+(O/'compile.pdb').as_posix()+'"',cmd,flags=re.I)
    cmd,count=re.subn(r' C:\\WORKSPACE\\.*\\'+name.upper()+r'.CPP$', ' "'+(O/'source'/(name+'.cpp')).as_posix()+'"',cmd,flags=re.I)
    assert count==1, 'Could not redirect compile input: '+name
    cmd+=' /I"'+(R/'Source/RenderPasses/RTXGIDDGI').as_posix()+'"'
    response=O/(name+'.rsp');response.write_text(cmd);commands.append('cl.exe @"'+str(response)+'"\nif errorlevel 1 exit /b 1')
ln=(P/'RTXGIDDGI.dir/Release/RTXGIDDGI.tlog/link.command.1.tlog').read_text(encoding='utf-16').splitlines();link='\n'.join(ln[1:])
for key,filename in [('OUT','RTXGIDDGI.dll'),('PDB','RTXGIDDGI.pdb'),('IMPLIB','RTXGIDDGI.lib')]:link=re.sub('/'+key+r':"[^"]*"','/'+key+':"'+(O/filename).as_posix()+'"',link,flags=re.I)
for name in names:
    link,count=re.subn(r'RTXGIDDGI.DIR\\RELEASE\\'+name+r'.OBJ','"'+(O/(name+'.obj')).as_posix()+'"',link,flags=re.I)
    assert count==1, 'Could not replace original CPU object: '+name
(O/'link.rsp').write_text(link)
vc=r'C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat'
(O/'compile.cmd').write_text('@echo off\ncall "'+vc+'"\n'+'\n'.join(commands)+'\nlink.exe @"'+str(O/'link.rsp')+'"\n')
if '--prepare-only' in sys.argv:
    print('Prepared isolated compilation/link responses for',len(names),'CPU translation units; no compiler or linker executed.')
    raise SystemExit(0)
with (O/'host-build.log').open('w') as log:p=subprocess.run(['cmd','/c',str(O/'compile.cmd')],cwd=P,stdout=log,stderr=subprocess.STDOUT)
print('Host build:',p.returncode)
if p.returncode:print((O/'host-build.log').read_text(errors='replace')[-6000:]);raise SystemExit(p.returncode)
shutil.copy2(O/'RTXGIDDGI.dll',O/'runtime/plugins/RTXGIDDGI.dll')
