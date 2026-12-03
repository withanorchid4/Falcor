"""CPU-only isolated plugin build. Reuses existing runtime by junction, never copies it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference-root', type=Path, default=Path('C:/workspace/1116GitFalcor/Falcor'))
    p.add_argument('--runtime', type=Path, default=ROOT/'build/global-bdf-paired-sponza-1202/gpu/runtime-r1/runtime')
    p.add_argument('--output', type=Path, default=ROOT/'build/simple-density-scenes-1203')
    a = p.parse_args(); out=a.output.resolve(); ref=a.reference_root.resolve(); runtime=a.runtime.resolve()
    names=('Falcor.h','Scene/Scene.h','Scene/SceneTypes.slang','Scene/SceneBuilder.h','RenderGraph/RenderPass.h','Utils/Scripting/Scripting.h','Utils/Properties.h')
    hashes={}
    for name in names:
        x=(ROOT/'Source/Falcor'/name).read_bytes(); y=(ref/'Source/Falcor'/name).read_bytes()
        if x != y: raise RuntimeError('ABI header drift; refusing build: '+name)
        hashes[name]=hashlib.sha256(x).hexdigest()
    if not (runtime/'Mogwai.exe').is_file(): raise FileNotFoundError(runtime)
    out.mkdir(parents=True,exist_ok=True); (out/'plugin').mkdir(exist_ok=True); (out/'source').mkdir(exist_ok=True)
    link=out/'runtime'
    if not link.exists():
        subprocess.run(['cmd.exe','/c','mklink','/J',str(link),str(runtime)],check=True)
    if link.resolve()!=runtime: raise RuntimeError('Existing runtime link points elsewhere')
    template=ref/'build/windows-vs2022/Source/RenderPasses/RenderPassTemplate/RenderPassTemplate.vcxproj'
    ns='http://schemas.microsoft.com/developer/msbuild/2003'; ET.register_namespace('',ns)
    tree=ET.parse(template)
    for parent in tree.getroot().iter():
        for child in list(parent):
            tag=child.tag.split('}')[-1]
            if tag in ('CustomBuild','ProjectReference','PostBuildEvent','PreBuildEvent','ClCompile','ClInclude') and ('Include' in child.attrib or tag.endswith('BuildEvent')):parent.remove(child)
    for e in tree.getroot().iter():
        tag=e.tag.split('}')[-1]
        if tag in ('ProjectName','TargetName'):e.text='SimpleDensitySceneControl'
        elif tag=='OutDir':e.text=str(out/'plugin')+'\\'
        elif tag=='IntDir':e.text=str(out/'obj')+'\\'
        elif tag=='ImportLibrary':e.text=str(out/'SimpleDensitySceneControl.lib')
        elif tag=='ProgramDatabaseFile':e.text=str(out/'SimpleDensitySceneControl.pdb')
        elif tag=='AdditionalDependencies':e.text=';'.join(str((template.parent/v).resolve()) if v.startswith('..') else v for v in e.text.split(';'))
    group=ET.SubElement(tree.getroot(),'{'+ns+'}ItemGroup')
    source=out/'source/SimpleDensitySceneControl.cpp';source.write_bytes((HERE/source.name).read_bytes())
    ET.SubElement(group,'{'+ns+'}ClCompile',Include=str(source))
    project=out/'SimpleDensitySceneControl.vcxproj';tree.write(project,encoding='utf-8',xml_declaration=True)
    vswhere=Path(os.environ['ProgramFiles(x86)'])/'Microsoft Visual Studio/Installer/vswhere.exe'
    msbuild=subprocess.check_output([str(vswhere),'-latest','-requires','Microsoft.Component.MSBuild','-find',r'MSBuild\**\Bin\MSBuild.exe'],text=True).strip().splitlines()[0]
    run=subprocess.run([msbuild,str(project),'/p:Configuration=Release','/p:Platform=x64','/p:BuildProjectReferences=false','/m:2','/nologo','/v:minimal'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    (out/'build.log').write_bytes(run.stdout);print(run.stdout.decode('utf-8',errors='replace'));run.check_returncode()
    inputs=[HERE/n for n in ('SimpleDensitySceneControl.cpp','PreviewComposite.cs.slang','viewer.py','launch.py','prepare.py','cpu_qa.py','README.txt')]+[ROOT/'scripts/scenes'/n for n in ('simple_density_scene.py','SimpleDensitySponzaScale.pyscene','SimpleDensitySquareScale.pyscene')]
    for f in inputs:(out/'source'/f.name).write_bytes(f.read_bytes())
    paths=inputs+[runtime/'Mogwai.exe',runtime/'Falcor.dll',out/'plugin/SimpleDensitySceneControl.dll']
    (out/'manifest.json').write_text(json.dumps({'referenceRoot':str(ref),'runtime':str(runtime),'abiHeaders':hashes,'sha256':{str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in paths}},indent=2))

if __name__=='__main__':main()
