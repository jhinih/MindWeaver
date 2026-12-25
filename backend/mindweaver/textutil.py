"""网页文本清洗：统一解码 HTML 实体，避免界面出现 ``&#183;`` / ``&ensp;`` 乱码。

网页搜索源返回的标题与摘要常带 ``&#183;``（·）、``&#0183;``（·）、``&ensp;``、
``&nbsp;``、``&amp;`` 等实体；部分站点还会二次编码成 ``&amp;#183;``。
这些文本会经「网页搜索 → 参考链接 / 知识库收藏 → 巩固练习」一路进入界面，
所以统一在取数入口解码，并在知识库与练习出口做兜底，最多解码 3 轮。
"""
from __future__ import annotations

import re
from html import unescape
from typing import Any

_ENTITY = re.compile(r"&#?\w+;")
MAX_PASSES = 3


def decode_entities(text: Any, passes: int = MAX_PASSES) -> str:
    """反复解码命名/数字实体（含无分号的数字实体），直到没有实体或达到上限。"""
    s = str(text or "")
    for _ in range(max(1, passes)):
        if not _ENTITY.search(s):
            break
        d = unescape(s)
        if d == s:
            break
        s = d
    return s


def clean_obj(value: Any) -> Any:
    """递归清洗 dict/list 里的所有字符串，用于整份数据/整份接口返回兜底。"""
    if isinstance(value, str):
        return decode_entities(value)
    if isinstance(value, dict):
        return {k: clean_obj(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_obj(v) for v in value]
    return value
