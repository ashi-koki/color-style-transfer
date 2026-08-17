# color-style-transfer

**颜色风格提取与复用 · Extract a color style (palette + tone curves) from one image and apply it to any image.**

> 一个简单好用的迷你工具：从一张“参考图”里提取它的色彩搭配（主色板）和颜色曲线（色调响应），然后把这套风格套用到任意图片上——相当于一个可复用的自定义滤镜 / 色彩风格 / 调色预设。
>
> A tiny, easy-to-use tool that extracts the **color palette** and **tone curves** from a reference image, then applies that style to any other image — a reusable custom filter / color grade / LUT-like preset.

**适用场景 / Use cases:** 自定义滤镜 · 色彩提取 · 风格提取 · 风格复用 · 调色 · 统一组图色调 — custom filter, color extraction, style extraction, style reuse, color grading, batch look-matching.

---

## 它能做什么 / What it does

- 从参考图提取 **主色板（palette）**：用 K-Means 聚类得到占比最高的若干颜色。
- 从参考图提取 **颜色曲线（tone curves）**：逐通道（R/G/B）的逆累积分布，共 3×256 级查找表（另含 1 条亮度 L 曲线），精确记录它的明暗与色彩平衡。
- 把以上两者打包成一个 **style.json 画像**，之后可反复套用到任意图片。
- 提供三种套用方式（见下方「方法说明」）：`lab`（默认，平滑无噪点）、`curves`（最忠实但边缘可能出色斑）、`stats`（最柔和）。
- 可选参数 `--harmonize 0~100`（百分比）：把颜色向主色板中最接近的颜色「拉近」，用于降低大色块之间的生硬反差。

**原理一句话 / One-line principle:** 把目标图的亮度与色彩分布「对齐」到参考图——不是神经网络风格迁移，而是经典、可解释、零额外依赖的直方图/曲线匹配。

---

## 方法说明 / Methods & parameters

| 方法 `--method` | 原理 | 特点 |
|---|---|---|
| `lab`（默认） | Lab 空间：亮度 L 直方图匹配 + 色度 a/b 均值/方差迁移 | 平滑、无边缘色斑，推荐 |
| `curves` | 逐通道 R/G/B 直方图匹配（3 条独立颜色曲线） | 最忠实复刻每条通道，但高反差边缘可能产生彩色斑点 |
| `stats` | 纯 Reinhard：Lab 的 L/a/b 均值/方差整体迁移 | 最柔和，但色调走向略保守 |

**`--harmonize`（0~100，百分比，默认 0 = 关闭）**：套用风格后，把每个颜色向其**主色板里最接近的颜色**逐渐拉近（并做了边缘保持的平滑，避免生硬地强制换色），用于降低大色块之间的生硬反差。值越大趋近越强；一般 30~60% 观感较自然。

> 为什么 `curves` 会有斑点：R/G/B 三个通道用三条不同的单调曲线**各自独立**拉伸，边缘抗锯齿造成的细微通道差异会被放大成肉眼可见的彩色斑点；`lab` 只对亮度做直方图匹配、色度整体迁移，因此不会有这个问题。

---

## 重要限制（请先读）/ Limitations

这是一个**迷你工具**，请先了解它的边界，避免期待落空：

- ✅ **擅长**：统一色调/色温、模拟某套配色、给一组图做一致调色、给平淡图片叠加某种色彩氛围（例如本例的“青色主调”）。
- ⚠️ **只迁移「颜色」和「明暗分布」**，不迁移纹理、笔触、构图、形状或内容——它不会把一张照片变成插画，也不会“学会”某个画师的画风。
- ⚠️ **全局统计**：风格按整张图统计，不做局部/语义分割；如果参考图与目标图的内容结构差异很大（如人像 vs 风景），效果可能不完全自然。
- ⚠️ **单参考图**：一次提取只基于一张图；多张参考可分别提取后按需切换。

> 一句话总结：**“套用配色与色调”没问题，“克隆画风/内容”请找神经网络方案。**

---

## 环境要求 / Requirements

