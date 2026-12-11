# File-print

把一堆 PDF 拼到一张纸上，然后打印。就这么点事，全在本机跑，文件不出门。功能包括多文件合并、N 页拼版、实时预览和打印；界面是浅色风格，后端 Flask 加 PyMuPDF。

## 能做什么

- 拖进来一批文件或整个文件夹，不支持的类型自动跳过。所有格式在上传那一刻就转成 PDF，后面的拼版、预览、打印走的是同一条链路，不用分别对待。
- 图片支持 JPG / PNG / BMP / TIFF（含多页）/ WebP / GIF，还有 **PSD**（取 Pillow 合成出来的可见画面）。长边统一归一到 A4、比例不动，EXIF 里的方向信息会自动纠正。
- 文档支持 Word / WPS（doc / docx / wps）、TXT、Excel / WPS（xls / xlsx / et）、PPT / WPS（ppt / pptx / dps）。
- 矢量格式 EPS / AI / CDR：机器上有 Ghostscript / LibreOffice / Office / WPS 就调用它精确转换；没装的话，只能读文件里嵌的预览图。
- 每份文件可以单独圈定页码范围，也能单独转 90°。
- 排序有两条路：按文件名（中文拼音、数字大小，跟资源管理器一个规矩）、页数、加入时间，升降序都行；嫌不够自由就切「手动排序」，直接拖卡片。
- 文件方向按顺序（列表从上往下）或逆序（从最后一份倒着排），预览、生成、打印三处一起生效。
- 每张纸放 1 / 2 / 4 / 6 / 9 页，纸张选 A4 / A3 / Letter / 跟着首份走。
- 纸张方向、边距、装订线、Z/N 顺序、适应还是填满，都能调。
- 单元格边框、源页码、文字水印、纸张张号，按需开。
- 改完参数 300ms 后预览自动刷新，成品张数、源页数、页面尺寸都摆在上面。
- 打印预览能一张张翻、能缩放（适应窗口或 25%–400%），左边有胶片条，方向键和 Esc 也能操作。
- 生成 PDF 会自动下载，另外也留了一个「下载成品 PDF」的按钮。
- 打印通道依次试 SumatraPDF、Ghostscript、Windows 默认程序。
- 想先看命令不真打印，用干跑测试。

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

> 某个矢量文件既没有可用的转换程序、里面也没有内嵌预览图，程序会明确提示，不会闷头生成一张空白页糊弄过去。

## 环境

- Windows 10/11
- Python 3.13（已在 3.13.12 上验证）
- Flask 3.1.3
- PyMuPDF 2.2
- Pillow 13.0.0（图片 / PSD 解码）
- xlrd 2.0.2（老版 XLS / ET 解析）
- pytest 9.2.0（仅测试需要）
- 可选装：WPS / Microsoft Office / LibreOffice / Ghostscript，用来精确转换老二进制和矢量格式

## 安装

```bat
pip install -r requirements.txt
```

## 启动

### 免 Python 运行（推荐）

去发布页下 `File-print-vX.Y.Z.exe`，双击就开。单个 exe 里塞了 Python 运行时、WebView2 窗口宿主和全部依赖，Python 不用装。**只有桌面内嵌窗口**这一种形态：程序弹自己的窗口，界面就是原生桌面应用。

> 程序会在 exe 所在目录建 `data/`。挪动 exe 时记得把 `data/` 一起带走，不然历史文件会留在原地。

