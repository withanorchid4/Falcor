# Simple-density ray2075 固定数据集 v1

这是对已有交互运行的实际世界空间几何和实际射线数组的实体复制，不是重新生成的数据。选择仓库已有 `data/` 父目录，避免混入 `media/` 场景资产；本目录不依赖 `build/` 临时目录继续存在。未修改原文件，未运行 GPU，未改可视化或关闭窗口，未执行 git add/commit。

## 来源和格式

来源运行：`build/simple-density-step-viewer-1203/runs/interactive-8i1gsfsx/`。
来源诊断：`build/simple-density-step-viewer-1203/diagnosis-ray2075-step21/`。

- `config.json`：原配置逐字节副本，`scale=sponza, count=256, motion=false`。这是默认 sponza256 synthetic box 场景，不是 Sponza 原始模型。
- `world-triangles-f32x4.bin`：3072 三角（256 box），147456 字节；小端 float32，每三角三个 float4 顶点，共48字节；保留全部 w 字节。
- `rays-f32.bin`：4096 条射线，131072 字节；小端 float32，每射线两个 float4，即 `(origin.xyz,tmin)` 和 `(direction.xyz,tmax)`；原方向字节未归一化或改写。
- `audit.json`：此前默认配置审计、初始相机、bounds、源文件/runtime 指纹，及射线重建无逐位不一致记录。
- `result-annotated.json`：此前 ray ID 2075、step index 21（均零基）的 SDF/BDF 两条完整固定轨迹，含位置、t、signed 距离与 nearest/contact 三角、点、法线、box 信息。
- `capture-replay-validation.json`：此前 CPU 回放全部 sample 值一致记录。本次只复制，不重新执行该实验。
- `metadata.json`：源文件路径、大小、SHA-256、当前生成源码哈希及冻结范围。audit 中的旧源码哈希与冻结时当前源码哈希分别保留，勿混为同一版本证明。

几何生成 seed 为 `12032026`（`scripts/scenes/simple_density_scene.py` 的 SEED）；射线为初始相机确定性 64×64 网格，不是随机射线。本次未重新生成几何或射线。

## 先前诊断固定状态

初始相机 eye = `(20.947969436645508, 18.281320571899414, 22.57280731201172)`，target = `(-0.48415136337280273, 5.211963176727295, -0.3095245361328125)`。

两种轨迹的第21步不是同一空间采样点：

| 轨迹 | t | 位置 | SDF 半径 | BDF 半径 |
| --- | --- | --- | --- | --- |
| SDF | 11.927649568766356 | (-5.648990631103516, 4.293137073516846, 2.823634147644043) | 0.08382129669189453 | 0.08443250507116318 |
| BDF | 18.763688810169697 | (-10.70515251159668, 1.633941650390625, -0.9307425022125244) | 0.8424005508422852 | 0.9789593815803528 |

SDF 轨迹该步 nearest SDF/BDF 三角分别884/883，box73；BDF 轨迹该步分别1791/1797，box149。精确 contact 点、法线、qualificationDot 及完整轨迹以 `result-annotated.json` 为准。它们是既有固定诊断状态，不代表用户当前实时 UI 状态。

**未读取或保存用户当前实时 camera 位置与 checkbox 状态。不得把初始相机或固定诊断快照称为当前 UI 快照。** 本目录保存了数据输入与既有诊断，不包含可独立启动的 viewer/runtime，也不承诺未来不同程序版本下重算轨迹逐位一致。

## 字节完整性

复制后直接比较六个来源文件的全部字节，全部一致；两份数组同时核对了此前 audit SHA-256 和记录数量。

- geometry SHA-256：`b4fdaa6daa56a6081b70199580d9d19d693ff4f4e541019bdb7cf0e179f372d0`
- rays SHA-256：`f375725978562706ed13c7dd8ba8cb0905a43781aba59cddef95ca99deb565ea`
- config SHA-256：`622fd9902740c75eafc96ebb10ec1b69be554d34594531aec139e00707fc63ec`

其余复制文件大小和 SHA-256 见 `metadata.json`。没有覆写已有冻结目录；创建前已确认该 v1 目标不存在。此冻结未暂存或提交 Git，需另行明确版本控制保存，不能把未提交工作树称为已入库。
