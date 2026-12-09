"""在 NAS 上执行：GH_TOKEN 由环境变量注入，推送 v2 源码与标签。输出全程脱敏。"""
import base64
import os
import subprocess

TOKEN = os.environ.get("GH_TOKEN", "")
if not TOKEN:
    print("NO_TOKEN")
    raise SystemExit(1)

remote = f"https://p12138:{TOKEN}@github.com/p12138/File-print.git"
env = dict(os.environ)
env["GIT_TERMINAL_PROMPT"] = "0"
env["GIT_CONFIG_COUNT"] = "2"
env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {base64.b64encode(('p12138:' + TOKEN).encode()).decode()}"
env["GIT_CONFIG_KEY_1"] = "credential.helper"
env["GIT_CONFIG_VALUE_1"] = ""


def run(args):
    result = subprocess.run(args, env=env, capture_output=True, text=True, cwd="/tmp/file-print-push-v2")
    out = (result.stdout + result.stderr).replace(TOKEN, "***").replace(remote, "***")
    print(f"$ git {args[1] if len(args) > 1 else ''} -> rc={result.returncode}")
    if out.strip():
        print(out.strip()[-1500:])
    return result.returncode


if run(["git", "push", remote, "HEAD:refs/heads/main"]) != 0:
    raise SystemExit(1)
if run(["git", "push", remote, "v2.0.0"]) != 0:
    raise SystemExit(1)
print("PUSH_OK")
