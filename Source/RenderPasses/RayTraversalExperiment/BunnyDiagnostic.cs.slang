// Explicit four-pixel offline capture. Does not alter the production marcher.
import Scene.Camera.Camera;
import Scene.Camera.CameraData;
cbuffer CameraCB { CameraData gCameraData; };
cbuffer DiagnosticCB { float3 gLo; float gCell; uint2 gFrameDim; uint3 gDims; };
Texture3D<float> sdfField;
Texture3D<float> bdfField;
SamplerState diagnosticSampler;
Texture2D<float4> originalResult;
RWStructuredBuffer<float4> capture;
// 4 rays x 128 float4. Header 0..7, then 7 probes x 16 records.
[numthreads(4,1,1)]
void main(uint3 tid:SV_DispatchThreadID)
{
    uint i=tid.x;if(i>=4)return;
    const uint2 pixels[4]={uint2(748,333),uint2(988,465),uint2(898,834),uint2(1009,381)};
    const float gpuT[4]={8.579436302185059,7.805471897125244,7.446590900421143,8.866600036621094};
    const float cpuS[4]={8.579533176447079,7.805319746500167,7.445889773738793,8.161265384408955};
    const float cpuB[4]={8.579511988520807,7.80544112872672,7.446023611888337,8.181065814787166};
    Camera camera;camera.data=gCameraData;Ray ray=camera.computeRayPinhole(pixels[i],gFrameDim,false);
    uint base=i*128;
    for(uint clear=0;clear<128;clear++)capture[base+clear]=float4(0);
    capture[base]=float4(ray.origin,0);capture[base+1]=float4(ray.dir,0);
    capture[base+2]=float4(gCameraData.cameraU,0);capture[base+3]=float4(gCameraData.cameraV,0);capture[base+4]=float4(gCameraData.cameraW,0);
    capture[base+5]=float4(gLo,gCell);capture[base+6]=float4(float3(gDims),0);capture[base+7]=originalResult[pixels[i]];
    float high=1e30;float3 upper=gLo+(float3(gDims)-1)*gCell;
    for(uint k=0;k<3;k++)if(abs(ray.dir[k])>=1e-30)high=min(high,max((gLo[k]-ray.origin[k])/ray.dir[k],(upper[k]-ray.origin[k])/ray.dir[k]));
    float probes[7]={gpuT[i],cpuS[i],cpuB[i],8.554076194763184,8.866096496582031,high,high-gCell*1e-6};
    for(uint j=0;j<7;j++){
        float t=probes[j];float3 p=ray.origin+ray.dir*t;float3 q=(p-gLo)/gCell;float3 uv=(q+.5)/float3(gDims);
        float s=sdfField.SampleLevel(diagnosticSampler,uv,0),b=bdfField.SampleLevel(diagnosticSampler,uv,0);
        int3 c=clamp(int3(floor(q)),int3(0),int3(gDims)-2);uint offset=base+8+j*16;
        capture[offset]=float4(t,s,b,high);capture[offset+1]=float4(p,0);capture[offset+2]=float4(q,0);capture[offset+3]=float4(q-float3(c),0);
        for(uint z=0;z<2;z++)for(uint y=0;y<2;y++)for(uint x=0;x<2;x++){
            uint corner=x+2*y+4*z;int3 at=c+int3(x,y,z);
            capture[offset+4+corner]=float4(sdfField.Load(int4(at,0)),bdfField.Load(int4(at,0)),float(corner),0);
        }
        capture[offset+12]=float4(float3(c),0);capture[offset+13]=float4(uv,0);
        capture[offset+14]=float4(t+s,t+b,high-gCell*1e-6,float(j));capture[offset+15]=float4(0);
    }
}
