"""层次结构抽取：标题层级识别、关键短语打分、节点树构建。"""
from __future__ import annotations

import math
import re
from collections import Counter

from .models import Block, Node

STOP = set("的了和与及或在是为对从把被这那其之以及一个可以进行使用通过由于并且"
           "但是如果因此然后其中主要分别例如如下上述关于具有能够需要")
TOKEN = re.compile(r"[\u4e00-\u9fff]{1,4}|[A-Za-z][A-Za-z0-9_-]*|\d+(?:\.\d+)?")
SENT_SPLIT = re.compile(r"[。；;！!？?\n]")
URL_RE = re.compile(r"https?://[^\s)）\]】>、，,;；\"'<>]+")


def extract_refs(text: str) -> list[dict]:
    """从资料中抽取真实参考链接，作为可核验的节点引用（genai-mindmap 的 source_refs 思路）。"""
    refs: list[dict] = []
    seen: set[str] = set()
    for line in (text or "").splitlines():
        for m in URL_RE.finditer(line):
            url = m.group(0).rstrip(".,;。/")
            if url in seen:
                continue
            seen.add(url)
            prefix = line[:m.start()].strip(" 　-—*#>|·•:：")
            prefix = re.sub(r"^参考链接[:：]?\s*", "", prefix).strip()
            title = prefix[-46:] if prefix else url.split("//")[-1].split("/")[0]
            typ = "repo" if "github.com" in url else "paper" if "arxiv.org" in url else "doc"
            refs.append({"title": title or url, "url": url, "type": typ})
    return refs


def _propagate_refs(node: Node, inherited: list[dict] | None = None) -> None:
    """让同一章节下的要点节点继承该章节的参考链接，引用角标可逐节点查看。"""
    cur = node.refs or list(inherited or [])
    node.refs = list(cur)
    for c in node.children:
        _propagate_refs(c, cur)


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text) if t not in STOP]


def _clean_label(s: str, max_len: int = 26) -> str:
    s = re.sub(r"\s+", " ", s).strip(" 　:：,，.。;；-—*#>|")
    return s[:max_len] if len(s) > max_len else s


def key_phrase(text: str, max_len: int = 26) -> str:
    """句子级 TF-IDF 打分，取信息量最高的一句作为节点标签。"""
    sents = [s.strip() for s in SENT_SPLIT.split(text) if s.strip()]
    if not sents:
        return _clean_label(text, max_len)
    toks = [tokenize(s) for s in sents]
    n = len(toks)
    df: Counter = Counter()
    for ts in toks:
        df.update(set(ts))
    idf = {t: math.log((n + 1) / (df[t] + 1)) + 1 for t in df}
    scores: list[float] = []
    for ts in toks:
        if not ts:
            scores.append(0.0)
            continue
        tf = Counter(ts)
        scores.append(sum((1 + math.log(c)) * idf.get(t, 1) for t, c in tf.items())
                      / math.sqrt(len(ts)))
    return _clean_label(sents[max(range(n), key=lambda i: scores[i])], max_len)


def font_levels(blocks: list[Block]) -> dict[float, int]:
    """PDF 无标题样式时，用字号相对分档推断层级。"""
    sizes = sorted({b.font_size for b in blocks if b.font_size})
    if not sizes:
        return {}
    hi, med = sizes[-1], sizes[len(sizes) // 2]
    return {round(s, 1): (1 if s >= hi * 0.98 else 2 if s >= med * 1.12 else 0)
            for s in sizes}


def infer_level(block: Block, levels: dict[float, int]) -> int:
    if block.kind == "heading":
        return max(1, min(block.level, 6))
    if block.kind == "paragraph" and block.font_size and levels:
        return levels.get(round(block.font_size, 1), 0)
    return 0


def build_tree(blocks: list[Block], strategy: str = "rule") -> Node:
    """按标题层级栈构建节点树；段落/列表归为上一节点的要点。

    strategy='rule' 走规则与句法兜底；'model' 保留可选抽取适配层接口，
    当前实现仍用规则结果，保证离线可复现。
    """
    root = Node("root", "中心主题", 0)
    stack: list[tuple[int, Node]] = [(0, root)]
    counter = [0]
    levels = font_levels(blocks)

    def nid() -> str:
        counter[0] += 1
        return f"n{counter[0]}"

    for b in blocks:
        refs = extract_refs(b.text)
        if refs:
            target = stack[-1][1]
            seen = {r["url"] for r in target.refs}
            for r in refs:
                if r["url"] not in seen:
                    target.refs.append(r)
                    seen.add(r["url"])
            continue
        lvl = infer_level(b, levels)
        label = key_phrase(b.text)
        if not label:
            continue
        if lvl > 0:
            while len(stack) > 1 and stack[-1][0] >= lvl:
                stack.pop()
            node = Node(nid(), label, lvl, source_ref=b.source_ref())
            stack[-1][1].children.append(node)
            stack.append((lvl, node))
        else:
            parent = stack[-1][1]
            parent.children.append(Node(nid(), label, parent.level + 1,
                                        source_ref=b.source_ref()))
    _propagate_refs(root)
    return root
