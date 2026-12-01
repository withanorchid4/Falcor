"""Create diagnostic AMD header copy. SDK source is read only; retain its license."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
SDK=ROOT/'build/amd-native/FidelityFX-SDK/sdk/include/FidelityFX/gpu'
SRC=ROOT/'Source/RenderPasses/RayTraversalExperiment'
s=(SDK/'brixelizer/ffx_brixelizer_trace_ops.h').read_text()
# Only include resolution changes for A; all official traversal text is retained.
for inc in ('../ffx_core.h','ffx_brixelizer_host_gpu_shared.h','ffx_brixelizer_brick_common.h'):
    target=(SDK/'brixelizer'/inc).resolve().as_posix()
    s=s.replace('#include "'+inc+'"','#include "'+target+'"')
pos=s.index('/// A structure encapsulating the parameters')
s=s[:pos]+'''// Diagnostic-only wrappers. Runtime-zero offset prevents common-subexpression elimination.
#if ABLATION_VARIANT == 3
bool AblationIntersect(float3 o,float3 r,float3 lo,float3 hi,out float a,out float b)
{
    bool h1=FfxBrixelizerIntersectAABB(o,r,lo+gDuplicateOffset.xxx,hi+gDuplicateOffset.xxx,a,b);
    gDuplicateWitness ^= asuint(a) ^ asuint(b) ^ uint(h1);
    return h1;
}
// Calls below leave the original intersection expression untouched.
#endif
''' +s[pos:]
needle='                                    FfxFloat32x3 uvw          ='
i=s.index(needle)
s=s[:i]+'''#if ABLATION_VARIANT == 1
                                    if (gOracleHit && cascade_id == gOracleCascade && brick_id == gOracleBrick) {
                                        hit.t=gOracleT; hit.brick_id=brick_id; hit.uvwc=0;
                                        gTerminalCascade=cascade_id;
                                        return true;
                                    }
#else
'''+s[i:]
needle='                                            hit.brick_id = brick_id;'
s=s.replace(needle,'''#if ABLATION_RECORD
                                            gTerminalCascade=cascade_id;
#endif
'''+needle)
needle='                                        dist = FfxBrixelizerSampleBrixelDistance(uvw_min, uvw_max, uvw) - FFX_BRIXELIZER_TRAVERSAL_EPS;'
s=s.replace(needle,needle+'''
#if ABLATION_VARIANT == 2
                                        float duplicate=FfxBrixelizerSampleBrixelDistance(uvw_min,uvw_max,uvw+gDuplicateOffset.xxx)-FFX_BRIXELIZER_TRAVERSAL_EPS;
                                        dist=min(dist,duplicate);
#endif''')
needle='''                                    }
                                }
                            }
                            ray_t = voxel_hit_max;'''
assert needle in s
s=s.replace(needle,'''                                    }
#endif
                                }
                            }
                            ray_t = voxel_hit_max;''',1)
# D duplicates after each original intersection has produced its values, without
# routing the original values through a wrapper (that changes FMA contraction).
for anchor,args in (
    ('            FfxFloat32 stamp_size =', 'ray_origin, ray_idirection, cascade_aabb_min, cascade_aabb_max'),
    ('                FfxFloat32 stamp_aabb_hit_max;', 'ray_origin, ray_idirection, stamp_aabb_min, stamp_aabb_max'),
    ('#if ABLATION_VARIANT == 1', 'ray_cursor, ray_idirection, brick_aabb_min, brick_aabb_max'),
    ('        ray_t = max(orig_ray_t, cascade_hit_max - CINFO.voxel_size);', 'ray_origin, ray_idirection, CINFO.grid_min, CINFO.grid_max')):
    assert anchor in s
    s=s.replace(anchor,'#if ABLATION_VARIANT == 3\n        { float da,db; AblationIntersect('+args+',da,db); }\n#endif\n'+anchor,1)
# Independent workload diagnostics: preserve original arithmetic and predicates.
def insert(anchor, text):
    global s
    assert s.count(anchor)==1, (anchor,s.count(anchor))
    s=s.replace(anchor,text+anchor)
insert('        FfxBrixelizerCascadeInfo CINFO =', '        WC(0);\n')
insert('        if (FfxBrixelizerIntersectAABB(ray_origin, ray_idirection, cascade_aabb_min', '        WC(4);\n')
insert('                hit.iter_count++;\n                local_iter_cnt++;', '                if(level==0) { WC(1); } else { WC(2); }\n')
# Actual stamp AABB tests exclude the original short-circuited empty-x predicate.
insert('                if (ffxAsUInt32(stamp_aabb_min.x)', '                if(ffxAsUInt32(stamp_aabb_min.x)!=ffxAsUInt32(stamp_aabb_max.x)) { WC(5); }\n')
insert('                            hit.iter_count++;\n                            local_iter_cnt++;', '                            WC(3);\n')
# Slot10 is reserved in this capture schema; uninitialized transitions are
# exactly slot13-slot11 (both break to the single cascade-transition block).
insert('                            if (FfxBrixelizerIsValidID(brick_id))', '                            if(brick_id==FFX_BRIXELIZER_UNINITIALIZED_ID) { WC(10); }\n')
insert('                                FfxFloat32x3 voxel_min', '                                WC(7);\n')
insert('                                if (FfxBrixelizerIntersectAABB(ray_cursor', '                                WC(6);\n')
insert('                                    FfxFloat32x3 uvw          =', '                                    WC(8);\n')
insert('                                        dist = FfxBrixelizerSampleBrixelDistance', '                                        WC(9);\n')
insert('                                        uvw += ray_direction * dist;', '                                        if(i==7) { WC(12); }\n')
# Exhaustion is a cascade transition, not automatically a final miss.
s=s.replace('if (local_iter_cnt > ITER_LIMIT)\n                    break;', 'if (local_iter_cnt > ITER_LIMIT) { WC(11); break; }')
s=s.replace('if (local_iter_cnt > ITER_LIMIT)\n                                break;', 'if (local_iter_cnt > ITER_LIMIT) { WC(11); break; }')
insert('            ray_t = max(orig_ray_t, ray_t - CINFO.voxel_size);', '            WC(13);\n')
insert('        FfxBrixelizerIntersectAABB(ray_origin, ray_idirection, CINFO.grid_min', '        WC(14);\n')
(SRC/'NativeBrixelizerDiagnosticTrace.h').write_text(s)
