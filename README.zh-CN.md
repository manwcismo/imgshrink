# imgshrink

批量缩放、转换、压缩图片——可以用命令行，也可以在浏览器里直接用、免安装。

[English README](README.md)

## 两种用法

### 1. 网页版（免安装，处理照片推荐）

用任意现代浏览器打开 [`docs/index.html`](docs/index.html)（或把仓库的
`docs/` 目录开成 GitHub Pages）。把一张或多张图片拖进去，设最大宽高，
选 WebP / JPEG / PNG 和质量，逐张对比原图与压缩后的体积，然后单张下载
或全部下载。全部用浏览器自带的图片编解码在本地处理，文件不会上传。

### 2. 命令行版（批量处理文件夹、写脚本）

```bash
git clone https://github.com/manwcismo/imgshrink.git
cd imgshrink
pip install .              # 只处理 PPM/BMP，零依赖
pip install ".[pillow]"    # 加上 Pillow 后支持 PNG/JPEG/WebP/GIF

imgshrink photos/ -o photos_small/ --format webp --max-width 1600 --quality 82 --recursive
imgshrink scan.bmp -o out/ --scale 0.5
imgshrink input.ppm -o out/ --format bmp --method nearest
imgshrink photos/ --dry-run --recursive   # 只看计划，不写文件
```

不安装直接跑（在项目目录里）：`PYTHONPATH=src python3 -m imgshrink ...`

## 功能

- **批量处理**单个文件或整个目录，可 `--recursive` 递归子目录（保留目录
  结构；输出目录不会被重复扫描；绝不覆盖原图）。两个输入若会写到同一个
  输出文件（如 `a.ppm` + `a.bmp` → `a.png`），第二个会明确报错而不是
  悄悄覆盖第一个的结果；输出目录里以前运行留下的同名输出则会被覆盖。
  输出目录不能是输入目录本身或它的上级目录。
- **缩放**：`--max-width` / `--max-height`（保持比例、只缩不放大）或
  `--scale`，算法可选 `--method nearest`（最近邻）或 `bilinear`（双线性，
  中心对齐采样，自己实现的）。
- **格式互转**：PPM ⇄ BMP 只用标准库；装了可选的 Pillow 后支持
  PNG / JPEG / WebP / GIF。格式靠文件头识别，不看扩展名。
- **压缩**：缩放、换格式（如 BMP → WebP）、JPEG/WebP 的 `--quality`，
  以及 BMP 的位深选择——`--quality` 小于 60 时去掉透明通道
  （32 位 → 24 位，小 25%）。
- **如实报告**：每个文件都报 `OK` / `SKIP` / `FAIL` 及原因，含尺寸、
  体积变化和节省百分比，最后有汇总。做不了的事明确报错，绝不假装成功；
  有失败时退出码非 0。
- **零运行时依赖**：只要 Python 3.10+ 标准库，Pillow 只是可选增强。

## 参数

| 参数 | 说明 |
|---|---|
| `input` | 输入图片文件或目录 |
| `-o, --output 目录` | 输出目录（默认 `<输入>_shrunk`；单文件默认 `./imgshrink-output`） |
| `--format {ppm,bmp,png,jpeg,jpg,webp,gif}` | 输出格式（`jpg` 即 `jpeg`；默认保持原格式） |
| `--max-width N` / `--max-height N` | 缩到不超过该尺寸，保持比例，只缩不放大 |
| `--scale F` | 缩放倍数，如 `0.5`（大于 1 可放大；先缩放，再被 `--max-*` 封顶） |
| `--quality 1-100` | JPEG/WebP 质量（Pillow）；BMP 时 <60 去掉透明通道（32→24 位）；PPM/PNG/GIF 忽略此参数 |
| `--method {nearest,bilinear}` | 缩放算法（默认 `bilinear`） |
| `--recursive` | 递归处理子目录 |
| `--dry-run` | 只报告计划，不写文件 |

报告示例：

```
OK      photos/a.png -> photos_small/a.webp  4032x3024 -> 1600x1200  5242880 -> 412300 bytes (+92.1% saved)
SKIP    photos/notes.txt  (unrecognized file header (not a supported image))
Done: 1 succeeded, 1 skipped, 0 failed. Total 5242880 -> 412300 bytes (+92.1% saved).
```

## 格式支持

| 格式 | 读 | 写 | 需要 |
|---|---|---|---|
| PPM（P3/P6，含 16 位 maxval） | ✅ | ✅（P6） | 标准库 |
| BMP（24/32 位未压缩） | ✅ | ✅ | 标准库 |
| PNG、JPEG、WebP、GIF（第一帧） | ✅ | ✅ | Pillow，或网页版 |

## 限制及原因

- **命令行处理 PNG/JPEG/WebP 需要 Pillow。** Python 标准库根本没有图片
  编解码器：没有 PNG 的滤波/DEFLATE 流水线、没有 JPEG 的 DCT/哈夫曼
  编解码、没有 WebP 编码器。从零写一套正确兼容的编解码器工程量巨大且
  容易出错，会喧宾夺主。所以 imgshrink 有 Pillow 时用 Pillow，没有时
  明确告诉你（`pip install Pillow`，或用网页版——浏览器自带编解码器）。
  设 `IMGSHRINK_NO_PILLOW=1` 可强制走纯标准库路径。
- **PPM 和 BMP 是未压缩格式**，所谓“压缩”只能靠缩放和降位深，没有熵
  编码可挤。照片想大幅变小请转 WebP/JPEG。
- PPM 没有透明通道，转 PPM 会丢透明度；输出 JPEG 时透明部分填白色。
- 动图 GIF/WebP 只处理第一帧。
- 32 位 BMP 若每个像素的透明字节都是 0，会按完全不透明处理
  （很多写入工具根本不用这个字节）；只要有非零透明值就保留透明度。
- 输出上限 1 亿像素，防止 `--scale` 误填导致超大内存分配。
- 退出码：无失败（含跳过）为 `0`；有文件失败为 `1`；
  输入不存在等参数错误为 `2`。
- 双线性缩放是点采样；照片大幅缩小时，网页版（浏览器高质量平滑）或
  基于 Pillow 的工具画质可能略好。
- 纯 Python 逐像素循环处理日常批量没问题，超大图片会比原生工具慢。

## 当库用

```python
from imgshrink import parse_ppm, resize, write_bmp

image = parse_ppm(open("in.ppm", "rb").read())
small = resize(image, 320, 240, method="bilinear")
open("out.bmp", "wb").write(write_bmp(small, bit_depth=24))
```

## 开发

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

测试会真实生成 PPM/BMP 样本（包括手工构造的带行填充 BMP），验证解析、
两种缩放、格式转换、递归批量 CLI、`--dry-run`、无 Pillow 时请求 PNG 的
明确报错，以及装了 Pillow 时真实的 PNG→JPEG、PPM→WebP 转换。

## 许可证

MIT © manwcismo，见 [LICENSE](LICENSE)。
