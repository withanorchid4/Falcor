# Final Gather 命中照明来源独立设置

默认改为 `gatherLightingMode='CommonCache'`。Final Gather 算法的选择不再隐式决定
是否能读取命中点的缓存间接光；Lumen 不再强制固定深度。

| 界面 Hit lighting | 属性 | 命中点行为 |
|---|---|---|
| Shared cache lighting | `CommonCache` | Traditional、Lumen、RTDGI 使用相同的缓存消费入口；RTDGI 不额外叠加屏幕 GI 反馈。 |
| Fixed-depth direct lighting | `FixedDepth` | 仅 B 点自发光和直接光；跳过外部缓存 prepare/update/query。 |
| Kajiya original screen feedback | `KajiyaNative` | 仅 RTDGI；保留原来的有效屏幕 GI 反馈，以及缓存 fallback。 |

`scripts/LumenScreenProbeGather.py` 默认使用 CommonCache，可用
`render_graph_LumenScreenProbeGather(..., lighting_mode='FixedDepth')` 创建原消融图。
AO 两个独立开关和默认值不变；Lumen 历史默认仍为 32。

## 实现

CommonCache 下，Lumen 和 RTDGI 调用 `commonGatherHitRadiance()`，再进入
Traditional 的 `finalGatherHitRadiance()`。保留既有后端的表示与单位：WC/SHaRC
完整 outgoing payload 不重复乘 albedo，Kajiya/DDGI 的间接项按原单位合成。
CommonCache 强制共同消费契约；命中点材质、法线策略与 Traditional 一致。
RTDGI 原有 guide-normal DDGI 查询、强制双面及屏幕反馈分支留在 KajiyaNative。

缓存更新、绑定和查询只在 FixedDepth 停用。两成熟算法的共同主表面着色与直接光
时间滤波使用独立 `FG_SHARED_PRIMARY`，不会因为恢复缓存而丢掉直接高光。
`FG_FIXED_DEPTH` 仅决定缓存隔离和 B 点固定深度行为。

照明模式切换重建相关程序、使 GI 和直接光历史失效；退出 FixedDepth 后重新初始化
所选缓存。从 Native 切到非 RTDGI 算法自动回到 CommonCache。Traditional 在
FixedDepth 下关闭 Final Gather 复选框时，固定深度设置变为休眠，缓存会重新初始化；
不能继续沿用没有分配 DDGI 资源的状态。

此设置连接的是 Falcor 现有后端，不是宣称完整移植了 UE Surface Cache、所有材质
排列或多次反射管线。共享照明入口也不保证各采样/复用/重建算法输出一致。

## 兼容性

- 旧 `comparisonLighting=True` 映射 FixedDepth。
- 单独设置旧 False：RTDGI 映射 KajiyaNative，其他算法映射 CommonCache。
- 显式新 `gatherLightingMode` 优先于旧别名，get/set properties 往返不会把 CommonCache
  的旧 False 别名误解释为 Native。
- `KajiyaNative` 显式用于其他算法会报错；未知模式会报错且不更改当前设置。
- 旧固定深度验证和成本脚本已显式选择 FixedDepth，避免默认值变化污染历史实验配置。

## 验证

- Release 插件编译成功，36 项既有 CPU 合同检查通过。
- `build/fg-lighting-ddgi-02/checked.json`：13 组运行时抓帧，覆盖 Common/Fixed/Native、
  原属性别名、序列化、Traditional、resize、GI off/on。DDGI 更新计数 Common 为 33，
  切到 Fixed 保持 33，切回缓存后重新初始化并从 1 开始。
- `build/fg-lighting-caches-01/checked.json`：WorldCache、SHaRC、Kajiya Cache 各 13 组，
  共 39 组同类回归通过。输出有限，成熟算法正确旁路外部 Accumulate；固定深度的
  active cache 为 0，缓存模式有活动资源。DDGI 字节数不在 CacheResourceAccounting
  范围内，使用探针分配和更新计数验证，不能把其 totalBytes=0 误判为未启用。
- 主目录 `build/fg-lighting-edge-01/checked.json`：6 个边界阶段，验证 Traditional
  FixedDepth ↔ probe-only 的资源恢复、非法模式、Native 序列化及 Native→Lumen。
- Sponza 主目录完整图像检查与 Native 检查，分别在
  `build/fg-lighting-brightness-01/checked.json`、`build/fg-lighting-native-01/checked.json`。
  各 case 预热 256 帧后取 32 帧；DDGI 后端、两边 AO 均关闭、同视角，Traditional 全分辨率漫反射。

| Sponza 配置 | 平均间接光亮度 |
|---|---:|
| Traditional，CommonCache | .02595450 |
| Lumen，CommonCache | .02554207 |
| Lumen，FixedDepth | .01883034 |
| RTDGI，CommonCache | .01681215 |
| RTDGI，FixedDepth | .01316386 |
| RTDGI，KajiyaNative | .01616109 |

Lumen 与 Traditional 的间接光均值差由旧固定深度的约 27.5% 缩到约 1.6%，
直接光均值仍一致。RTDGI 缓存入口也已启用，但本视角输出仍比 Traditional 低约 35%；
这一残余差异尚未归因，本轮没有改动其采样、reservoir、复用和滤波，也没有做亮度补偿。
测试没有 PT 参考，不据这些亮度判断谁更准确；没有重做性能比较。旧的 cache-free
性能数字仅对应 FixedDepth，CommonCache 的成本还包含后端维护与查询。

本轮合计 244 组完整抓帧，另有 6 个主目录边界阶段；PT 计算预算消耗为 0。
