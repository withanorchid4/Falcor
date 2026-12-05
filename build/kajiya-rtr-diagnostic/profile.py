from falcor import *
from pathlib import Path
import runpy,json,time,traceback
R=Path(r'C:/workspace/1116GitFalcor/Falcor');O=R/'build/kajiya-rtr-diagnostic'
try:
    factory=runpy.run_path(str(R/'scripts/KajiyaRTDGI.py'))['render_graph_KajiyaRTDGI']
    g=factory(backend='kajiya',pass_name='WorldCache');g.getPass('WorldCache').set_properties({'kajiyaLinearSH':False})
    m.addGraph(g);m.setActiveGraph(g);m.resizeFrameBuffer(1280,720);m.loadScene(str(R/'scripts/scenes/Sponza.pyscene'));m.clock.pause();m.scene.animated=False
    for light in m.scene.lights:
        light.active=light.name=='Atrium Sun'
        if light.name=='Atrium Sun':light.intensity=float3(50.)
    for _ in range(256):renderFrame()
    m.profiler.start_capture(96)
    for _ in range(96):renderFrame()
    capture=m.profiler.end_capture()
    (O/'profile-final.json').write_text(json.dumps(capture,indent=2))
    print('RTR_PROFILE_CAPTURED',flush=True)
except BaseException:
    (O/'profile-failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
