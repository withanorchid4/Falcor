# 独立的 DDA / HDDA 方案

四种方案是平行的追踪器，可单独运行或任选组合。它们共用GPU体素化和测试框架，各自选择存储、构建流程和着色器；选择某一方案不会自动开启其他追踪器。

| 参数名 | 方案模块 | 着色器 | 追踪所需数据 |
|---|---|---|---|
| `dda` | `traversal_schemes/dda.py` | `trace_dda.wgsl` | 原始占用网格 |
| `hdda` | `traversal_schemes/native_hdda.py` | `trace_hdda.wgsl` | 原始占用 + 二倍占用层级 |
| `hdda-packed` | `traversal_schemes/packed_hdda.py` | `trace_hdda_packed.wgsl` | 4³块掩码 + 上层位图 |
| `fast-hdda` | `traversal_schemes/fast_hdda.py` | `trace_fast_hdda.wgsl` | 4³块掩码 + 上层位图 |

`hdda`是此前参考NanoVDB思路适配的原HDDA，不是直接运行官方NanoVDB库。块打包方案参考Godot存储/缓存思路；FastHDDA参考Once Human演讲的统一步进流程。此次整理不改变WGSL步进算法。

## 运行

从仓库根目录执行：

```powershell
# 单独运行，--scheme可换成表中任意一个参数名
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --scheme fast-hdda --scene sponza --cell-size 0.2
# 四种方案同次对照
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --scheme all --scene emerald-square --cell-size 0.2
# 任选两个，并加入SDF / SDF1.2
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --scheme hdda-packed fast-hdda --with-sdf --cell-size 0.2
# 查看方案说明
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --list-schemes
# 四种体素遍历与五档固定阈值SDF步进一起测量，并运行未计时的DDA控制组
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --scheme all --with-sdf --sdf-omegas 1 1.1 1.2 1.4 1.6 --validate
```

默认只生成占用数据，不创建SDF纹理、种子缓冲或JFA流程；`--with-sdf`默认加入普通SDF与ω=1.2追踪，可用`--sdf-omegas`指定其他系数。默认1920×1080、预热20轮、测量100轮，使用随机模式顺序和GPU时间戳。性能比较优先使用同次组合运行，避免混用不同运行批次的耗时。

结果保存在 `build/traversal-benchmark/<场景>/cell-<格子大小>/<选择的方案>/`，每个方案有独立像素数组，`comparison.json`记录选中/实际计时的模式、实际构建的结构、每种方案耗时及存储需求。可用`--output`指定目录。

## 共享边界

- `gpu_generate.py`提供共同的保守体素化。DDA直接使用其占用网格，其他方案各自申请所需结构。
- `traversal_schemes/storage.py`只提供数据构建，不包含追踪器。原`hdda.py`保留为历史导入兼容层。
- 同次对照中，相同配置的块掩码/位图只构建一次，块打包HDDA与FastHDDA各自编译自己的追踪管线。单跑FastHDDA时只构建块掩码/位图。
- `--packed-full-levels`仅改变块打包HDDA的层级配置。与FastHDDA组合时，FastHDDA仍使用自己的精简层级；两种配置分别记录。
- 存储字节数是各追踪器所需数据，不可直接相加为显存峰值。

## 验证

```powershell
# 四种方案均使用相同的独立体素盒求交参考与占用构建参考
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --scheme dda
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --scheme hdda
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --scheme hdda-packed
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/validate_dda.py --scheme fast-hdda
# 实景额外控制组，控制组不计入追踪耗时
.\.venv-sdf\Scripts\python.exe scripts/sdf-benchmark/benchmark_traversal.py --scheme fast-hdda --validate
```

`--validate`显式增加一个未计时的绝对边界DDA控制组，不会增加其他层级结构。原增量DDA的少量擦边差异单独记录；其他三种方案要求匹配控制组。

原 `compare_enhanced.py --include-*` 命令及验证脚本的旧参数仍可用于复现实验；历史入口会按原规则包含其他基线。它们已复用同一套方案定义，新实验优先使用上述独立入口。
