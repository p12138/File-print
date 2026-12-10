# File-print

本机运行的 PDF 多文件合并、N 页拼版、实时预览与打印工具。前端采用 Apple SwiftUI / HIG（Light）视觉风格，后端使用 Flask + PyMuPDF，所有文件只在本机处理。

## 功能

- 多选或整文件夹拖入，自动过滤不支持的类型；所有格式在上传时统一转成 PDF，后续拼版 / 预览 / 打印链路完全一致
- 图片：JPG / PNG / BMP / TIFF（含多页）/ WebP / GIF，**PSD**（Pillow 合成可见画面），长边归一到 A4 并保留原比例、EXIF 方向自动纠正
- 文档：Word / WPS（doc / docx / wps）、TXT、Excel / WPS（xls / xlsx / et）、PPT / WPS（ppt / pptx / dps）
- 矢量：EPS / AI / CDR，优先调用本机已有的 Ghostscript / LibreOffice / Office / WPS 精确转换；没有时从文件内嵌预览图兜底
- 每份文件独立设置页码范围与 90° 旋转
- **灵活排序**：按文件名（中文拼音 / 数字大小，与资源管理器一致）、页数、加入时间升序或降序；也可切到「手动排序」直接拖动卡片调整顺序
- **文件方向**：顺序（列表从上到下）或逆序（从最后一份往前排），预览、生成与打印三条链路同步生效
- 1 / 2 / 4 / 6 / 9 页拼版，A4 / A3 / Letter / 跟随首份
- 纸张方向、边距、装订线、Z/N 顺序、适应/填满
- 单元格边框、源页码、文字水印、纸张张号
- 300ms 防抖实时预览，显示成品张数、源页数与页面尺寸
- **打印预览**：逐张翻页、缩放（适应窗口 / 25%–400%）、左侧胶片条、方向键与 Esc 快捷键
- 一键生成 PDF 并自动下载，同时保留「下载成品 PDF」显式入口
- 交互动效：按压回弹、指针跟随高光、玻璃按钮反光、分段控件滑动底板、卡片悬浮菜单、搜索结果过渡、成功/失败状态确认
- SumatraPDF → Ghostscript → Windows 默认程序三级打印通道
- 打印通道干跑测试（只显示命令，不送印）
- 打印进度（页级）、一键取消、暂停 / 继续。

## 格式转换说明（第二版）

| 输入 | 转换方式 | 是否需要额外软件 |
| --- | --- | --- |
| PDF、JPG/PNG/BMP/TIFF/WebP/GIF、PSD | 内置解码，直接生成 PDF 页 | 否 |
| TXT | 内置排版，自动识别 UTF-8 / GB18030 / BIG5 | 否 |
| DOCX / XLSX / PPTX | 内置 OOXML 解析，保留文字、表格、图片与页面尺寸 | 否 |
| WPS 的 WPS / ET / DPS 文档 | ZIP 容器内按同类 OOXML 解析；私有二进制走本机 WPS | 老格式需装 WPS |
| DOC / XLS / PPT 老二进制 | XLS 用内置 xlrd；DOC / PPT 调本机 Office / WPS / LibreOffice | DOC / PPT 需装其一 |
| EPS / AI | AI 若为 PDF 兼容则直接用；否则调 Ghostscript，失败时读内嵌预览图 | 精确转换需 Ghostscript |
| CDR | 调 LibreOffice，失败时读内嵌预览图 | 精确转换需 LibreOffice |

> 若某个矢量文件既没有可用转换程序、也没有内嵌预览图，程序会给出明确提示，不会静默生成空白页。

## 环境

- Windows 10/11
- Python 3.13（已在 3.13.12 上验证）
- Flask 3.1.3
- PyMuPDF 2.2
- Pillow 13.0.0（图片 / PSD 解码）
- xlrd 2.0.2（老版 XLS / ET 解析）
- pytest 9.2.0（仅测试需要）
- 可选：WPS / Microsoft Office / LibreOffice / Ghostscript（用于老二进制格式与矢量格式的精确转换）

## 安装

```bat
pip install -r requirements.txt
```

## 启动

