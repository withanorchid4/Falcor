"""Run actual production shader arithmetic on synthetic GPU history, without PT.

Extract the temporal kernel before material compositing; only scene/reprojection
inputs are stubbed. This catches zero-weight fast-update contamination and AO
direction cancellation without relying on a noisy rendered-image threshold.
Run as a Mogwai script with LSP_MATH_OUTPUT set to a fresh output directory.
"""
from pathlib import Path
import json, os, re, sys, traceback
if os.environ.get('LSP_MATH_PYTHON_PATH'):
    sys.path.insert(0, os.environ['LSP_MATH_PYTHON_PATH'])
import numpy as np
from falcor import *

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ['LSP_MATH_OUTPUT'])
OUT.mkdir(parents=True, exist_ok=False)

def function(source, name):
    start = re.search(r'^\w+\s+' + name + r'\([^;]*?\)\s*\{', source, re.M).start()
    opening = source.index('{', start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]

try:
    source = (ROOT/'Source/RenderPasses/RTXGIDDGI/LumenScreenProbeGather.slang').read_text()
    struct = source[source.index('struct LspProbe'):source.index('cbuffer LumenScreenProbeCB')]
    temporal = function(source, 'lspTemporal').split('    float3 indirect=0.f;')[0] + '}\n'
    screen = function(source, 'lspScreenData')
    acceptance = screen[screen.index('    float relative='):screen.index('    float basis[9]')]
    helpers = '\n'.join(function(source, name) for name in (
        'lspUniformCount','lspCoord','lspHammersley','lspJitter','lspProbeTile',
        'lspPlaneWeight','lspAOPixel','lspReadAO'))
    shader = struct + '''
static const uint2 gFrameDim=uint2(3,3), gLspGrid=uint2(2,2);
static const uint gLspFrame=1, gLspValid=1;
static const bool gLspAOEnabled=true;
cbuffer Test { uint phase; }
#define gLspTemporalMaxFrames (phase==5?32.f:10.f)
#define gLspScreenHistoryValid (phase != 3)
RWTexture2D<float4> gLspResolved,gLspLightingHistory,gLspGeometryHistory;
RWTexture2D<float4> gLspLightingOut,gLspGeometryOut,gLspAOOut;
RWTexture2D<float4> gLspAOFull,gLspAOHistory,gLspShortAO;
RWTexture2D<uint> gVBuffer;
RWStructuredBuffer<float4> checks;
struct TestHit { bool isValid() { return true; } };
TestHit HitInfo(uint value) { return (TestHit)0; }
LspProbe lspLoadProbe(uint2 pixel) {
    LspProbe p=(LspProbe)0; p.valid=1;p.pixel=pixel;
    p.depth=10;p.position=float3(0,0,10);p.normal=float3(0,0,1);return p;
}
float2 lspPreviousUV(LspProbe p) {
    return (float2(1.5,1.5)+float2(phase==0?0:.25,0))/float2(gFrameDim);
}
bool lspHistoryTapValid(LspProbe p,float4 geometry) { return geometry.w>0; }
''' + helpers + '''
[numthreads(8,8,1)]
void initialize(uint3 id:SV_DispatchThreadID) {
    uint2 q=id.xy;if(any(q>=gFrameDim))return;
    bool high=q.x==2&&q.y==1;
    gLspResolved[q]=float4(0,0,0,.001);
    gLspLightingHistory[q]=float4(1,1,1,9);
    gLspGeometryHistory[q]=float4(0,0,10,high?(phase==2?0:1.9):1);
    if(phase==5) { gLspLightingHistory[q].w=40;gLspGeometryHistory[q].w=1; }
    gLspAOFull[q]=float4(q.x==1&&q.y==1?float3(0,1,0):float3(1,0,0),1);
    gLspAOHistory[q]=float4(1,0,0,1);
    if(phase==4) {gLspAOFull[q]=0;gLspAOHistory[q]=0;}
    gLspShortAO[q]=float4(q.x==0?float3(1,0,0):float3(0,1,0),1);
    gVBuffer[q]=1;
}
bool screenAcceptance(LspProbe p,LspProbe n,uint lane) {
''' + acceptance + '''
    return accepted;
}
[numthreads(1,1,1)]
void arithmetic() {
    LspProbe p=lspLoadProbe(uint2(16,8)), n=p;
    checks[0]=float4(float2(lspProbeTile(1,p)),float2(lspProbeTile(4,p)));
    p.depth=10;p.position=float3(0,0,.2);n.depth=1;n.position=0;
    checks[1]=float4(screenAcceptance(p,n,0),0,0,0);
    n.position=float3(0,0,10);
    checks[2]=lspReadAO(uint2(2,1),n);
    n.position=float3(0,0,100);
    checks[3]=lspReadAO(uint2(2,1),n);
}
[numthreads(8,8,1)]
''' + temporal
    (OUT/'extracted.slang').write_text(shader)
    device=Device(type=DeviceType.D3D12)
    flags=ResourceBindFlags.ShaderResource | ResourceBindFlags.UnorderedAccess
    textures={name:device.create_texture(3,3,format=ResourceFormat.RGBA32Float,mip_levels=1,bind_flags=flags)
              for name in ('gLspResolved','gLspLightingHistory','gLspGeometryHistory',
                'gLspLightingOut','gLspGeometryOut','gLspAOOut','gLspAOFull','gLspAOHistory','gLspShortAO')}
    textures['gVBuffer']=device.create_texture(3,3,format=ResourceFormat.R32Uint,mip_levels=1,bind_flags=flags)
    checks=device.create_structured_buffer(16,4,bind_flags=flags)
    passes={entry:ComputePass(device,string=shader,cs_entry=entry) for entry in ('initialize','lspTemporal','arithmetic')}
    # Bind only each entry point's live resources (ShaderVar has no Python
    # reflection validity binding).
    resources=dict(textures,checks=checks)
    bindings={
        'initialize':('gLspResolved','gLspLightingHistory','gLspGeometryHistory','gLspAOFull','gLspAOHistory','gLspShortAO','gVBuffer'),
        'lspTemporal':('gLspResolved','gLspLightingHistory','gLspGeometryHistory','gLspLightingOut','gLspGeometryOut','gLspAOFull','gLspAOHistory','gLspAOOut'),
        'arithmetic':('gLspShortAO','checks'),
    }
    for entry,p in passes.items():
        for name in bindings[entry]: p.root_var[name]=resources[name]
    records=[]
    for phase in range(6):
        for entry in ('initialize','lspTemporal'):
            p=passes[entry];p.root_var['Test']['phase']=phase;p.execute(3,3)
        lighting=textures['gLspLightingOut'].to_numpy()[1,1]
        ao=textures['gLspAOOut'].to_numpy()[1,1]
        expected_frames=32. if phase==5 else 0. if phase==3 else 7.75 if phase in (1,4) else 10.
        np.testing.assert_allclose(lighting,[expected_frames/(1+expected_frames)]*3+[expected_frames],atol=2e-6)
        np.testing.assert_allclose(ao[3],0. if phase==4 else 1.,atol=2e-6)
        np.testing.assert_allclose(np.linalg.norm(ao[:3]),0. if phase==4 else 1.,atol=2e-6)
        records.append({'phase':phase,'lighting':lighting.tolist(),'ao':ao.tolist()})
    passes['arithmetic'].execute(1)
    values=checks.to_numpy().view(np.float32).reshape(4,4)
    np.testing.assert_array_equal(values[0],[1,0,0,0])
    assert values[1,0]==1,values
    np.testing.assert_allclose(values[2,3],1.,atol=2e-6)
    np.testing.assert_allclose(np.linalg.norm(values[2,:3]),1.,atol=2e-6)
    np.testing.assert_allclose(values[3],[0,0,1,1],atol=2e-6)
    (OUT/'checked.json').write_text(json.dumps({'temporal':records,'arithmetic':values.tolist(),'noPT':True},indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
