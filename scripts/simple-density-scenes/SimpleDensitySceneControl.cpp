// Standalone experiment UI: scene reload, never visibility-only density changes.
#include "Falcor.h"
#include "RenderGraph/RenderPass.h"
#include "Utils/Scripting/Scripting.h"
using namespace Falcor;
class SimpleDensitySceneControl : public RenderPass
{
public:
    FALCOR_PLUGIN_CLASS(SimpleDensitySceneControl, "SimpleDensitySceneControl", "Synthetic open-scene density; explicit real Scene rebuild.");
    static ref<SimpleDensitySceneControl> create(ref<Device> d, const Properties& p) { return make_ref<SimpleDensitySceneControl>(d,p); }
    SimpleDensitySceneControl(ref<Device> d,const Properties& p):RenderPass(d) {
        for(const auto&[k,v]:p){ if(k=="count")count=v; else if(k=="square")square=v; else if(k=="motion")motion=v; }
    }
    Properties getProperties()const override{Properties p;p["count"]=count;p["square"]=square;p["motion"]=motion;return p;}
    RenderPassReflection reflect(const CompileData&)override{
        RenderPassReflection r;r.addInput("src","Preview");r.addOutput("dst","Preview and live scene controls").format(ResourceFormat::RGBA8Unorm).bindFlags(ResourceBindFlags::UnorderedAccess | ResourceBindFlags::RenderTarget | ResourceBindFlags::ShaderResource);return r;
    }
    void setScene(RenderContext*,const ref<Scene>& s)override{scene=s;composite=nullptr;}
    void execute(RenderContext*c,const RenderData&r)override{
        if(!scene){c->blit(r.getTexture("src")->getSRV(),r.getTexture("dst")->getRTV());return;}
        if(!composite){
            const char* root=std::getenv("SIMPLE_DENSITY_REPO");FALCOR_CHECK(root,"Missing SIMPLE_DENSITY_REPO");
            ProgramDesc desc;desc.addShaderModules(scene->getShaderModules());
            desc.addShaderLibrary((std::filesystem::path(root)/"scripts/simple-density-scenes/PreviewComposite.cs.slang").string()).csEntry("main");
            desc.addTypeConformances(scene->getTypeConformances());composite=ComputePass::create(mpDevice,desc,scene->getSceneDefines());
        }
        auto v=composite->getRootVar();scene->bindShaderDataForRaytracing(c,v["gScene"]);
        auto dst=r.getTexture("dst");v["gSource"]=r.getTexture("src");v["gOutput"]=dst;v["CB"]["gDim"]=uint2(dst->getWidth(),dst->getHeight());
        composite->execute(c,uint3(dst->getWidth(),dst->getHeight(),1));
    }
    void renderUI(Gui::Widgets&w)override{
        w.text("SYNTHETIC / no floor, walls or source-scene mesh");
        w.checkbox("Square scale (else Sponza scale)",square);
        w.var("Object count (pending)",count,1u,1024u);
        if(w.button("Low 64"))count=64;if(w.button("Medium 256"))count=256;if(w.button("High 1024"))count=1024;
        w.checkbox("Periodic translation on rebuilt scene",motion);
        w.text("Triangles: "+std::to_string(count*12)+" / global field limit 20000");
        w.text("Only Rebuild applies changes: replaces real Scene and HWRT AS.");
        w.text("Distance fields must be rebuilt; no dynamic BDF support claimed.");
        w.text("Reference domain is metadata; actual scene AABB varies with count.");
        if(w.button("Rebuild real Scene (apply pending settings)")){
            Scripting::runScript("simple_density_rebuild("+std::string(square?"'square'":"'sponza'")+","+std::to_string(count)+","+(motion?"True":"False")+")");
        }
        if(w.button("Pause motion"))Scripting::runScript("t.pause()");
        if(w.button("Play motion"))Scripting::runScript("t.play()");
        if(w.button("Reset deterministic time 0"))Scripting::runScript("t.time=0; t.pause()");
        w.text("Motion defaults paused; identical geometry at identical time.");
    }
private:ref<Scene>scene;ref<ComputePass>composite;uint32_t count=256;bool square=false,motion=false;
};
extern "C" FALCOR_API_EXPORT void registerPlugin(PluginRegistry&r){r.registerClass<RenderPass,SimpleDensitySceneControl>();}
