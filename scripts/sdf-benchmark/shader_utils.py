"""Shader specialization shared by independent traversal and SDF experiments."""

def specialize_shader(shader,constants):
    if 'CAMERA_POSITION' in constants:
        shader=shader.replace('vec3<f32>(-9.0,1.6,0.0)','vec3<f32>($CAMERA_POSITION)')
        shader=shader.replace('vec3<f32>(17.0,0.9,0.0)','vec3<f32>($CAMERA_FORWARD)')
        shader=shader.replace('vec3<f32>(0,1,0)','vec3<f32>($CAMERA_UP)')
        shader=shader.replace('(12.0/18.0)','$TAN_HALF_FOV')
    for key,value in {'ABSOLUTE_TIMES':'false',**constants}.items():
        shader=shader.replace('$'+key,str(value))
    return shader
