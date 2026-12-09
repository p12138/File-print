"""按文件名做自然排序。

Windows 上用 `StrCmpLogicalW`（资源管理器同款规则）：中文按拼音、数字按数值、
大小写不敏感，最符合用户直觉；其他平台退回纯算法的自然排序。
"""

from __future__ import annotations

import ctypes
import functools
import re
import sys
from typing import Any, Callable

_DIGITS = re.compile(r"(\d+)")


def _load_native_compare() -> Callable[[str, str], int] | None:
    if sys.platform != "win32":
        return None
    try:
        compare = ctypes.windll.shlwapi.StrCmpLogicalW
        compare.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        compare.restype = int
        return compare
    except (AttributeError, OSError):
        return None


_NATIVE_COMPARE = _load_native_compare()


def natural_key(name: Any) -> tuple:
    """纯算法排序键：数字段按数值比较，作为没有系统排序时的兜底。"""

    text = str(name or "").strip().casefold()
    if not text:
        return ((0, 0, ""),)
    parts: list[tuple[int, int, str]] = []
    for chunk in _DIGITS.split(text):
        if not chunk:
            continue
        if chunk.isdigit():
            parts.append((1, int(chunk), ""))
        else:
            parts.append((0, 0, chunk))
    return tuple(parts)


def compare_names(left: Any, right: Any) -> int:
    """比较两个文件名，返回 -1 / 0 / 1。"""

    first = str(left or "")
    second = str(right or "")
    if _NATIVE_COMPARE is not None:
        try:
            result = int(_NATIVE_COMPARE(first, second))
            return -1 if result < 0 else (1 if result > 0 else 0)
        except (OSError, ValueError):
            pass
    key_first = natural_key(first)
    key_second = natural_key(second)
    if key_first < key_second:
        return -1
    if key_first > key_second:
        return 1
    return 0


def sort_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按 name 字段排序，返回新列表（不改动入参）。"""

    return sorted(
        items,
        key=functools.cmp_to_key(
            lambda left, right: compare_names(left.get("name", ""), right.get("name", ""))
        ),
    )


def sort_pairs(pairs: list[tuple[str, Any]]) -> list[tuple[str, Any]]:
    """按二元组第一个元素（文件名）排序，返回新列表。"""

    return sorted(
        pairs,
        key=functools.cmp_to_key(lambda left, right: compare_names(left[0], right[0])),
    )
