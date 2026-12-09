# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_all

datas = [('templates', 'templates'), ('static', 'static'), ('vendor/SumatraPDF.exe', 'vendor'), ('vendor/MicrosoftEdgeWebview2Setup.exe', 'vendor')]
binaries = []
# xlrd 只在函数内部 import，PyInstaller 静态扫描看不到，必须显式声明，
# 否则打包后的 exe 读 .xls / .et 会报「缺少 XLS 解析组件」。
hiddenimports = ['xlrd']
tmp_ret = collect_all('webview')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pythonnet')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('clr_loader')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('PIL')
# AVIF 解码器独占 7.5MB，打印场景几乎用不到，剔除以控制体积
datas += [d for d in tmp_ret[0] if 'avif' not in d[0].lower()]
binaries += [b for b in tmp_ret[1] if '_avif' not in b[0].lower()]
hiddenimports += [h for h in tmp_ret[2] if 'avif' not in h.lower()]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pytest', 'tkinter', 'transformers', 'onnx', 'torch', 'tensorflow',
        'soundfile', 'fsspec', 'pygments', 'rich', 'pandas', 'matplotlib',
        # 以下为体积优化：PyMuPDF 2.2 的元数据把版面分析那一套全标成依赖，
        # 但本项目只做拼版/打印，完全不碰 layout/OCR，实测屏蔽后功能全部正常。
        # 注意：不要排除 pymupdf.table / pymupdf.layout —— pymupdf 的 __init__
        # 顶层就 from .table import，排掉会直接 ImportError 起不来。它们的
        # Python 代码只有几百 KB，真正的大头是下面要过滤的 ONNX 模型数据。
        'numpy', 'onnxruntime', 'networkx', 'psutil', 'tabulate', 'yaml',
        'pymupdf_layout', 'pymupdf4llm', 'pymupdf.pymupdf_rag',
        # 【禁止排除 ssl / _ssl】
        # 曾经为省 9MB 把 ssl 排掉，结果是 pywebview 的 webview/http.py 顶层
        # `import ssl` 直接炸掉，内嵌窗口起不来、静默降级成系统浏览器——
        # 体积省了 9MB，程序却从「桌面应用」退化成「网页」。这条不要再踩。
    ],
    noarchive=False,
    optimize=1,
)


def _is_dead_weight(name: str) -> bool:
    """体积优化：剔除运行时用不到的 MuPDF 版面分析模型、编译期头文件、PIL 的 AVIF 解码器。

    必须在 Analysis 之后过滤——这些是 PyInstaller 的 hook 自动 collect 进来的，
    在 Analysis 之前过滤会被 hook 重新加回去。
    """
    low = name.lower().replace('/', '\\')
    return (
        low.startswith('pymupdf\\layout')
        or low.startswith('pymupdf\\mupdf-devel')
        or '_avif' in low
    )


_dropped = [e for e in a.datas if _is_dead_weight(e[0])] + [
    e for e in a.binaries if _is_dead_weight(e[0])
]
a.datas = [e for e in a.datas if not _is_dead_weight(e[0])]
a.binaries = [e for e in a.binaries if not _is_dead_weight(e[0])]
_saved = 0
for _entry in _dropped:
    try:
        _saved += os.path.getsize(_entry[1])
    except OSError:
        pass
print('[spec] 剔除无用资源 %d 项，共 %.1f MB' % (len(_dropped), _saved / 1048576.0))
pyz = PYZ(a.pure)

# 两种分发形式：
#   单文件（默认）：只有一个 exe，但每次启动都要把 80MB 依赖解包到 %TEMP%，
#                   在带杀软实时扫描的机器上光解包就要 2 秒。
#   文件夹（FILE_PRINT_ONEDIR=1）：直接原地加载，启动通常 0.5 秒内。
_ONEDIR = os.environ.get('FILE_PRINT_ONEDIR') == '1'

_common = dict(
    name='File-print',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # 不开 UPX：它会把 25MB 的 mupdfcpp64.dll 每次加载都解压到内存，反而拖慢启动，
    # 同时显著提高杀软误报率。体积主要靠剔除无用资源来降。
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/app.ico'],
)

if _ONEDIR:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **_common)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='File-print')
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **_common)