- 启动大约 2.5 秒（单文件形态，每次开都会把内置依赖解到临时目录）
- 关掉应用窗口就退出，不会留控制台
- 默认端口 8765，被占了就顺延 8766、8767……只监听本机回环，不对外开放
- `data/` 放上传件、缩略图和成品
- 生成 PDF 时会弹系统原生「另存为」对话框
- 窗口依赖 Microsoft Edge WebView2 Runtime，Win10 较新版本和 Win11 默认就有。缺了的话程序先自动静默装内置的引导安装器（要联网），装失败就弹窗说明、非零状态退出
- **不能联网的电脑**：下载 [WebView2 离线安装包（x64，约 280MB）](https://go.microsoft.com/fwlink/?linkid=2124701)，改名成 `MicrosoftEdgeWebView2RuntimeInstallerX64.exe` 丢到 `File-print.exe` 同目录，程序检测到会自动离线装；也可以自己先双击装一次，机器级永久生效

### 源码运行

双击 `run.bat`，或者：

```bat
python app.py
```

源码运行同样只支持桌面内嵌窗口（要 `pywebview` 加 WebView2）。端口可以用 `--port` 指定：

```bat
python app.py --port 9000
```

## 怎么用

1. 把 PDF 拖进来，或者点上传。
2. 在文件卡片里填页码范围，写法像 `1-3,5`、`8-`、`-3`；留空就是全部页面。
3. 左上角「拼版顺序」选按文件名 / 页数 / 加入时间排，点 ↑↓ 换升降序；选「手动排序」后直接拖卡片。
4. 某份文件要转，点卡片右边的「⋯」菜单选「旋转 90°」。
5. 右侧设每张页数、纸张、方向、边距、装订线、页面顺序（Z/N）、缩放和文件方向（顺序 / 逆序）。
6. 想先核对版式就点「打印预览」一张张翻，没问题再点「生成 PDF」或「打印」。

## 打印预览

点右栏「打印预览」打开浮层：

- 左边胶片条列出所有纸张缩略图，点哪张跳哪张
- 顶上一排：`−` / `+` 缩放、「适应窗口」、关闭
- 底部：上一张 / 下一张、`第 n / 共 N 张`、当前这张收了哪些源页、「按此版式打印」
- 快捷键：`←` `→` 翻页，`+` `-` 缩放，`Esc` 关闭

缩略图按需渲染、渲染完缓存，来回翻页不会反复拼版。

## 页码范围

- `1-3,5`：第 1、2、3、5 页
- `8-`：第 8 页到最后一页
- `-3`：第 1 页到第 3 页
- 空字符串：全部页面
- 认不出的片段直接忽略；整段都没识别出页码，就当全部页面处理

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

用 `File-print.spec`，模板、静态资源、PyMuPDF 和 SumatraPDF 都塞进包里：

```bat
set FILE_PRINT_ONEDIR=1
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm File-print.spec
```

产物在 `dist/File-print.exe`（单文件，约 46MB）。MuPDF 版面分析的 ONNX 模型、numpy、PIL 的 AVIF 解码器、MuPDF 开发头文件和 OpenSSL 都剔掉了。

- **单文件（发布用）**：默认构建就是这个形态，产物是单个 `dist/File-print.exe`，分发时改名 `File-print-vX.Y.Z.exe`；启动约 2.5 秒
- **onedir（自用／追启动速度）**：设 `FILE_PRINT_ONEDIR=1`，产物是 `dist/File-print/` 文件夹，启动约 1 秒，但分发时得连 `_internal/` 一起打包，光拷 exe 不够
- 图标用 `.workbuddy/make_icon.py` 生成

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

按这个顺序试：

1. SumatraPDF：`-print-to` 指定打印机，支持份数和双面
2. Ghostscript：`mswinpr2` 输出到打印机
3. Windows ShellExecute：交给默认 PDF 程序，只能单份单面

「测试打印通道（不送印）」只生成 PDF、返回将要执行的命令，不会真打印。

## 数据与隐私

- 上传件、缩略图、成品都存在项目 `data/` 目录
- 启动时清掉 24 小时前的成品和预览缩略图
- 服务只听 `127.0.0.1`，文件不往云端传

## 已知限制

- 只认未加密的 PDF，带密码的会被拒
- 单文件和总上传上限 10GB
- 打印要靠本机装了 SumatraPDF、Ghostscript 或默认 PDF 程序
- ShellExecute 通道不支持份数和双面
- 打印整份 PDF 只提交一条 Windows 打印作业，不会再拆成多条队列任务
- 进度读的是打印队列上报的已打印页数；有些驱动不报总页数，界面就显示不确定进度条
- 新增「逐张提交」开关：打开后软件把成品 PDF 按页拆开逐张送印，每张真正打完才 +1，进度精确到每张纸，绕开驱动不上报页数的问题（适合 FX DocuCentre S2011 这类驱动）。默认整份提交不变；逐张提交在份数多时较慢，建议只打一份时用
- 取消是从打印队列撤单，已经物理吐出来的页收不回来
- 暂停 / 继续由打印队列执行，打印机当场停；驱动不支持的话（比如弹窗型 PDF 虚拟打印机）程序读不到队列，直接提示「已发送」
- 前端只适配了 Light 模式
- 发布包是单文件 exe（`File-print-vX.Y.Z.exe`），双击即用；onedir 形态只供自用，分发时要保证 `File-print.exe` 和 `_internal/` 同级
- 非「高」质量档会把页面转成位图（矢量文字选不了、放大会糊），大文档预光栅化也慢
- 补打面板不支持 exe 重启后恢复。作业记录存在内存里，一重启就没了
