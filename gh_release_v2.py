"""在 NAS 上执行：创建 v2.0.0 Release（不在此上传大资产）。输出脱敏。"""
import json
import os
import urllib.error
import urllib.request

TOKEN = os.environ.get("GH_TOKEN", "")
if not TOKEN:
    print("NO_TOKEN")
    raise SystemExit(1)

body = {
    "tag_name": "v2.0.0",
    "name": "v2.0.0 扩展输入格式",
    "body": (
        "File-print 第二版。\n\n"
        "- 新增输入：Word/WPS(doc/docx/wps)、TXT、Excel/WPS(xls/xlsx/et)、"
        "PPT/WPS(ppt/pptx/dps)、PSD、EPS、AI、CDR\n"
        "- 内置 OOXML/TXT/XLS/PSD 解析，无需装 Office；老二进制与矢量格式"
        "优先调用本机 Office/WPS/LibreOffice/Ghostscript，并支持内嵌预览图兜底\n"
        "- 修复删除条目时原始上传件未清理、前端 .xlsx 被过滤的问题\n"
        "- 原有拼版、成册、排序、逆序、打印预览与内置打印通道全部保持不变\n\n"
        "下载 `File-print.exe` 双击即可运行，无需安装 Python。"
    ),
    "draft": False,
    "prerelease": False,
}
req = urllib.request.Request(
    "https://api.github.com/repos/p12138/File-print/releases",
    data=json.dumps(body).encode(),
    headers={
        "Authorization": "Bearer " + TOKEN,
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "file-print-release",
    },
)
try:
    with urllib.request.urlopen(req, timeout=90) as response:
        data = json.load(response)
    print("release_status: 201")
    print("release_url:", data.get("html_url"))
    print("RELEASE_OK")
except urllib.error.HTTPError as exc:
    detail = exc.read().decode("utf-8", "replace").replace(TOKEN, "***")[:400]
    print("release_status:", exc.code)
    print("release_error:", detail)
    raise SystemExit(1)
