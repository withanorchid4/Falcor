"""Interactive native-style Kajiya RTR in an isolated Falcor runtime."""
from falcor import *
from pathlib import Path
import runpy,os
os.environ.setdefault('FALCOR_KAJIYA_RTR_REUSE_DIFFUSE','0')
R=Path(r'C:/workspace/1116GitFalcor/Falcor')
factory=runpy.run_path(str(R/'scripts/KajiyaRTDGI.py'))['render_graph_KajiyaRTDGI']
g=factory(backend='kajiya',pass_name='WorldCache');g.name='KajiyaRTR_Diagnostic'
g.getPass('WorldCache').set_properties({'kajiyaLinearSH':False})
g.unmarkOutput('WorldCache.color')
g.addPass(createPass('ToneMapper',{'autoExposure':False}),'Display');g.addEdge('WorldCache.color','Display.src');g.markOutput('Display.dst')
g.addPass(createPass('ToneMapper',{'autoExposure':False}),'ReflectionDisplay');g.addEdge('WorldCache.gatherSpecular','ReflectionDisplay.src');g.markOutput('ReflectionDisplay.dst')
g.markOutput('WorldCache.gatherSpecular');g.markOutput('WorldCache.color')
m.addGraph(g);m.setActiveGraph(g);m.resizeFrameBuffer(1280,720)
m.loadScene(str(R/'scripts/scenes/Sponza.pyscene'));m.scene.animated=False
for light in m.scene.lights:
    light.active=light.name=='Atrium Sun'
    if light.name=='Atrium Sun':light.intensity=float3(50.)
print('ISOLATED FALCOR DIAGNOSTIC: Kajiya cache + RTDGI + native-style RTR; original Sponza PBR materials; Sun=50, point off.')
