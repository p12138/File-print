#!/bin/bash
# 在 NAS 上执行：GH_TOKEN 由环境变量注入（不落盘、不进命令行）；curl 上传 45MB exe。
set -u
if [ -z "${GH_TOKEN:-}" ]; then echo "NO_TOKEN"; exit 1; fi

UPLOAD_URL=$(python3 - <<'PY'
import json, os, urllib.request
req = urllib.request.Request(
    "https://api.github.com/repos/p12138/File-print/releases/tags/v2.0.0",
    headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
             "Accept": "application/vnd.github+json",
             "User-Agent": "file-print-release"})
with urllib.request.urlopen(req, timeout=60) as r:
    data = json.load(r)
print(data["upload_url"].split("{")[0])
PY
)
echo "upload endpoint resolved"

STATUS=$(curl -s -o /tmp/gh_asset_v2_result.json -w "%{http_code}" \
  -X POST "${UPLOAD_URL}?name=File-print.exe" \
  -H "Authorization: Bearer ${GH_TOKEN}" \
  -H "Accept: application/vnd.github+json" \
  -H "Content-Type: application/octet-stream" \
  -H "User-Agent: file-print-release" \
  --data-binary @/tmp/file-print-push-v2/dist/File-print.exe \
  --max-time 300)
echo "asset_status: $STATUS"
python3 -c "
import json
d = json.load(open('/tmp/gh_asset_v2_result.json'))
if 'name' in d:
    print('asset_name:', d['name'], 'size:', d.get('size'))
else:
    print('error:', str(d.get('message'))[:200])
"
rm -f /tmp/gh_asset_v2_result.json
[ "$STATUS" = "201" ] && echo "ASSET_OK" || exit 1
