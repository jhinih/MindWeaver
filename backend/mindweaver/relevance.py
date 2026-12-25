"""参考资料相关性判据（V5）：只让「与节点真的相关」的资料挂上去。

之前的问题是覆盖率兜底从全池里拿最高分硬凑，中文节点 ↔ 英文论文之间没有
词面交集，导致大量「一点关系也没有」的链接摊到无关节点上；知识点库自带的
静态文献也会因为一次宽松的知识点匹配整包挂进节点。

这里统一给出一套可解释的判据，供 links.py（实时挂接）与 pipeline.py
（知识库静态链接）共用，并被写进每条引用的 ``relevance`` / ``match`` 元数据，
界面上能看到「凭什么说它相关」：

  * 词面证据：中文词块 / 英文整词与节点标签、所属分支重合；
  * 跨语言术语证据：骨架给的英文检索词、节点专属英文检索词命中资料标题/摘要；
  * 归属证据：分支定向资料只能落本分支，节点定向资料只能落该节点；
  * 中心主题：总览型资料挂 root 时单独加权。

任何挂接都必须至少有一条证据且达到对应门槛，宁可少挂也不凑数。
"""
from __future__ import annotations

import re

from . import external

_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_-]{2,}")
_CJK = re.compile(r"[\u4e00-\u9fff]{2,}")

# 学术检索里到处都是的泛词：命中它们不构成「与本节点相关」的证据
STOP = {
    "the", "and", "for", "with", "from", "that", "this", "are", "was", "were",
    "using", "based", "study", "survey", "overview", "review", "approach",
    "analysis", "method", "methods", "model", "models", "system", "systems",
    "towards", "toward", "via", "its", "their", "our", "new", "novel", "paper",
    "learning", "data", "based", "framework", "research", "application",
    "applications", "intelligent", "artificial", "http", "https", "www",
    "com", "org", "arxiv", "abs", "pdf", "doi",
}


def blob(h: dict) -> str:
    """资料可判据文本（静态链接只有 title，实时候选还有 snippet）。"""
    return str(h.get("title") or "") + " " + str(h.get("snippet") or "")[:300]


def terms(*texts: str) -> set[str]:
    """从检索词/知识点技术词里抽可用于跨语言判据的实词。"""
    out: set[str] = set()
    for text in texts:
        for w in _WORD.findall(str(text or "")):
            w = w.lower().strip("-_")
            if len(w) >= 3 and w not in STOP:
                out.add(w)
    return out


def term_hit(text: str, bank: set[str]) -> str:
    """返回命中资料的最长术语（用作可展示的匹配依据），没有则空串。"""
    low = str(text or "").lower()
    found = [t for t in bank if re.search(r"\b" + re.escape(t) + r"\b", low)]
    return max(found, key=len) if found else ""


def cjk_phrases(text: str) -> set[str]:
    return set(_CJK.findall(str(text or "")))


def literal(h: dict, query: str) -> float:
    """包一层 external.score_hit，容忍静态链接缺 snippet。"""
    return external.score_hit(
        {"title": str(h.get("title") or ""), "snippet": str(h.get("snippet") or "")},
        str(query or ""))


def build_bank(branch_queries: dict[str, str] | None = None,
               model_queries: list[str] | None = None,
               queries: list[str] | None = None,
               extra: dict[str, str] | None = None) -> dict[str, set[str]]:
    """按分支归类的英文术语表：``{"": 主题级术语, "分支名": 该分支专属术语}``。"""
    bank: dict[str, set[str]] = {"": set()}
    for q in (queries or []) + (model_queries or []):
        bank[""] |= terms(q)
    for b, q in (branch_queries or {}).items():
        bank.setdefault(str(b), set()).update(terms(q))
    for b, q in (extra or {}).items():
        bank.setdefault(str(b), set()).update(terms(q))
    return bank


def judge(h: dict, node_label: str, branch: str = "", topic: str = "",
          bank: dict[str, set[str]] | None = None,
          node_term: str = "", node_id: str = "", is_root: bool = False) -> tuple[float, str]:
    """给 (资料, 节点) 打相关度并给出可展示的匹配依据；0 分 = 无任何证据，禁止挂接。"""
    hb = str(h.get("branch") or "")
    if hb and hb != branch and not is_root:
        return 0.0, ""                      # 分支定向资料绝不落到别的分支
    # root 是整张图的中心主题：各分支资料可以挂，但必须另有词面/术语证据，
    # 不能只凭「属于某个分支」就挂上去。
    hid = str(h.get("node_id") or "")
    if hid and node_id and hid != node_id and not (hb and hb == branch):
        return 0.0, ""                      # 节点定向资料只落该节点或同一分支的相关节点
    bank = bank or {"": set()}
    text = blob(h)
    score = 0.0
    why: list[str] = []
    strong = False                         # 归属类证据不能单独构成「相关」

    s = literal(h, node_label)
    if s > 0:
        score += s
        why.append("节点词面")
        strong = True
    if branch:
        sb = literal(h, branch)
        if sb > 0:
            score += sb * 0.5
            why.append("分支词面")
            strong = True
    if node_term:
        t = term_hit(text, terms(node_term))
        if t:
            score += 1.6
            why.append("节点术语 " + t)
            strong = True
    global_terms = set(bank.get("", set()))
    for b in (branch, ""):
        global_terms |= set(bank.get(b, set()))
    t = term_hit(text, global_terms - terms(node_term))
    if t:
        score += 1.1
        why.append("主题术语 " + t)
        strong = True
    if hb and hb == branch:
        score += 1.0
        why.append("分支定向")
    if hid and hid == node_id:
        score += 2.0
        why.append("节点定向检索")
        strong = True
    elif hid and hb and hb == branch:
        score += 0.5                       # 同分支复用不算独立证据，仍需词面/术语支持
        why.append("同分支定向资料")
    if is_root and not hb:
        score += 0.8
        why.append("中心主题总览")
    # 中文节点 ↔ 中文资料时，短语重合是最硬的证据；英文资料不受此约束
    cjk = cjk_phrases(node_label) & cjk_phrases(text)
    if cjk:
        score += 0.6
        why.append("中文词块")
        strong = True
    if not strong:                          # 只凭「属于这条分支」不算相关
        return 0.0, ""
    return round(score, 3), "、".join(why)


def static_judge(ref: dict, node_label: str, knowledge_name: str,
                 key_tech: list[str] | None = None,
                 bank: dict[str, set[str]] | None = None) -> tuple[float, str]:
    """知识点库自带的静态文献：必须与该知识点/节点的术语或词面真的重合。"""
    text = blob(ref)
    s = literal(ref, node_label + " " + knowledge_name)
    why: list[str] = []
    if s > 0:
        why.append("节点/知识点词面")
    kt = terms(" ".join(key_tech or []), knowledge_name)
    global_terms = set((bank or {"": set()}).get("", set()))
    t = term_hit(text, kt | global_terms)
    if t:
        s += 1.4
        why.append("知识点术语 " + t)
    cjk = cjk_phrases(node_label + knowledge_name) & cjk_phrases(text)
    if cjk:
        s += 0.6
        why.append("中文词块")
    return (round(s, 3), "、".join(why)) if why else (0.0, "")
