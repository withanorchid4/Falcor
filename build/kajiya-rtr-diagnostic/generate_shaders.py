from pathlib import Path
import re,json,hashlib,struct
O=Path(__file__).resolve().parent;N=Path(r'C:/workspace/1116GitFalcor/kajiya/assets/shaders');D=O/'runtime/shaders/RenderPasses/RTXGIDDGI'
data=O/'runtime/rtr-data';data.mkdir(exist_ok=True)
sobol_source=Path(r'C:/Users/luozilong01/.cargo/registry/src/rsproxy.cn-e3de039b2554c837/blue-noise-sampler-0.1.0/src/spp64.rs').read_text()
for original,filename in [('SOBOL','sobol'),('RANKING_TILE','ranking'),('SCRAMBLING_TILE','scrambling')]:
    raw=re.search(r'pub static '+original+r'.*?= &\[(.*?)\];',sobol_source,re.S)[1]
    values=[int(x) for x in re.findall(r'\d+',raw)]
    (data/(filename+'.bin')).write_bytes(struct.pack('<'+'I'*len(values),*values))
license=(Path(r'C:/workspace/1116GitFalcor/kajiya/LICENSE-MIT')).read_text()
def source(p):return (N/p).read_text()
def strip(s):return re.sub(r'^\s*#include.*$', '', s, flags=re.M)
def translate(s):
    s=re.sub(r'(^\s*#define[^\n]*)',lambda m:re.sub(r'\btrue\b','1',re.sub(r'\bfalse\b','0',m[0])),s,flags=re.M)
    s=re.sub(r'\bselect\(', 'rtrSelect(',s)
    s=s.replace('struct BrdfSample: BrdfValue {','struct BrdfSample {\n float3 value_over_pdf;float3 value;float pdf;float3 transmission_fraction;')
    for m in ['update','update_with_stream','init_with_stream','finish_stream']:
        s=re.sub(r'\b(bool|void) '+m+r'\(',r'[mutating] \1 '+m+'(',s)
    return s
