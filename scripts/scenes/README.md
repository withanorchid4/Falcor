# Cornell 场景与灯光配置

启动入口选择 `Cornell + DDGI`，现在加载 NVIDIA RTXGI-DDGI 1.3.7 自带的 `cornell.glb`。模型来自构建时取得的 RTXGI 依赖；如果依赖目录不存在，会查找已下载的官方示例目录。原来的 `media/test_scenes/cornell_box.pyscene` 保留。

默认相机与官方相同：位置 `(0.1,1,4)`，朝向 `-Z`，垂直视场 45°。已保存的启动相机仍优先于场景默认相机。

## 调整光源

运行时打开 **Scene Settings → Lights**：

- **Sun**：`Active` 开关、`Color` 颜色、`Intensity` 强度、`Direction` 光线传播方向。
- **Ceiling Point**：`Active` 开关、`Color` 颜色、`Intensity` 强度、`World Position` 世界位置。

默认只有白色 Sun 开启，方向 `(0.6,-0.435,-0.816)`，强度 1。顶部点光源放在 `(0,1.9,0)`，默认关闭；启用后使用白色、强度 1。官方原配置的顶部点光源 power 为 0，这里用独立开关表达关闭状态，便于直接勾选开启。关闭两盏灯后，黑色天空下画面为黑色；DDGI 的历史照明需要少量帧衰减，也可点 Reset history。

运行时调整作用于当前会话。要修改下次启动的默认值，编辑同目录的 **CornellRTXGI.json**：

| 配置字段 | 含义 |
|---|---|
| `directionalLight.enabled` / `ceilingPointLight.enabled` | 是否开启 |
| `color` | 线性 RGB 颜色，三个非负数 |
| `intensity` | 非负标量，实际 RGB 强度为 color × intensity |
| `directionalLight.direction` | 方向光传播方向，非零向量，加载时归一化 |
| `ceilingPointLight.position` | 世界位置 |
| `camera` | 默认相机 |
| `ddgi` | Cornell 启动预设的探针布局、射线数及偏移 |
| `display.exposureStops` | ACES 曲线前的曝光档位，默认 +1，匹配官方 |

例如把方向光的 `enabled` 改为 `false`、点光源的改为 `true`，重启后就是顶部点光源照明。也可通过 `CORNELL_RTXGI_CONFIG` 指定另一份完整配置文件。

Cornell 的 DDGI 预设为 9×9×9、中心 `(0,1,0)`、间距 0.3。Normal/View bias 配置使用世界距离，加载时转换为现有 DDGI 界面使用的间距比例。其余场景仍使用各自原来的启动参数。

## 与官方画面的关系

几何、默认相机、方向光输入及探针网格已对齐。Falcor 仍使用自己的材质、RTXDI/NRD 和显示流程，没有复制官方示例的错误 sRGB 转换，也没有加入其 RTAO。点光源沿用 Falcor 的距离平方反比衰减；官方示例还带半径窗口和近距离钳制，相同数值不保证点光源照度完全相同。DDGI 的最小 relocation 距离和部分阈值也仍沿用当前接入实现。

自动验证脚本：`tests/ddgi/cornell_lighting.py`，检查脚本：`tests/ddgi/check_cornell_lighting.py`。覆盖方向光、点光源、全部关闭、运行时开灯并改变位置与颜色。

## 新增室内场景

启动列表已移除 GI Room，其余原有场景保留。新增三个入口：

| 启动名称 | 场景 | 原作者 | 照明 |
|---|---|---|---|
| BreakfastRoom | 早餐厅 | Wig42 | 来源天空环境贴图与方向光 |
| WhiteRoom | 白色客厅 | Jay-Artist | 来源面光源几何 |
| WoodenStaircase | 木楼梯 | Wig42 | 来源面光源几何 |

模型来自 [glTF Research Scenes](https://github.com/ErfanMo77/gltf-research-scenes/tree/575161c31352adb0032801ac8d29d8169425ff60)，
固定在 v1.3.0 对应提交，原始模型来自 [Benedikt Bitterli Rendering Resources](https://benedikt-bitterli.me/resources/)。
三个场景均采用 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) 授权；原作者授权文本、转换说明和环境图授权随资产保存在 `media/ResearchScenes/`。
下载约 103 MiB，由 `scripts/scene-assets.json` 固定文件大小和 SHA-256；大型二进制通过 GitHub LFS 内容地址下载。

在仓库根目录运行 `./Download-SceneAssets.ps1 -Scene BreakfastRoom` 可重新下载；
另两个名称为 `WhiteRoom` 和 `WoodenStaircase`。加 `-VerifyOnly` 仅检查完整性。
下载资产不进入 Git，启动入口直接选择对应名称即可。

使用来源相机与 core glTF 材质近似，通过 extended 元数据恢复自发光强度、玻璃透射率和 IOR，
并补入 core 版本省略的方向光和环境贴图。没有完整移植来源渲染器的材质模型，
例如 clearcoat 与光谱材质仍采用 core 版本的近似。不同 FG/PT 共享同一份 Falcor 场景输入。
默认未做 Lambert 材质替换；如用于漫反射算法的定量比较，需要另行统一材质和实验配置。

Falcor 的 Assimp 导入器不读取嵌入式纹理；场景入口首次加载时会将纹理解包，
在 `build/scene-import/` 生成外部纹理版 glTF 缓存，保留下载的原始文件。

2026-12-11 验证：三个场景分别在 Lumen Screen Probe Gather 和 Kajiya RTDGI 下
以 320×180 渲染 32 帧，6 组图像均为有效数值且包含非零间接光；36 张外部纹理解码通过。
全部下载文件的 SHA-256 校验通过。记录在 `build/research-scenes-20261211-checked.json`。
这是加载与出图检查，本轮没有计算 PT 参考或比较算法质量、性能。