### 免 Python 运行（推荐）

下载发布页的 `File-print-vX.Y.Z.exe`，双击即可运行。单个 exe 已内置 Python 运行时、WebView2 窗口宿主与全部依赖，无需安装 Python、**仅支持桌面内嵌窗口**：程序直接弹出自己的应用窗口，界面就是原生桌面应用。

> 程序会在 exe 所在目录创建 `data/`；移动 exe 时把 `data/` 一起带走，否则历史文件会留在原处。

- 启动约 2.5 秒（单文件形态，每次启动会把内置依赖解包到临时目录）
- 关闭应用窗口即退出程序（无控制台窗口残留）
- 默认端口 8765；若被占用会自动顺延到 8766、8767…（仅本机回环，不对外开放）
- 程序会在 exe 所在目录创建 `data/`，用于存放上传件、缩略图与成品
- 生成 PDF 时弹原生「另存为」对话框
- 窗口依赖 Microsoft Edge WebView2 Runtime；Win10 较新版本与 Win11 默认已安装。缺失时程序会先自动静默安装内置的引导安装器（需联网），失败则弹窗说明并以非零状态退出
- **不能联网的电脑**：下载 [WebView2 离线安装包（x64，约 280MB）](https://go.microsoft.com/fwlink/?linkid=2124701)，重命名为 `MicrosoftEdgeWebView2RuntimeInstallerX64.exe` 放到 `File-print.exe` 同目录，程序检测到后会自动离线安装；也可以直接双击离线安装包装一次（机器级永久生效）

### 源码运行

双击 `run.bat`，或：

```bat
python app.py
```

程序仅支持桌面内嵌窗口（需要 `pywebview` + WebView2）。可用 `--port` 指定端口：

```bat
python app.py --port 9000
```

## 使用

1. 拖入或点击上传 PDF。
2. 在文件卡片中填写页码范围，例如 `1-3,5`、`8-`、`-3`；留空表示全部页面。
3. 在左上「拼版顺序」选择按文件名 / 页数 / 加入时间排序，点 ↑↓ 切换升降序；选「手动排序」后可直接拖动卡片调整顺序。
4. 需要旋转某份文件时，点卡片右侧的「⋯」菜单选「旋转 90°」。
5. 在右侧选择每张页数、纸张、方向、边距、装订线、页面顺序（Z/N）、缩放与文件方向（顺序/逆序）。
6. 预览确认后点击“打印预览”逐张核对版式，或直接点击“生成 PDF”/“打印”。

## 打印预览

点击右栏「打印预览」打开浮层：

- 左侧胶片条列出全部纸张缩略图，点击任意一张直接跳转
- 顶部工具：`−` / `+` 缩放、`适应窗口`、关闭
- 底部：上一张 / 下一张、`第 n / 共 N 张`、当前张包含的源页范围、`按此版式打印`
- 快捷键：`←` `→` 翻页，`+` `-` 缩放，`Esc` 关闭

缩略图按需渲染并缓存，翻页不会重复拼版。


## 页码范围

- `1-3,5`：第 1、2、3、5 页
- `8-`：第 8 页到最后一页
- `-3`：第 1 页到第 3 页
- 空字符串：全部页面
- 无法识别的片段会被忽略；如果整段都没有可识别页码，则按全部页面处理

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/printers` | 本机打印机列表 |
| POST | `/api/upload` | 上传 PDF，字段名 `files[]` |
| POST | `/api/preview` | 生成首页预览与张数估算 |
| POST | `/api/sheets` | 为打印预览构建一次拼版结果，返回 `token`、`total`、`size` |
| GET | `/api/sheet_img/<token>/<index>` | 按需渲染并缓存指定张的预览图 |
| POST | `/api/build` | 生成成品 PDF |
| POST | `/api/print` | 发送打印；`dry_run: true` 只返回命令 |
| DELETE | `/api/item/<id>` | 删除已上传文件 |
| GET | `/files/<job_id>.pdf` | 下载成品 |

`/api/preview`、`/api/build`、`/api/print` 的请求体：

```json
{
  "items": [{"id": "...", "pages": "1-3,5", "rotate": 0}],
  "opts": {
    "nup": 4,
    "paper": "A4",
    "orientation": "auto",
    "margin_mm": 8,
    "gutter_mm": 4,
    "order": "z",
    "scale": "fit",
    "center": true,
    "border": false,
    "page_numbers": {"enabled": false, "start": 1, "format": "{n}/{total}", "size": 8},
    "watermark": {"enabled": false, "text": "仅供内部使用", "opacity": 0.12, "size": 48, "angle": 45},
    "sheet_numbers": {"enabled": false, "format": "第 {n} 张 / 共 {total} 张", "size": 8}
  }
}
```

## 打包

用 `File-print.spec` 打包，内嵌模板、静态资源、PyMuPDF 与 SumatraPDF：

```bat
set FILE_PRINT_ONEDIR=1
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm File-print.spec
```

产物在 `dist/File-print.exe`（单个文件，约 46MB）。已剔除 MuPDF 版面分析的 ONNX 模型、numpy、PIL 的 AVIF 解码器、MuPDF 开发头文件与 OpenSSL。

- **单文件（发布用）**：默认构建即为此形态，产物是单个 `dist/File-print.exe`，分发时重命名为 `File-print-vX.Y.Z.exe`；启动约 2.5 秒
- **onedir（自用／追启动速度）**：设 `FILE_PRINT_ONEDIR=1`，产物是 `dist/File-print/` 文件夹，启动约 1 秒，但分发时必须连同 `_internal/` 一起打包，不能只拷 exe
- 图标由 `.workbuddy/make_icon.py` 生成

## 项目结构

```
app.py                  Flask 入口与全部路由
core/impose.py          拼版算法（纯函数，矢量放置）
core/printing.py        打印机枚举与三级打印通道
core/storage.py         上传件、缩略图、预览缓存、成品管理
templates/index.html    页面结构
static/style.css        SwiftUI / HIG 基础样式
static/motion.css       交互动效层与新增组件（预览浮层、悬浮菜单、搜索）
static/app.js           业务交互（上传、排序、预览、打印）
static/motion.js        指针跟随、滑动底板、状态确认等动效逻辑
tests/test_impose.py    6 条拼版单元测试
assets/app.ico          exe 图标
```

## 测试

```bat
python -m pytest tests -q
```

## 打印通道

程序按以下顺序尝试：

1. SumatraPDF：`-print-to` 指定打印机，支持份数与双面
2. Ghostscript：`mswinpr2` 输出到打印机
3. Windows ShellExecute：交给默认 PDF 程序，仅支持单份单面

“测试打印通道（不送印）”只生成 PDF 并返回将执行的命令，不会真的打印。

## 数据与隐私

- 上传件、缩略图、成品均保存在项目 `data/` 目录
- 启动时清理 24 小时前的成品与预览缩略图
- 服务只监听 `127.0.0.1`，文件不上传云端

## 已知限制

- 仅支持未加密的 PDF；需要密码的文件会被拒绝
- 单文件与总上传大小限制为 10GB
- 打印依赖本机已安装的 SumatraPDF、Ghostscript 或默认 PDF 程序
- ShellExecute 通道不支持份数与双面
- 打印整份 PDF 只提交一条 Windows 打印作业，不会再产生多条队列任务。
- 进度来自打印队列上报的已打印页数；部分驱动不上报总页数时，界面显示不确定进度条。
- 取消会从打印队列中撤单，已被打印机物理吐出的页无法收回。
- 暂停/继续由打印队列执行，打印机当场停止；若驱动不支持（如弹窗型 PDF 虚拟打印机），程序读不到队列，会直接提示“已发送”。
- 前端仅适配 Light 模式
- 发布包为单文件 exe（`File-print-vX.Y.Z.exe`），双击即用；onedir 形态仅供自用，分发需保持 `File-print.exe` 与 `_internal/` 同级
- 非「高」质量档会把页面转为位图（矢量文字不可选中/放大模糊），且预光栅化大文档较慢。
- 补打面板不支持 exe 重启后恢复；作业记录保存在内存，重启后丢失。
