"""实时外部检索：参考链接由「网页搜索 + 模型按候选编号挂接」产出。

复用 genai-mindmap ``knowledge/external.py`` 的取数范式与判据口径：
  * **网页搜索源**（V6，参考项目同类逻辑）：DeepSeek Web Search 工具 API
    (``deepseek``)、360 搜索 (``so360``)、必应中国 (``cn_bing``) 与 Bing 国际版
    (``bing``) 直接给出真实网页结果；再加五个免密钥学术/代码源
    （arXiv / OpenAlex / Crossref / GitHub / StackExchange），
    逐源诊断、失败永不抛、超时可配；Wikipedia/Wikidata/DDG 与百度/搜狗/知乎/
    CSDN 站内搜索在本机不可达或需验证码，故不列入；
  * **国内信源优先**（V7）：``DOMESTIC_SOURCES`` 排在 ``SOURCES`` 最前，
    每条命中按站点域名打 ``domestic`` / ``region``，排序时国内站点加
    ``DOMESTIC_BONUS``，返回里带国内条数与国内源清单；
  * ``DEFAULT_LIMIT = 8``：相关性门之后按词面重合度打分、去重、限额；
  * ``_relevant_hits`` 词面相关性门：中文词块头 3 字 / ≥3 字符英文整词 /
    两类放行（query 无可比词面、跨语言无交集），对应参考项目的
    ``EXTERNAL-RELEVANCE.md`` 与 ``EXTERNAL-SELECTION.md``；
  * 每条命中带 ``rank`` 与 ``kind``（web / academic）、网页结果额外带
    ``search_engine`` / ``site_name``，模型只能按 rank 引用，**不允许自己写 URL** ——
    这是「AI 实时生成参考链接」又不编造可核验数据的机制保证。

知识库是**另一套独立逻辑**：这里检索到的网页资料由用户选择性「转化为知识库」
（``KB.collect_hit``），知识库不会反过来给导图节点提供参考链接。
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Callable

from . import llm
from .textutil import decode_entities

DEFAULT_LIMIT = 8
DEFAULT_TIMEOUT = 7.0
USER_AGENT = "MindWeaver/2.0 (course project; external reference lookup)"

# 国内网页搜索源（服务/引擎在国内、中文结果为主）：排在候选池最前
DOMESTIC_SOURCES: tuple[str, ...] = ("so360", "cn_bing", "deepseek")
OVERSEAS_WEB_SOURCES: tuple[str, ...] = ("bing",)
WEB_SOURCES: tuple[str, ...] = DOMESTIC_SOURCES + OVERSEAS_WEB_SOURCES
ACADEMIC_SOURCES: tuple[str, ...] = ("arxiv", "openalex", "crossref", "github", "stackexchange")
SOURCES: tuple[str, ...] = WEB_SOURCES + ACADEMIC_SOURCES
SOURCE_LABELS = {
    "so360": "360 搜索", "cn_bing": "必应中国", "deepseek": "DeepSeek 网页搜索",
    "bing": "Bing 网页搜索",
    "arxiv": "arXiv 预印本", "openalex": "OpenAlex 学术库",
    "crossref": "Crossref 论文", "github": "GitHub 仓库",
    "stackexchange": "StackExchange 问答",
}
SOURCE_TYPES = {
    "so360": "web", "cn_bing": "web", "deepseek": "web", "bing": "web",
    "arxiv": "preprint", "openalex": "paper", "crossref": "paper",
    "github": "repo", "stackexchange": "qa",
}
SEARCH_ENGINES = {"so360": "360 搜索", "cn_bing": "必应中国（cn.bing.com）",
                  "deepseek": "DeepSeek Web Search", "bing": "Bing"}

# 国内信源优先：命中站点按域名判定，排序时加权（只影响先后，不影响相关性护栏）
DOMESTIC_BONUS = 3.0          # 国内站点加权上限
DOMESTIC_BONUS_RATE = 0.6      # 且不超过自身词面相关度的 60%，泛词中文页不能靠加权插队
_CN_TLD = (".cn", ".com.cn", ".net.cn", ".org.cn", ".gov.cn", ".edu.cn", ".ac.cn",
           ".中国", ".公司", ".网络")
_CN_HOST_HINTS = (
    "baidu", "zhihu", "csdn", "juejin", "cnblogs", "51cto", "segmentfault",
    "infoq.cn", "oschina", "gitee", "aliyun", "alibaba", "alipay", "taobao",
    "tencent", "qq.com", "weixin", "wechat", "huawei", "harmonyos",
    "bilibili", "toutiao", "bytedance", "douyin", "volcengine", "sina",
    "sohu", "163.com", "netease", "xiaomi", "meituan", "jd.com", "oppo",
    "vivo", "deepseek", "moonshot", "kimi.com", "qianwen", "yuanbao",
    "doubao", "zhipuai", "bigmodel", "qwen", "chatglm",
    "dashscope", "modelscope", "siliconflow", "baichuan", "minimax",
    "stepfun", "01.ai", "sensetime", "paddlepaddle", "openi", "kancloud",
    "runoob", "w3school", "so.com", "360doc", "360tres", "book118", "cnki",
    "wanfang", "cqvip", "mcpcn", "aibase", "qbitai", "jiqizhixin",
    "leiphone", "geekbang", "sspai", "cnblogs.com", "52pojie", "pediy",
)


def is_domestic(url: str) -> bool:
    """站点域名是否属于国内信源：.cn 类后缀或常见国内站点主机名。

    这是「信源国内优先」的判据，只用于排序加权与展示标签，不做任何过滤，
    也不放行编造的 URL —— 链接本身依旧只来自网页搜索返回的真实地址。
    """
    host = urllib.parse.urlparse(str(url or "")).netloc.lower().split(":")[0]
    if not host:
        return False
    if any(host.endswith(t) for t in _CN_TLD):
        return True
    return any(h in host for h in _CN_HOST_HINTS)

_CJK_RUN = re.compile(r"[\u4e00-\u9fff]{2,}")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9+#.\-]{2,}")
_TAG = re.compile(r"<[^>]+>")


def _get(url: str, timeout: float = DEFAULT_TIMEOUT, accept: str = "application/json") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _clean(text: Any, cap: int = 520) -> str:
    # 先去标签，再解码实体（避免 &lt; 被还原成尖括号后又当成标签删掉正文），
    # 最后把 &ensp;/&nbsp; 这类空白实体折叠成普通空格。
    s = _TAG.sub(" ", str(text or ""))
    s = decode_entities(s)
    return re.sub(r"\s+", " ", s).strip()[:cap]


def _hit(title: str, url: str, snippet: str, source: str,
         site_name: str = "") -> dict:
    web = source in WEB_SOURCES
    url = decode_entities(url).strip()
    domestic = is_domestic(url)
    d = {"title": _clean(title, 160), "url": url, "snippet": _clean(snippet),
         "source": source, "source_label": SOURCE_LABELS[source],
         "type": SOURCE_TYPES[source], "kind": "web" if web else "academic",
         "domestic": domestic, "region": "domestic" if domestic else "overseas"}
    if web:
        d["search_engine"] = SEARCH_ENGINES[source]
    if site_name:
        d["site_name"] = _clean(site_name, 60)
    return d


def _q(query: str) -> str:
    return urllib.parse.quote_plus(query[:120])


# ---------------- 网页搜索源（参考项目同款：网页结果作为节点挂载证据） ----------------

DEEPSEEK_SEARCH_PATH = "/v1/tools/search"


def _deepseek(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    """DeepSeek Web Search 工具 API：真实网页搜索，返回可直接打开的网页 URL。

    与 genai-mindmap ``external.py`` 里默认关的 ``deepseek`` web 源同一端点；
    这里用页面「模型服务」已配置的 Key 打开它，没配就由 ``_source_available`` 跳过。
    """
    cfg = llm.resolve()
    key = (cfg.api_key or "").strip()
    if not key:
        return []
    base = (cfg.base_url or "https://api.deepseek.com").rstrip("/")
    url = base + DEEPSEEK_SEARCH_PATH if not base.endswith("/v1") else base + "/tools/search"
    data = json.dumps({"query": query}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "User-Agent": USER_AGENT, "Accept": "application/json",
        "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read())
    out: list[dict] = []
    for it in (d.get("results") or [])[:per_source]:
        link = str(it.get("url") or "").strip()
        title = str(it.get("title") or it.get("site_name") or "").strip()
        if title and link.startswith("http"):
            out.append(_hit(title, decode_entities(link), str(it.get("summary") or ""),
                            "deepseek", str(it.get("site_name") or "")))
    return out


_BING_ALGO = re.compile(r'<li class="b_algo".*?</li>', re.S)
_BING_TITLE = re.compile(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_BING_SNIPPET = re.compile(r'<p[^>]*>(.*?)</p>', re.S)


def _bing_page(host: str, query: str, timeout: float) -> str:
    url = f"https://{host}/search?q=" + _q(query) + "&setlang=zh-CN"
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MindWeaver/2.0",
        "Accept": "text/html", "Accept-Language": "zh-CN,zh;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def _parse_bing(page: str, per_source: int, source: str) -> list[dict]:
    """解析必应自然结果块，只取真实外部网页链接（跳过 ck/ 重定向）。"""
    out: list[dict] = []
    for block in _BING_ALGO.findall(page):
        m = _BING_TITLE.search(block)
        if not m:
            continue
        link = decode_entities(m.group(1))
        if not link.startswith("http") or "bing.com/ck/" in link or "go.microsoft.com" in link:
            continue
        title = _clean(_TAG.sub(" ", m.group(2)))
        s = _BING_SNIPPET.search(block)
        snippet = _clean(_TAG.sub(" ", s.group(1))) if s else ""
        if title:
            out.append(_hit(title, link, snippet, source,
                            urllib.parse.urlparse(link).netloc))
            if len(out) >= per_source:
                break
    return out


def _focus_queries(query: str) -> list[str]:
    """国内定向检索式（cn.bing.com 对中文技术词起首/短式查询更准）。

    ``AI Agent 框架与 MCP 协议`` → ``协议 Agent MCP`` / ``MCP 协议``：
    实测能稳定拿到 7–9 条国内中文资料，且都能通过原主题的词面相关性门。
    不是改写主题，只是给国内引擎一个更容易命中中文站点的检索式，判据仍用原 query。
    """
    phrases = [p.rstrip("与和及的") for p in _phrase_terms(query)]
    words = [w for w in _WORD.findall(query) if len(w) >= 3][:2]
    cn = phrases[-1] if phrases else ""
    if not cn or not words:
        return []
    return [" ".join([cn, *words])[:120], f"{words[-1]} {cn}"[:120]]


def _focus_query(query: str) -> str:
    qs = _focus_queries(query)
    return qs[0] if qs else ""


def _cn_bing(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    """必应中国（cn.bing.com）：中文结果、国内站点占比高，国内信源的主力之一。

    长主题直搜偶尔退化成泛 AI 导航页，此时补一次「中文核心词前置」的定向检索，
    把国内中文站点拉回候选池；两次结果按 URL 合并、仍交给统一相关性门判定。
    """
    hits = _parse_bing(_bing_page("cn.bing.com", query, timeout), per_source, "cn_bing")
    def domestic_relevant() -> int:
        return sum(1 for h in hits if h["domestic"] and relevant_hits(query, [h]))

    # 360 偶发反爬、长主题直搜偶尔退化成泛 AI 导航页时，用中文术语定向式补足。
    for fq in _focus_queries(query):
        if domestic_relevant() >= 3 or fq == query:
            break
        try:
            more = _parse_bing(_bing_page("cn.bing.com", fq, timeout),
                               per_source, "cn_bing")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
            continue
        # 定向检索词里含「协议」这类泛词，容易带回百度百科的合同模板页；
        # 只收词面证据 ≥3 的结果，国内优先不能以牺牲相关性为代价。
        more = [h for h in more if score_hit(h, query) >= 3.0]
        seen = {h["url"] for h in hits}
        hits.extend(h for h in more if h["url"] not in seen)
    return hits


def _bing(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    """Bing 国际版：境外网页补充源，排在国内源之后。"""
    return _parse_bing(_bing_page("www.bing.com", query, timeout), per_source, "bing")


_SO_BLOCK = re.compile(r'<li class="res-list.*?</li>', re.S)
_SO_TITLE = re.compile(r'<h3[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*?data-mdurl="([^"]+)"[^>]*>(.*?)</a>', re.S)
_SO_DESC = re.compile(r'<p[^>]*>(.*?)</p>', re.S)


def _parse_so(page: str, per_source: int) -> list[dict]:
    """解析 360 结果块：只认 data-mdurl 原始地址，跳过 so.com/link 加密跳转。"""
    out: list[dict] = []
    for block in _SO_BLOCK.findall(page):
        m = _SO_TITLE.search(block)
        if not m:
            continue
        link = decode_entities(m.group(2))
        if not link.startswith("http"):
            continue
        title = _clean(_TAG.sub(" ", m.group(3)))
        s = _SO_DESC.search(block)
        snippet = _clean(_TAG.sub(" ", s.group(1))) if s else ""
        if title:
            out.append(_hit(title, link, snippet, "so360",
                            urllib.parse.urlparse(link).netloc))
            if len(out) >= per_source:
                break
    return out


def _so360(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    """360 搜索：用结果块里的 data-mdurl 取原始网页地址（国内信源的主力）。

    360 的 href 是 ``so.com/link?m=`` 加密跳转，``data-mdurl`` 才是真实原文 URL；
    只认这个字段，绝不把跳转链接或展示域名当成可核验的参考链接。
    桌面版偶发 403 反爬（qcaptcha），自动回落到移动版 m.so.com 再取一次，
    两次同结构解析，不编造任何链接。
    """
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0.0.0 Safari/537.36"),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9", "Referer": "https://www.so.com/"}
    endpoints = ("https://www.so.com/s?q=", "https://m.so.com/s?q=")
    for base in endpoints:
        try:
            req = urllib.request.Request(base + _q(query), headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                page = r.read().decode("utf-8", "ignore")
            out = _parse_so(page, per_source)
            if out:
                return out
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
            continue
    return []


# ---------------- 五个免密钥学术 / 代码检索源 ----------------

def _arxiv(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    url = ("https://export.arxiv.org/api/query?search_query=all:" + _q(query)
           + f"&start=0&max_results={per_source}")
    root = ET.fromstring(_get(url, timeout, "application/atom+xml"))
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in root.findall("a:entry", ns)[:per_source]:
        title = e.findtext("a:title", "", ns)
        link = e.findtext("a:id", "", ns)
        summary = e.findtext("a:summary", "", ns)
        if title and link.startswith("http"):
            out.append(_hit(title, link, summary, "arxiv"))
    return out


def _openalex(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    url = f"https://api.openalex.org/works?search={_q(query)}&per-page={per_source}"
    d = json.loads(_get(url, timeout))
    out = []
    for w in d.get("results", [])[:per_source]:
        title = w.get("display_name") or w.get("title")
        link = w.get("doi") or w.get("id") or ""
        inv = w.get("abstract_inverted_index") or {}
        words: list[tuple[int, str]] = []
        for term, positions in inv.items():
            for pos in positions[:6]:
                words.append((pos, term))
        abstract = " ".join(t for _, t in sorted(words)[:120]) if words else ""
        if title and link.startswith("http"):
            out.append(_hit(title, link, abstract, "openalex"))
    return out


def _crossref(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    url = (f"https://api.crossref.org/works?query.bibliographic={_q(query)}"
           f"&rows={per_source}&select=DOI,title,abstract,URL,type")
    d = json.loads(_get(url, timeout))
    out = []
    for w in (d.get("message") or {}).get("items", [])[:per_source]:
        title = (w.get("title") or [""])[0]
        link = w.get("URL") or ("https://doi.org/" + w["DOI"] if w.get("DOI") else "")
        if title and link.startswith("http"):
            out.append(_hit(title, link, w.get("abstract", ""), "crossref"))
    return out


def _github(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    url = f"https://api.github.com/search/repositories?q={_q(query)}&sort=stars&per_page={per_source}"
    d = json.loads(_get(url, timeout))
    out = []
    for r in d.get("items", [])[:per_source]:
        link = r.get("html_url") or ""
        title = r.get("full_name") or r.get("name") or ""
        if title and link.startswith("http"):
            out.append(_hit(title, link, r.get("description", ""), "github"))
    return out


def _stackexchange(query: str, per_source: int, timeout: float = DEFAULT_TIMEOUT) -> list[dict]:
    url = ("https://api.stackexchange.com/2.3/search/advanced?order=desc&sort=relevance"
           f"&q={_q(query)}&site=stackoverflow&pagesize={per_source}&filter=withbody")
    d = json.loads(_get(url, timeout))
    out = []
    for it in d.get("items", [])[:per_source]:
        link = it.get("link") or ""
        title = it.get("title") or ""
        if title and link.startswith("http"):
            out.append(_hit(title, link, it.get("body", ""), "stackexchange"))
    return out


_FETCHERS: dict[str, Callable[..., list[dict]]] = {
    "so360": _so360, "cn_bing": _cn_bing, "deepseek": _deepseek, "bing": _bing,
    "arxiv": _arxiv, "openalex": _openalex, "crossref": _crossref,
    "github": _github, "stackexchange": _stackexchange,
}


# ---------------- 词面相关性门与打分（复用参考项目口径） ----------------

def _phrase_terms(query: str) -> list[str]:
    """连续 CJK 段的头 3 字：'碳中和技术路径' → '碳中和'，允许限定语换说法。"""
    return [m.group()[:3] for m in _CJK_RUN.finditer(query)]


def _word_terms(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text) if len(w) >= 3}


def _cjk(text: str) -> bool:
    return bool(_CJK_RUN.search(text))


def relevant_hits(query: str, hits: list[dict]) -> list[dict]:
    """参考项目 _relevant_hits：中文词块 / 英文整词 / 跨语言与无判据时放行。"""
    phrases, words = _phrase_terms(query), _word_terms(query)
    if not phrases and not words:
        return list(hits)
    query_cjk = _cjk(query)
    kept = []
    for h in hits:
        blob = h["title"] + " " + h["snippet"][:300]
        if any(p in blob for p in phrases) or words & _word_terms(blob):
            kept.append(h)
        elif _cjk(blob) != query_cjk:
            kept.append(h)          # 书写系统无交集，判据弃权
    return kept


def score_hit(hit: dict, query: str) -> float:
    title, blob = hit["title"].lower(), (hit["title"] + " " + hit["snippet"][:300]).lower()
    s = 0.0
    for p in _phrase_terms(query):
        if p in title:
            s += 2.0
        elif p in blob:
            s += 1.0
    for w in _word_terms(query):
        if re.search(r"\b" + re.escape(w) + r"\b", title):
            s += 1.5
        elif re.search(r"\b" + re.escape(w) + r"\b", blob):
            s += 0.7
    return round(s, 3)


def domestic_bonus(hit: dict, query: str) -> float:
    """国内信源加权：与自身词面相关度挂钩，封顶 DOMESTIC_BONUS。

    只给「确实和主题有词面关系」的国内站点让位；标题里只蹭到一个泛词
    （如「协议」的百度百科/合同模板）加成极小，不会盖过强相关的资料。
    """
    if not hit.get("domestic"):
        return 0.0
    return round(min(DOMESTIC_BONUS, score_hit(hit, query) * DOMESTIC_BONUS_RATE), 3)


def _title_grams(title: str) -> set[str]:
    t = re.sub(r"\s+", "", title.lower())
    return {t[i:i + 2] for i in range(max(0, len(t) - 1))}


def _dedup(hits: list[dict]) -> list[dict]:
    """URL 归一 + 近似标题去重（MMR 的轻量替代，避免同一篇占满 8 个名额）。"""
    seen_url: set[str] = set()
    grams: list[set[str]] = []
    out = []
    for h in hits:
        key = h["url"].rstrip("/").lower()
        if key in seen_url:
            continue
        g = _title_grams(h["title"])
        if any(len(g & x) / max(1, len(g | x)) > 0.82 for x in grams):
            continue
        seen_url.add(key)
        grams.append(g)
        out.append(h)
    return out


def _source_available(name: str, query: str) -> bool:
    """按查询词/密钥裁掉这次不可能给出有效资料的源（参考项目 _source_available）。

    中文主题打 GitHub 仓库搜索只会拿到含英文词根的无关仓库，随后又会被跨语言
    放行放进候选池；没有 ≥3 字符英文术语时干脆不发这次请求，并在诊断里记 skipped。
    DeepSeek 网页搜索要页面配置的 Key，没配就明说，不拿 401 当失败刷屏。
    """
    if name == "github" and not _word_terms(query):
        return False
    if name == "deepseek" and not (llm.resolve().api_key or "").strip():
        return False
    return True


def search(query: str, limit: int = DEFAULT_LIMIT, sources: list[str] | None = None,
           per_source: int = 8, timeout: float = DEFAULT_TIMEOUT,
           on_source: Callable[[str, str, int], None] | None = None) -> dict:
    """实时检索一次，返回候选（带 rank）与逐源诊断；失败永不抛。"""
    query = str(query or "").strip()
    limit = max(1, min(int(limit or DEFAULT_LIMIT), 40))
    names = [s for s in (sources or SOURCES) if s in _FETCHERS]
    diagnostics: list[dict] = []
    raw: list[dict] = []

    def fetch(name: str) -> tuple[str, list[dict], dict]:
        t0 = time.time()
        if not _source_available(name, query):
            why = ("未配置网页搜索密钥（模型服务里填 DeepSeek Key 后可用）"
                   if name == "deepseek" else "查询词不适用该源")
            return name, [], {"source": name, "label": SOURCE_LABELS[name],
                              "status": "skipped", "count": 0,
                              "elapsed": 0.0, "error": why}
        # arXiv 的 Atom 端点偶发长尾超时，单独收紧，别拖住整轮
        per = timeout if name != "arxiv" else min(timeout, 5.5)
        # 国内信源优先也体现在取数量上：国内网页源一次多拿一倍的候选，
        # 让「过相关性门之后还有多少国内资料可挂」不被单源 8 条卡住。
        cap = min(20, per_source * 2) if name in DOMESTIC_SOURCES else per_source
        try:
            got = _FETCHERS[name](query, cap, per)
            status, err = ("ok" if got else "empty"), ""
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
                OSError, ValueError, KeyError, ET.ParseError) as exc:
            got, status, err = [], "error", str(exc)[:120]
        diag = {"source": name, "label": SOURCE_LABELS[name], "status": status,
                "count": len(got), "elapsed": round(time.time() - t0, 2), "error": err}
        return name, got, diag

    if query:
        # 多源并发：总耗时取决于最慢的一源，而不是各源之和
        with ThreadPoolExecutor(max_workers=len(names) or 1) as pool:
            for name, got, diag in pool.map(fetch, names):
                diagnostics.append(diag)
                raw.extend(got)
                if on_source:
                    on_source(name, diag["status"], len(got))
    gated = relevant_hits(query, raw) if raw else []
    # 国内信源优先：词面相关度相同/接近时，国内站点排在境外站点之前；
    # 只改排序加权，不改相关性门，也不放宽任何候选资格。
    ranked = sorted(gated, key=lambda h: -(score_hit(h, query) + domestic_bonus(h, query)))
    hits = _dedup(ranked)[:limit]
    for i, h in enumerate(hits, 1):
        h["rank"] = i
        h["score"] = score_hit(h, query)
    domestic_count = sum(1 for h in hits if h.get("domestic"))
    return {"query": query, "hits": hits, "diagnostics": diagnostics,
            "limit": limit, "candidates_raw": len(raw), "after_gate": len(gated),
            "returned": len(hits), "sources": names,
            "domestic_priority": True, "domestic_sources": list(DOMESTIC_SOURCES),
            "domestic_count": domestic_count,
            "domestic_raw": sum(1 for h in raw if h.get("domestic")),
            "domestic_ratio": round(domestic_count / len(hits), 3) if hits else 0.0}