- Python 3.8+
- [Pillow](https://pypi.org/project/Pillow/) 和 [numpy](https://pypi.org/project/numpy/)
- `report.py`（可选，仅生成可视化报告）额外需要 [matplotlib](https://pypi.org/project/matplotlib/)

```bash
pip install pillow numpy          # 必需
pip install matplotlib            # 可选（只想用 report.py 时）
```

---

## 用法 / Usage

### 命令行 / CLI

```bash
# ① 从参考图提取风格画像
python color_style.py extract example/source.jpg -o example/style.json

# ② 把风格套到另一张图（默认 lab：平滑、无边缘色斑）
python color_style.py apply example/test.jpg example/style.json -o out.jpg

# ③ 一步到位：提取 + 套用
python color_style.py transfer example/source.jpg example/test.jpg -o out.jpg

# ④ 只想看主色板
python color_style.py palette example/source.jpg --colors 6

# 可选参数
#   --method lab|curves|stats  套用方式（默认 lab）
#   --strength 0.0~1.0         强度（1.0 = 完全套用；越小越接近原图）
#   --harmonize 0~100          颜色向主色板趋近的程度（百分比；0 = 关闭）
#   --colors N                 主色板颜色数量（默认 6）
```

### 作为库 / As a library

```python
import color_style as cs

profile = cs.extract_profile("example/source.jpg", k=6)   # 提取风格
cs.apply_profile("example/test.jpg", profile, "out.jpg")  # 套用风格（默认 method="lab"）
# 更柔和：
cs.apply_profile("example/test.jpg", profile, "out.jpg", method="stats", strength=0.8)
# 降低大色块反差（harmonize 0~1）：
cs.apply_profile("example/test.jpg", profile, "out.jpg", method="lab", harmonize=0.5)
```

---

## 分步示例 / Step-by-step example

本仓库 `example/` 下带了一个完整案例。

### Step 1 — 选一张参考图（source）

用这张青色主调（teal/cyan）的图作为风格来源：

<p align="center"><img src="example/source.jpg" alt="source" width="420"></p>

### Step 2 — 提取风格

```bash
python color_style.py extract example/source.jpg -o example/style.json
```

输出主色板（占比降序）：

| hex | rgb | 占比 |
|---|---|---|
| `#47A0A8` | 71, 160, 168 | 38.9% |
| `#F1F2F1` | 241, 242, 241 | 30.2% |
| `#D2E3E4` | 210, 227, 228 | 11.0% |
| `#60ACB3` | 96, 172, 179 | 7.9% |
| `#A8CFD2` | 168, 207, 210 | 7.3% |
| `#87BEC3` | 135, 190, 195 | 4.7% |

整图均值 R≈150、G≈198、B≈202（绿蓝明显高于红），Lab a=−13.5（偏绿）、b=−6.5（偏蓝）——即“青色主调”。

生成的风格报告（色板 + 颜色曲线）：

<p align="center"><img src="example/style_report.png" alt="style report" width="640"></p>

> 曲线图里，灰虚线是“不变”的对角线；R/G/B 三条曲线越高于对角线表示该通道整体越亮。这里 G、B 两条曲线整体高于 R，正是青色（cyan）的来源。

### Step 3 — `style.json` 长什么样 / What style.json looks like

```jsonc
{
  "reference": "source.jpg",
  "size": [1200, 1181],
  "palette": [
    { "hex": "#47A0A8", "rgb": [71, 160, 168], "share": 0.3891 },
    { "hex": "#F1F2F1", "rgb": [241, 242, 241], "share": 0.302 }
    // ...
  ],
  "tone_curves": {
    "R": [0, 63, 65, 67, 67, 68, /* ... 256 级 ... */],
    "G": [0, 154, 156, 157, 157, 158, /* ... */],
    "B": [0, 160, 163, 164, 165, 165, /* ... */]
  },
  "channel_means": { "R": 150.2, "G": 198.4, "B": 202.1 },
  "lab_stats": { "mean": [77.05, -13.49, -6.45], "std": [/* ... */] }
}
```

### Step 4 — 套到另一张图（test），看前后对比

```bash
python color_style.py apply example/test.jpg example/style.json -o example/test_styled.jpg
```

左边是原图（暖色人像），右边是套用青色风格之后：

<p align="center"><img src="example/test_compare.jpg" alt="before / after" width="720"></p>

> 数值上，套用后整图均值从 (R195.9, G183.8, B176.3) 变为 (R152.1, G198.1, B199.9)，与参考图 (R150.2, G198.4, B202.1) 十分接近——亮度与色相被正确迁移。

---

## 目录结构 / File layout

```
color-style-transfer/
├── color_style.py          # 核心工具（提取 + 套用，仅需 Pillow + numpy）
├── report.py               # 可选：把 style.json 渲染成“色板 + 曲线”报告（需 matplotlib）
├── README.md
├── LICENSE
└── example/
    ├── source.jpg          # 参考图（风格来源）
    ├── test.jpg            # 测试图（原图，未改）
    ├── style.json          # 从 source.jpg 提取出的风格画像
    ├── style_report.png    # 色板 + 颜色曲线可视化
    ├── test_styled.jpg     # 套用风格后的结果
    └── test_compare.jpg    # 前后对比图（缩放版）
```

---

## 许可 / License

[MIT](LICENSE)