common=source('inc/math_const.hlsl')+'\n'+strip(source('inc/math.hlsl'))+'\n'
common='#undef M_PI\n#undef M_E\n#undef FLT_MAX\n'+common
common+='\n'.join(strip(source(p)) for p in ['inc/color/srgb.hlsl','inc/color/ycbcr.hlsl','inc/brdf.hlsl'])
lut=strip(source('inc/brdf_lut.hlsl')).replace('bindless_textures[BINDLESS_LUT_BRDF_FG]','gRtrBrdfLut').replace('sampler_lnc','gRtrLinearSampler')
layered=strip(source('inc/layered_brdf.hlsl')).replace('apply_metalness_to_brdfs(specular_brdf, diffuse_brdf, gbuffer.metalness);','apply_metalness_to_brdfs(specular_brdf, diffuse_brdf, gbuffer.metalness);\n        specular_brdf.albedo=gbuffer.specular_f0; // Falcor material F0 bridge')
common+='\n'+lut+'\n'+layered+'\n'+strip(source('inc/reservoir.hlsl'))+'\n'+source('rtr/rtr_settings.hlsl')+'\n'+source('rtr/rtr_restir_pack_unpack.inc.hlsl')
common+='\n'+strip(source('inc/bilinear.hlsl'))+'\n'+source('inc/soft_color_clamp.hlsl')+'\n'+strip(source('inc/working_color_space.hlsl'))
image=source('inc/image.hlsl');image=image[image.index('struct IdentityImageRemap'):]
ident=image[:image.index('/// trait Remap')]
approx=image[image.index('template<typename Remap>\nfloat4 image_sample_catmull_rom_approx'):image.index('template<typename Remap>\nfloat4 image_sample_catmull_rom_9tap')]
approx=approx.replace('template<typename Remap>\n','').replace('Remap remap','IdentityImageRemap remap')
common+='\n'+ident+'\n'+approx+'\nfloat4 image_sample_catmull_rom_5tap(Texture2D<float4> tex,SamplerState s,float2 uv,float2 sz,IdentityImageRemap remap){return image_sample_catmull_rom_approx(tex,s,uv,sz,false,remap);}\n'
common+='float2 hammersley(uint i,uint n){uint j=i+1u;return float2(float(j)/n,float(reversebits(j))*2.3283064365386963e-10f);}\n'
rust=Path(r'C:/workspace/1116GitFalcor/kajiya/crates/lib/kajiya/src/renderers/rtr.rs').read_text();offsets=rust[rust.index('pub const SPATIAL_RESOLVE_OFFSETS'):]
tuples=re.findall(r'\((-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\)',offsets.replace('i32',''));assert len(tuples)==512
common+='static const int4 rtrOffsets[512]={'+','.join('int4('+','.join(t)+')' for t in tuples)+'};\n'
common=translate(common)
header='/*\n'+license+'\n*/\n// Generated from pinned upstream 9fdec0f; see generate_shaders.py.\n'
bridge=(O/'rtr_bridge.slang').read_text().replace('float4 get_uv(int2 p,float4 size){return float4((float2(p)+.5f)*size.zw,0.f,0.f);}','')
assert bridge.count('// KAJIYA_RTR_NATIVE_COMMON_INSERT')==1
bridge=bridge.replace('// KAJIYA_RTR_NATIVE_COMMON_INSERT',common)
(D/'KajiyaRTRBridge.slang').write_text(header+bridge)
maps={
 'gbuffer_tex':'gRtrPacked','depth_tex':'gKrtDepth','half_depth_tex':'gKrtHalfDepth','half_view_normal_tex':'gKrtHalfNormal',
 'ranking_tile_buf':'unusedRanking','scambling_tile_buf':'unusedScrambling','sobol_buf':'unusedSobol',
 'rng_out_tex':'gRtrRngOut','rng_output_tex':'gRtrRngOut','rng_history_tex':'gRtrRngHistory',
 'out0_tex':'gRtrCandidate0','out1_tex':'gRtrCandidate1','out2_tex':'gRtrCandidate2',
 'candidate0_tex':'gRtrCandidate0','candidate1_tex':'gRtrCandidate1','candidate2_tex':'gRtrCandidate2',
 'hit0_tex':'gRtrCandidate0','hit1_tex':'gRtrCandidate1','hit2_tex':'gRtrCandidate2',
 'irradiance_history_tex':'gRtrRadianceHistory','irradiance_out_tex':'gRtrRadianceOut',
 'ray_orig_history_tex':'gRtrOriginHistory','ray_orig_output_tex':'gRtrOriginOut',
 'ray_history_tex':'gRtrRayHistory','ray_output_tex':'gRtrRayOut',
 'reservoir_history_tex':'gRtrReservoirHistory','reservoir_out_tex':'gRtrReservoirOut',
 'hit_normal_history_tex':'gRtrNormalHistory','hit_normal_output_tex':'gRtrNormalOut',
 'reprojection_tex':'gRtrReprojection','ray_len_history_tex':'gRtrRayLengthHistory','ray_len_output_tex':'gRtrRayLengthOut',
 'restir_irradiance_tex':'gRtrRadianceOut','restir_ray_tex':'gRtrRayOut','restir_reservoir_tex':'gRtrReservoirOut','restir_ray_orig_tex':'gRtrOriginOut','restir_hit_normal_tex':'gRtrNormalOut',
 'refl_restir_invalidity_tex':'gRtrInvalidity','history_tex':'gRtrDisplayHistory',
 'spatial_resolve_offsets':'rtrOffsets','sampler_lnc':'gRtrLinearSampler','reuse_rtdgi_rays':'gRtrReuseDiffuse',
 'gbuffer_tex_size':'rtrFullSize()','output_tex_size':'rtrFullSize()',
 'frame_constants':'rtrFrame()','HALFRES_SUBSAMPLE_OFFSET':'krtPhase()',
 'hi_px_subpixels':'rtrPhases','get_uv':'rtrUV',
}
pieces=['#if KAJIYA_RTDGI && KAJIYA_CACHE\n#include "KajiyaRTRBridge.slang"\n']
pieces.append('#define USE_TEMPORAL_JITTER 1\n#define USE_HALFRES_SUBSAMPLE_JITTERING 1\n#define SAMPLING_BIAS 0.15\n')
pieces.append('Texture2D<float4> gRtrReprojection,gRtrResolveInput,gRtrCleanupInput;\nTexture2D<float> gRtrRayLengthInput;\n')
stages=[('reflection.rgen.hlsl','Trace',{},'half'),('rtr_restir_temporal.hlsl','Temporal',{},'half'),('resolve.hlsl','Resolve',{'output_tex':'gRtrResolved'},'full'),('temporal_filter.hlsl','Filter',{'input_tex':'gRtrResolveInput','output_tex':'gRtrDisplayOut','ray_len_tex':'gRtrRayLengthInput'},'full'),('spatial_cleanup.hlsl','Cleanup',{'input_tex':'gRtrCleanupInput','output_tex':'gRtrCleaned','geometric_normal_tex':'gKrtGeometricNormal'},'full')]
for filename,name,extra,size in stages:
    body=strip(source('rtr/'+filename))
    body=re.sub(r'\[\[vk::binding\([^\]]*\)\]\]\s*cbuffer\s+_\s*\{.*?\};','',body,flags=re.S)
    body=re.sub(r'^\s*\[\[vk::binding[^\n]*\n','',body,flags=re.M)
    body=re.sub(r'^\s*DEFINE_\w+\([^\n]*\n','',body,flags=re.M)
    body=re.sub(r'\[shader\([^\]]*\)\]|\[numthreads\([^\]]*\)\]','',body)
    body=body.replace(' : SV_DispatchThreadID','').replace(': SV_DispatchThreadID','')
    if name=='Trace':
        body='static const float SKY_DIST=1e4f;\n'+body
        body=body.replace('specular_brdf.albedo = lerp(0.04, gbuffer.albedo, gbuffer.metalness);','specular_brdf.albedo = gbuffer.specular_f0;')
        body=body.replace('void main() {','void main(uint2 dispatchPixel) {').replace('DispatchRaysIndex().xy','dispatchPixel')
    if name=='Resolve':
        body=body.replace('void main(uint2 px, uint2 px_tile: SV_GroupID, uint idx_within_group: SV_GroupIndex)','void main(uint2 px)')
        old_geometry='''                center_to_hit_vs = position_world_to_view(sample_hit_ws) - lerp(refl_ray_origin_vs, sample_origin_vs, RTR_NEIGHBOR_RAY_ORIGIN_CENTER_BIAS);
                center_to_hit_ws = sample_hit_ws - lerp(refl_ray_origin_ws, sample_origin_ws, RTR_NEIGHBOR_RAY_ORIGIN_CENTER_BIAS);'''
        new_geometry='''                // Affine identity: V(hit)-lerp(V(A),V(B),t) = R*(hit-lerp(A,B,t)).
                // Keep the small displacement before applying the view rotation. At
                // Sponza (507,22), the original view-position subtraction erased a
                // measured (3.5762787e-7,0,0) world displacement to exactly zero.
                center_to_hit_ws = sample_hit_ws - lerp(refl_ray_origin_ws, sample_origin_ws, RTR_NEIGHBOR_RAY_ORIGIN_CENTER_BIAS);
                center_to_hit_vs = direction_world_to_view(center_to_hit_ws);'''
        assert body.count(old_geometry)==1, 'Unexpected native ReSTIR geometry expression'
        body=body.replace(old_geometry,new_geometry,1)
        assert body.count('    float4 contrib_accum = 0.0;')==1
        body=body.replace('    float4 contrib_accum = 0.0;', '    float4 contrib_accum = 0.0;\n    uint rejectedDirectionCount=0u;',1)
        old_direction='            const float3 wi = normalize(mul(direction_view_to_world(center_to_hit_vs), tangent_to_world));'
        new_direction='''            float3 localDelta=mul(direction_view_to_world(center_to_hit_vs),tangent_to_world);
            float directionLength2=dot(localDelta,localDelta);
            // Reject only undefined numeric directions; preserve every positive
            // finite length, including real sub-micrometer displacements.
            if(!all(isfinite(localDelta))||!isfinite(directionLength2)||!(directionLength2>0.f)){
                rejectedDirectionCount++;continue;
            }
            const float3 wi = normalize(localDelta);'''
        assert body.count(old_direction)==1, 'Unexpected native resolve normalization'
        body=body.replace(old_direction,new_direction,1)
        assert body.count('    output_tex[px] = out_color;')==1
        body=body.replace('    output_tex[px] = out_color;', '''    output_tex[px] = out_color;
#if OUTPUT_DIFFUSEREFLECTANCE
    gDiffuseReflectance[px]=float4(gbuffer.specular_f0,float(rejectedDirectionCount));
#endif''',1)
    if name=='Filter':
        body=body.replace('const float4 center = linear_to_working(input_tex[px]);','if (!gRtrHistoryValid) {output_tex[px]=float4(max(0.f,input_tex[px].rgb),1.f);return;}\n    const float4 center = linear_to_working(input_tex[px]);')
    if name=='Cleanup':
        body=body.replace('output_tex[px] = center;', 'output_tex[px] = center.rgb;')
        body=body.replace('output_tex[px] = working_to_linear(float4(vsum / wsum, 1));','output_tex[px] = working_to_linear(float4(vsum / wsum, 1)).rgb;')
    # Never accept cleared history even if its random raw fields happen to match.
    if name=='Temporal':body=body.replace('if (USE_REPROJECTION_SEARCH)', 'if (gRtrHistoryValid && USE_REPROJECTION_SEARCH)')
    mapping=maps|extra
    for old,new in sorted(mapping.items(),key=lambda x:-len(x[0])):body=re.sub(r'\b'+re.escape(old)+r'\b',lambda m:new,body)
    body=translate(body)
    # Native half normal texture is float3; Falcor uses RGBA8Snorm.
    body=re.sub(r'gKrtHalfNormal\[([^\]]+)\](?!\.)',r'gKrtHalfNormal[\1].xyz',body)
    body=re.sub(r'gKrtGeometricNormal\[([^\]]+)\](?!\.)',r'gKrtGeometricNormal[\1].xyz',body)
    pieces.append('namespace Rtr'+name+' {\nusing namespace KajiyaRTR;\nstatic const uint2 rtrPhases[4]={uint2(1,1),uint2(1,0),uint2(0,0),uint2(0,1)};\n'+body+'\n}\n')
    dim='gKrtHalfDim' if size=='half' else 'gKrtDim'
    if name=='Trace':pieces.append('[shader("raygeneration")] void kjRtrTrace(){uint2 p=DispatchRaysIndex().xy;RtrTrace::main(p);}\n')
    else:pieces.append('[shader("compute")] [numthreads(8,8,1)] void kjRtr'+name+'(uint2 p:SV_DispatchThreadID){if(!krtInside(int2(p),'+dim+'))return;Rtr'+name+'::main(p);}\n')
    for macro in sorted(set(re.findall(r'^\s*#define (\w+)',body,re.M))):pieces.append('#undef '+macro+'\n')
lut_body=strip(source('lut/brdf_fg.hlsl'));lut_body=re.sub(r'^\[\[vk::binding[^\n]*\n','',lut_body,flags=re.M)
lut_body=lut_body.replace('[numthreads(8, 8, 1)]','').replace('void main(in uint2 pix : SV_DispatchThreadID)','void main(uint2 pix)').replace('output_tex','gRtrBrdfLutOut')
pieces.append('namespace RtrLut {using namespace KajiyaRTR;\n'+lut_body+'\n}\n[shader("compute")] [numthreads(8,8,1)] void kjRtrLut(uint2 p:SV_DispatchThreadID){if(all(p<64u))RtrLut::main(p);}\n')
pieces.append((O/'rtr_stages.slang').read_text())
pieces.append('#endif\n')
(D/'KajiyaRTR.slang').write_text(header+'\n'.join(pieces))
ray=D/'RTXGIDDGI.rt.slang';s=ray.read_text()
if '#include "KajiyaRTR.slang"' not in s:ray.write_text(s+'\n#include "KajiyaRTR.slang"\n')
print('Generated native RTR kernels with Falcor adapters.')
