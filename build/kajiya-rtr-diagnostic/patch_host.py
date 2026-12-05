from pathlib import Path
O=Path(__file__).resolve().parent;R=Path(r'C:/workspace/1116GitFalcor/Falcor');P=R/'Source/RenderPasses/RTXGIDDGI'
# A diagnostic-only class member requires every local CPU translation unit to
# include the same private header and be rebuilt. Keep the formal tree untouched.
(O/'source').mkdir(exist_ok=True)
for path in [*P.glob('*.cpp'), *P.glob('*.h')]:
    target=O/'source'/path.name
    if not target.exists():
        target.write_bytes(path.read_bytes())
header=O/'source/RTXGIDDGI.h'
h=header.read_text()
if 'std::shared_ptr<void> mDiagnosticRTRState;' not in h:
    h='#include <memory>\n'+h
    tail=h.rfind('};')
    assert tail >= 0
    h=h[:tail]+'    // Owned exclusively by this isolated diagnostic pass instance.\n    std::shared_ptr<void> mDiagnosticRTRState;\n'+h[tail:]
    header.write_text(h)
s=(P/'RTXGIDDGI.cpp').read_text()
s=s.replace('#include <cmath>','#include <cmath>\n#include <cstdlib>')
needle='if (name.rfind("kjRtdgi", 0) == 0 && name != "kjRtdgiValidate" && name != "kjRtdgiCandidate")'
assert needle in s
s=s.replace(needle,'if ((name.rfind("kjRtdgi", 0) == 0 && name != "kjRtdgiValidate" && name != "kjRtdgiCandidate") || (name.rfind("kjRtr", 0) == 0 && name != "kjRtrTrace" && name != "kjRtrValidate" && name != "kjRtrSpecularLighting"))')
# Keep existing diffuse-gather contract; RTR is an independent downstream branch.
s=s.replace('void RTXGIDDGI::renderUI(Gui::Widgets& widgets)\n{','''void RTXGIDDGI::renderUI(Gui::Widgets& widgets)
{
    widgets.text("DIAGNOSTIC: native Kajiya RTR reflection pipeline");
    const char* rtrFlag=std::getenv("FALCOR_KAJIYA_RTR");
    bool rtrEnabled=rtrFlag && std::string(rtrFlag)=="1";
    if(widgets.checkbox("Kajiya RTR reflections (diagnostic)",rtrEnabled)) {
        _putenv_s("FALCOR_KAJIYA_RTR",rtrEnabled?"1":"0");
        mKajiyaRTDGI.reset=true;
    }
''')
s=s.replace('stats["kajiyaRTDGI"] = mOptions.kajiyaRTDGI;','''stats["kajiyaRTDGI"] = mOptions.kajiyaRTDGI;
    const char* rtrFlag=std::getenv("FALCOR_KAJIYA_RTR");
    stats["kajiyaRTRDiagnostic"] = true;
    stats["kajiyaRTRActive"] = rtrFlag && std::string(rtrFlag)=="1" && mOptions.kajiya && mOptions.worldCache && mOptions.kajiyaRTDGI && mOptions.enableGI;
    const char* reuseFlag=std::getenv("FALCOR_KAJIYA_RTR_REUSE_DIFFUSE");
    stats["kajiyaRTRReuseDiffuse"] = !reuseFlag || std::string(reuseFlag)!="0";''')
(O/'source/RTXGIDDGI.cpp').write_text(s)
k=(P/'KajiyaRTDGI.cpp').read_text().replace('#include "RTXGIDDGI.h"','#include "RTXGIDDGI.h"\n#include <memory>\n#include <cstdlib>\n#include <fstream>')
needle='    k.previousViewProj = mpScene->getCamera()->getViewProjMatrix();\n    k.previousView = mpScene->getCamera()->getViewMatrix();\n    k.ping ^= 1u;'
assert needle in k
k=k.replace(needle,(O/'rtr_host.inc').read_text()+'\n'+needle)
(O/'source/KajiyaRTDGI.cpp').write_text(k)
print('Patched isolated host copies; all pass CPU translation units must use the private diagnostic header.')
