"""Build only the new plugin against an existing compatible Falcor Release build.

Canonical full builds use the repository CMake target RayTraversalExperiment.
This Windows helper avoids rebuilding Falcor and creates an isolated runtime.
It never builds a reference project or writes a reference output.
"""
import argparse
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-root',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=ROOT/'build/falcor-traversal')
    parser.add_argument('--native-sdk',type=Path,help='FidelityFX SDK v1.1.4 checkout with compiled sdk/bin/ffx_sdk libraries')
    args=parser.parse_args();reference=args.reference_root.resolve();out=args.output.resolve()
    sdk=args.native_sdk.resolve() if args.native_sdk else None
    if sdk and not (sdk/'sdk/bin/ffx_sdk/ffx_backend_dx12_x64.lib').is_file():
        raise ValueError('Build the native SDK first with scripts/amd-brixelizer-native/build_native.ps1')
    if reference==out or reference in out.parents:raise ValueError('Output must be outside the reference checkout')
    # Public structures used across the plugin/DLL ABI must agree.
    for name in ('Falcor.h','Scene/Scene.h','Scene/SceneTypes.slang','RenderGraph/RenderPass.h',
                 'Core/API/Device.h','Core/API/Buffer.h','Core/API/Texture.h','Core/Pass/ComputePass.h','Utils/Properties.h'):
        if (ROOT/'Source/Falcor'/name).read_bytes()!=(reference/'Source/Falcor'/name).read_bytes():
            raise ValueError(f'Incompatible reference headers: {name}; use a full build of this checkout')
    base=reference/'build/windows-vs2022';binary=base/'bin/Release';runtime=out/'runtime'
    runtime.mkdir(parents=True,exist_ok=True)
    for p in binary.iterdir():
        if p.is_file() and p.suffix.lower() in ('.exe','.dll','.pyd','.json'):
            target=runtime/p.name
            if not target.exists():os.link(p,target)
    for name in ('D3D12','data','python','pythondist','scripts','shaders','usd'):
        target=runtime/name
        if not target.exists():os.symlink(binary/name,target,target_is_directory=True)
    (runtime/'plugins').mkdir(exist_ok=True)
    for p in (binary/'plugins').iterdir():
        target=runtime/'plugins'/p.name
        if p.is_file() and p.name!='RayTraversalExperiment.dll' and not target.exists():os.link(p,target)
    source=base/'Source/RenderPasses/RenderPassTemplate/RenderPassTemplate.vcxproj'
    namespace='http://schemas.microsoft.com/developer/msbuild/2003';ET.register_namespace('',namespace)
    tree=ET.parse(source);root=tree.getroot()
    for parent in root.iter():
        for child in list(parent):
            tag=child.tag.split('}')[-1]
            if tag in ('CustomBuild','ProjectReference','PostBuildEvent','PreBuildEvent','ClCompile','ClInclude') and (
                    'Include' in child.attrib or tag.endswith('BuildEvent')):parent.remove(child)
    for elem in root.iter():
        tag=elem.tag.split('}')[-1]
        if tag in ('ProjectName','TargetName'):elem.text='RayTraversalExperiment'
        elif tag=='OutDir':elem.text=str(runtime/'plugins')+'\\'
        elif tag=='IntDir':elem.text=str(out/'obj')+'\\'
        elif tag=='ImportLibrary':elem.text=str(out/'RayTraversalExperiment.lib')
        elif tag=='ProgramDatabaseFile':elem.text=str(out/'RayTraversalExperiment.pdb')
        elif tag=='AdditionalIncludeDirectories':
            elem.text=elem.text.replace(str(reference/'Source/Falcor').replace('/','\\'),str(ROOT/'Source/Falcor'))
        elif tag=='AdditionalDependencies':
            elem.text=';'.join(str((source.parent/val).resolve()) if val.startswith('..') else val for val in elem.text.split(';'))
    group=ET.SubElement(root,'{'+namespace+'}ItemGroup')
    ET.SubElement(group,'{'+namespace+'}ClCompile',Include=str(ROOT/'Source/RenderPasses/RayTraversalExperiment/RayTraversalExperiment.cpp'))
    if sdk:
        ET.SubElement(group,'{'+namespace+'}ClCompile',Include=str(ROOT/'Source/RenderPasses/RayTraversalExperiment/NativeBrixelizer.cpp'))
        for elem in root.iter():
            tag=elem.tag.split('}')[-1]
            if tag=='AdditionalIncludeDirectories': elem.text=str(sdk/'sdk/include')+';'+elem.text
            elif tag=='PreprocessorDefinitions':
                header=(sdk/'sdk/include/FidelityFX/gpu/brixelizer/ffx_brixelizer_trace_ops.h').as_posix()
                elem.text='FALCOR_NATIVE_BRIXELIZER=1;FALCOR_NATIVE_SDK_TRACE_HEADER="'+header+'";'+elem.text
            elif tag=='AdditionalDependencies':
                elem.text=';'.join(str(sdk/'sdk/bin/ffx_sdk'/n) for n in ('ffx_brixelizer_x64.lib','ffx_backend_dx12_x64.lib'))+';d3d12.lib;dxgi.lib;dxguid.lib;'+elem.text
    project=out/'RayTraversalExperiment.vcxproj';tree.write(project,encoding='utf-8',xml_declaration=True)
    vswhere=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
    msbuild=subprocess.check_output([str(vswhere),'-latest','-requires','Microsoft.Component.MSBuild','-find',r'MSBuild\**\Bin\MSBuild.exe'],text=True).strip().splitlines()[0]
    subprocess.run([msbuild,str(project),'/p:Configuration=Release','/p:Platform=x64','/p:BuildProjectReferences=false','/m:2','/nologo','/v:minimal'],check=True)
    print('Isolated executable:',runtime/'Mogwai.exe')


if __name__=='__main__':main()
