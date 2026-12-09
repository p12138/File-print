"""在 NAS 上执行：GH_TOKEN 由环境变量注入。完成 v2.0.1 推送 + Release + 资产上传。输出全程脱敏。"""
import base64
import json
import os
import subprocess
import urllib.request

TOKEN = os.environ.get("GH_TOKEN", "")
if not TOKEN:
    print("NO_TOKEN")
    raise SystemExit(1)

CWD = "/tmp/file-print-push-v201"
TAG = "v2.0.1"
AUTH = f"basic {base64.b64encode(('p12138:' + TOKEN).encode()).decode()}"
env = dict(os.environ)
env["GIT_TERMINAL_PROMPT"] = "0"
env["GIT_CONFIG_COUNT"] = "2"
env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
env["GIT_CONFIG_VALUE_0"] = AUTH
env["GIT_CONFIG_KEY_1"] = "credential.helper"
env["GIT_CONFIG_VALUE_1"] = ""
remote = f"https://p12138:{TOKEN}@github.com/p12138/File-print.git"


def mask(text: str) -> str:
    return text.replace(TOKEN, "***").replace(remote, "https://***@github.com/***")


def run(args, **kw):
    result = subprocess.run(args, env=env, capture_output=True, text=True, cwd=CWD, **kw)
    out = mask(result.stdout + result.stderr)
    print(f"$ {args[0]} {' '.join(args[1:4])} -> rc={result.returncode}")
    if out.strip():
        print(out.strip()[-1200:])
    return result.returncode


# 1. 接到远端 main 之上，保持历史连续
if run(["git", "fetch", "https://p12138:***REDACTED***".replace("***REDACTED", TOKEN) + "@github.com/p12138/File-print.git", "main"]) != 0:
    raise SystemExit("FETCH_FAIL")
subprocess.run(["git", "reset", "--soft", "FETCH_HEAD"], cwd=CWD, check=True)
if run(["git", "commit", "-m", "v2.0.1: 修复 WebView2 缺失时静默降级 IE 内核"]) != 0:
    raise SystemExit("COMMIT_FAIL")
subprocess.run(["git", "tag", "-f", TAG], cwd=CWD, check=True)
if run(["git", "push", remote, "HEAD:refs/heads/main"]) != 0:
    raise SystemExit("PUSH_FAIL")
run(["git", "push", remote, TAG, "-f"])

# 2. 创建 Release（已存在则跳过）
def api(path, payload=None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/p12138/File-print{path}",
        data=json.dumps(payload).encode() if payload else None,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "file-print-release"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())

status, rel = api("/releases/tags/" + TAG)
if status == 200:
    print("release exists:", rel.get("html_url", "").replace(TOKEN, "***"))
    upload_url = rel["upload_url"].split("{")[0]
else:
    status, rel = api("/releases", {
        "tag_name": TAG,
        "name": "v2.0.1 修复另一台电脑上功能点不动",
        "body": (
            "File-print v2.0.1。\n\n"
            "- 修复部分电脑缺少 WebView2 运行时时，窗口静默降级为 IE 内核，"
            "界面能显示但所有功能点不动的问题\n"
            "- 启动时自动检测 WebView2，缺失则静默安装内置引导安装器（需联网），"
            "失败时弹窗给出手动下载指引\n"
            "- 兼容模式下显示可见提示横幅，不再无声无息\n\n"
            "下载 `File-print.exe` 双击即可运行。"
        ),
        "draft": False,
        "prerelease": False,
    })
    print("release status:", status)
    upload_url = rel.get("upload_url", "").split("{")[0]

# 3. curl 上传资产
import subprocess as sp
result = sp.run(
    ["curl", "-s", "-o", "/tmp/asset_v201.json", "-w", "%{http_code}",
     "-X", "POST", f"{upload_url}?name=File-print.exe",
     "-H", f"Authorization: Bearer {TOKEN}",
     "-H", "Content-Type: application/octet-stream",
     "-H", "User-Agent: file-print-release",
     "--data-binary", f"@{CWD}/dist/File-print.exe", "--max-time", "300"],
    capture_output=True, text=True,
)
print("asset_status:", result.stdout)
try:
    d = json.load(open("/tmp/asset_v201.json"))
    print("asset:", d.get("name"), d.get("size"), mask(str(d.get("message", "")))[:160])
except Exception as e:
    print("asset parse:", e)
os.remove("/tmp/asset_v201.json")
print("DONE")
