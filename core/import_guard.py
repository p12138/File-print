"""导入隔离层：把文件解析放进独立子进程，避免 native 崩溃拖垮整个程序。

为什么需要
----------
PDF 解析走 PyMuPDF / Pillow 这类 native 扩展。个别文件会让它们在 C 层直接
段错误（Windows 上表现为「已停止工作」），Python 的 try/except 捕获不到，
整个 File-print 进程会被系统结束。日志里「导入文件夹 X」之后不再出现
「导入文件夹完成」，就是崩在这一步。

做法
----
导入时不在主进程直接调 storage.save_upload，而是启动一个 worker 子进程
（同一个 exe 加一个隐藏参数 --_import-worker），由它逐个解析文件，每解析完
一个就把结果追加写进 JSONL 结果文件。某个文件把 worker 带崩后，主进程读取
结果文件定位崩溃的文件，把它标记为导入失败，再拉起新 worker 处理剩下的
文件。界面、打印、其它文件都不受影响。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from werkzeug.datastructures import FileStorage

from . import applog, storage

WORKER_FLAG = "--_import-worker"
CRASH_HINT = "该文件使解析组件崩溃，已跳过（其余文件照常导入）"


def _log() -> Any:
    return applog.get()


# ---------------------------------------------------------------- 子进程侧

def _apply_worker_dirs_from_env() -> None:
    """让 worker 用上主进程指定的落盘目录（测试隔离 + frozen 场景一致）。"""
    upload_dir = os.environ.get("FILE_PRINT_WORKER_UPLOAD_DIR", "").strip()
    thumb_dir = os.environ.get("FILE_PRINT_WORKER_THUMB_DIR", "").strip()
    if upload_dir:
        storage.UPLOAD_DIR = Path(upload_dir)
        storage.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if thumb_dir:
        storage.THUMB_DIR = Path(thumb_dir)
        storage.THUMB_DIR.mkdir(parents=True, exist_ok=True)


def worker_main(argv: list[str]) -> int:
    """worker 进程入口：逐个解析文件，把每条结果立即落盘。"""
    try:
        flag_pos = argv.index(WORKER_FLAG)
        task_path = Path(argv[flag_pos + 1])
        result_path = Path(argv[flag_pos + 2])
    except (ValueError, IndexError):
        print("worker: 缺少参数")
        return 2

    _apply_worker_dirs_from_env()

    try:
        payload = json.loads(task_path.read_text(encoding="utf-8"))
        entries = payload.get("entries", [])
    except Exception as exc:  # noqa: BLE001
        print(f"worker: 读取任务失败 {exc}")
        return 2

    logger = _log()
    try:
        out = result_path.open("a", encoding="utf-8")
    except OSError as exc:
        print(f"worker: 打开结果文件失败 {exc}")
        return 3

    with out:
        # 仅测试用：模拟某个文件触发 native 段错误（进程硬退出，Python 无法拦截）。
        # 规则格式：
        #   "文件名"        -> 该文件在任意 mode 都崩（验证「最终跳过」逻辑）
        #   "文件名:0"      -> 只在 mode=0 崩（验证降级后成功）
        #   "文件名:0,1"    -> 在 mode=0/1 崩，mode=2 成功
        crash_rule = os.environ.get("FILE_PRINT_TEST_CRASH_ON", "").strip()
        crash_name, _, crash_modes_raw = crash_rule.partition(":")
        crash_modes = {
            int(part) for part in crash_modes_raw.split(",") if part.strip().isdigit()
        }
        for entry in entries:
            index = int(entry["index"])
            source = str(entry["path"])
            display_name = str(entry.get("display_name") or Path(source).name)
            mode = int(entry.get("mode", 0) or 0)
            logger.info("隔离导入：处理 %s（mode=%d）", display_name, mode)
            if crash_name and crash_name == display_name:
                if not crash_modes or mode in crash_modes:
                    os._exit(139)
            record: dict[str, Any] = {
                "index": index, "display_name": display_name, "mode": mode,
            }
            try:
                with open(source, "rb") as handle:
                    upload = FileStorage(stream=handle, filename=display_name)
                    meta = storage.save_upload(
                        upload,
                        skip_thumb=mode >= 1,
                        use_stream=mode >= 2,
                    )
                record["ok"] = True
                record["meta"] = meta
            except Exception as exc:  # noqa: BLE001 - Python 层异常都回传，native 崩溃则进程直接死
                record["ok"] = False
                record["error"] = f"{type(exc).__name__}: {exc}"
                logger.warning("隔离导入失败 %s：%s", display_name, exc)
            # 每处理完一个立刻落盘并同步，崩溃时已完成的成果不会丢
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()
            os.fsync(out.fileno())
    return 0


# ---------------------------------------------------------------- 主进程侧

def _worker_command(task_path: Path, result_path: Path) -> list[str]:
    """源码模式用当前解释器跑 app.py；打包模式直接重启自身 exe。"""
    if getattr(sys, "frozen", False):
        return [sys.executable, WORKER_FLAG, str(task_path), str(result_path)]
    app_py = Path(__file__).resolve().parent.parent / "app.py"
    return [sys.executable, str(app_py), WORKER_FLAG, str(task_path), str(result_path)]


def _run_worker(task_path: Path, result_path: Path, timeout: float) -> int:
    cmd = _worker_command(task_path, result_path)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    env = os.environ.copy()
    # PyInstaller onefile 下，worker 是「同一个 exe 再启动一次」。必须清掉父进程
    # 注入的运行时变量，否则 worker 会误以为自己还是子进程、复用父进程的解包目录，
    # 从而加载到不完整的 native DLL（PyMuPDF），表现就是每个 PDF 一打开就崩。
    # 清掉后 worker 会自己重新解包一份，慢一点但干净、正确。
    for key in list(env):
        if key.startswith("_PYI") or key in {"_MEIPASS", "_MEIPASS2"}:
            env.pop(key, None)
    env["FILE_PRINT_WORKER_UPLOAD_DIR"] = str(storage.UPLOAD_DIR)
    env["FILE_PRINT_WORKER_THUMB_DIR"] = str(storage.THUMB_DIR)
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            env=env,
        )
    except OSError as exc:
        _log().error("隔离导入无法启动解析进程：%s", exc)
        return -999
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        _log().warning("隔离导入解析进程超时，已终止")
        return -1


def _read_results(result_path: Path) -> dict[int, dict[str, Any]]:
    found: dict[int, dict[str, Any]] = {}
    if not result_path.is_file():
        return found
    try:
        with result_path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    found[int(record["index"])] = record
                except (ValueError, TypeError, KeyError):
                    continue
    except OSError:
        pass
    return found


def import_entries(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """在隔离子进程里解析一批文件，返回成功条目与失败清单。

    entries: [{"path": 源文件绝对路径, "display_name": 展示给用户的文件名}, ...]
    返回 {"metas": [成功的 meta], "failures": [{"display_name", "error"}],
          "crashes": 被 native 崩溃跳过的文件数}
    成功的 meta 会同步登记到主进程的 storage.ITEMS，前端拿到的结构与原来一致。
    """
    if not entries:
        return {"metas": [], "failures": [], "crashes": 0}

    work_dir = Path(tempfile.mkdtemp(prefix="fp-import-"))
    task_path = work_dir / "tasks.json"
    result_path = work_dir / "results.jsonl"
    collected: dict[int, dict[str, Any]] = {}
    failures: list[dict[str, str]] = []
    crashes = 0
    MAX_MODE = 2  # 0 正常 → 1 跳过缩略图 → 2 跳过缩略图+内存流打开
    # pending: index -> 任务；每项带 mode，崩溃后 mode+1 重新入队重试
    pending = {i: {"index": i, "mode": 0, **entry} for i, entry in enumerate(entries)}
    rounds = 0
    max_rounds = len(entries) * (MAX_MODE + 2) + 10

    try:
        while pending and rounds < max_rounds:
            rounds += 1
            batch = [pending[i] for i in sorted(pending)]
            task_path.write_text(
                json.dumps({"entries": batch}, ensure_ascii=False), encoding="utf-8"
            )
            result_path.write_text("", encoding="utf-8")

            timeout = max(600.0, len(batch) * 20.0)
            return_code = _run_worker(task_path, result_path, timeout)
            results = _read_results(result_path)

            # 本轮已出结果（成功或 Python 层失败）的任务，收敛掉
            for index in sorted(pending):
                record = results.get(index)
                if record is None:
                    continue
                collected[index] = record
                pending.pop(index, None)

            if return_code == 0:
                # 正常退出后理论上没有遗漏；万一有，明确报出来而不是静默
                for index in sorted(pending):
                    failures.append({
                        "display_name": str(pending[index].get("display_name", "")),
                        "error": "解析未完成",
                    })
                pending.clear()
                break

            # 非正常退出：worker 被某个文件带崩了。worker 顺序处理，
            # pending 里最小的未出结果 index 就是崩溃点。
            if not pending:
                break
            crash_index = min(pending)
            bad = pending.pop(crash_index)
            mode = int(bad.get("mode", 0))
            if mode < MAX_MODE:
                # 降级重试：跳过缩略图 / 改内存流打开，绕开 native 崩溃点
                retry = dict(bad)
                retry["mode"] = mode + 1
                pending[crash_index] = retry
                _log().warning(
                    "隔离导入：%s 在 mode=%d 崩溃，降级 mode=%d 重试",
                    bad.get("display_name", ""), mode, mode + 1,
                )
            else:
                # 三级都崩，确实无解，才标记跳过
                failures.append({
                    "display_name": str(bad.get("display_name", "")),
                    "error": CRASH_HINT,
                })
                crashes += 1
                _log().warning("隔离导入：%s %s", CRASH_HINT, bad.get("display_name", ""))
        # 防死循环兜底
        if pending:
            for index in sorted(pending):
                failures.append({
                    "display_name": str(pending[index].get("display_name", "")),
                    "error": CRASH_HINT,
                })
                crashes += 1
            pending.clear()
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    metas: list[dict[str, Any]] = []
    for index in sorted(collected):
        record = collected[index]
        if record.get("ok") and isinstance(record.get("meta"), dict):
            meta = record["meta"]
            try:
                storage.adopt_meta(meta)
                metas.append(meta)
            except Exception as exc:  # noqa: BLE001
                failures.append({
                    "display_name": str(meta.get("name", "")),
                    "error": f"登记导入结果失败：{exc}",
                })
        elif not record.get("ok"):
            failures.append({
                "display_name": str(record.get("display_name", "")),
                "error": str(record.get("error", "转换失败")),
            })

    return {"metas": metas, "failures": failures, "crashes": crashes}
