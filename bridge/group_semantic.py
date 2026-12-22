"""Opt-in, offline topic recommendations. No model services or dispatch side effects."""
from collections import Counter
import hashlib
import math
import re
import time
import unicodedata

from . import access, execution

# Public category IDs and their bilingual example phrases. Fit the tiny nearest
# centroid model once on bundled data, never on people's messages or attachments.
TOPICS = {
    "ui": "界面与交互", "backend": "后端与数据", "test": "测试与验收",
    "release": "构建与发布", "docs": "文档与文案", "design": "视觉设计",
}
_EXAMPLES = {
    "ui": "弹窗按钮歪了 输入框太挤 页面布局 前端组件 点击交互 界面侧栏 导航菜单 对话框遮挡 "
          "滚动条 表单下拉框 控件排版 手机适配 界面间距 ui frontend css layout button modal dropdown sidebar",
    "backend": "后端服务 接口超时 数据库查询 权限校验 会话鉴权 服务端路由 访问控制 登录失败 数据表索引 "
               "并发事务 消息队列 数据缓存 接口响应 api sql sqlite backend server database authentication endpoint",
    "test": "测试用例 复现步骤 验收标准 回归测试 单元测试 冒烟验证 集成测试 测试覆盖率 自动化测试 "
            "测试失败 regression pytest unittest tests testing smoke coverage reproduce",
    "release": "发布版本 安装包打包 便携版构建 签名证书 升级清单 发版流程 构建流水线 安装程序 "
               "版本更新 打包脚本 release build installer packaging deployment dmg msix",
    "docs": "使用说明 帮助文档 接口文档 用户手册 新手教程 宣传文案 改写措辞 错别字 翻译润色 "
            "操作指南 安装说明 readme documentation tutorial copywriting wording translation",
    "design": "视觉设计 配色方案 字体颜色 图标设计 品牌标志 插画设计 色彩对比 海报风格 "
              "深色主题 字号太小 设计稿 logo typography palette illustration icons branding",
}


def _features(text):
    # Character bigrams don't need a Chinese segmenter. Keep ASCII word
    # boundaries so e.g. 'ui' doesn't match 'build'.
    for part in re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]+", unicodedata.normalize("NFKC", text).casefold()):
        if part.isascii():
            yield part
        else:
            for i in range(len(part) - 1):
                yield part[i:i+2]


_TERMS = {k: Counter(_features(v)) for k, v in _EXAMPLES.items()}
_DF = Counter(word for words in _TERMS.values() for word in words)
_IDF = {word: 1 + math.log(len(TOPICS) / freq) for word, freq in _DF.items()}


def _vector(words):
    values = {word: (1 + math.log(count)) * _IDF[word] for word, count in words.items() if word in _IDF}
    norm = math.sqrt(sum(v*v for v in values.values()))
    return {word: v / norm for word, v in values.items()}


_CENTERS = {k: _vector(v) for k, v in _TERMS.items()}
_COLLECTIVE = re.compile(r"大家|各位|你们|全体|所有人|分别|每人|各自|一起|独立|全员|讨论一下|\b(everyone|both|all)\b", re.I)


def classify(text):
    """Cosine similarity with conservative abstention. Scores are not probabilities."""
    query = _vector(Counter(_features(text)))
    exclusive = {topic for topic, words in _TERMS.items()
                 if any(_DF[term] == 1 and term in words for term in query)}
    if len(exclusive) > 1:
        return "", "mixed"
    scores = sorted(((sum(value * center.get(term, 0) for term, value in query.items()), topic)
                     for topic, center in _CENTERS.items()), reverse=True)
    (top, topic), (runner_up, _) = scores[:2]
    # A lone shared term or a multi-topic request shouldn't break a tie by
    # the size of a category's vocabulary.
    if top < 0.12:
        return "", "unclear"
    if runner_up >= 0.10 or top - runner_up < 0.07:
        return "", "mixed"
    return topic, "match"


def _profile(room):
    return room.meta.get("semantic_routing", {"mode": "off", "owners": {}, "revision": 0})


def configure(room, data):
    mode = data.get("mode")
    owners = data.get("owners", {})
    if mode not in ("off", "shadow", "suggest") or not isinstance(owners, dict):
        raise ValueError("请选择关闭、仅对比或发送前建议")
    if mode != "off" and not owners:
        raise ValueError("请至少指定一个话题的负责成员")
    for topic, ai in owners.items():
        if (topic not in TOPICS or not isinstance(ai, str) or ai not in room.ais or access.human(ai)
                or execution.binding(room, ai)["endpoint"] == "member"):
            raise ValueError("请选择房间中的本机成员和有效话题")
    previous = _profile(room)
    revision = data.get("revision", previous["revision"])
    if type(revision) is not int or revision != previous["revision"]:
        raise ValueError("话题分工已改变，请刷新后再设置")
    if mode == previous["mode"] and owners == previous["owners"]:
        return
    room.meta["semantic_routing"] = {
        "mode": mode, "owners": {} if mode == "off" else owners, "revision": previous["revision"] + 1,
    }
    room.state.pop("semantic_cache", None)
    try:
        room.save_meta()
    except OSError:
        room.meta["semantic_routing"] = previous
        raise


def remove_owner(meta, pid):
    """Prune both live and archived rooms before a contact ID can be reused."""
    profile = meta.get("semantic_routing")
    if not profile or pid not in profile["owners"].values():
        return
    owners = {topic: ai for topic, ai in profile["owners"].items() if ai != pid}
    meta["semantic_routing"] = {"mode": profile["mode"] if owners else "off",
                                "owners": owners, "revision": profile["revision"] + 1}


def view(room):
    profile = _profile(room)
    plans = room.meta.get("dispatch_plans", {}) if profile["mode"] != "off" else {}
    rows = [p["semantic"] for key, p in plans.items()
            if "semantic" in p and int(key) not in room.recalled
            and p["semantic"]["revision"] == profile["revision"]]
    stats = {"evaluated": len(rows), "suggested": sum(r["reason"] == "match" for r in rows),
             "manual": sum("agrees" in r for r in rows), "agreed": sum(r.get("agrees", False) for r in rows),
             "mean_us": sum(r["local_us"] for r in rows) // len(rows) if rows else None, "provider_calls": 0}
    return {**profile, "topics": TOPICS, "stats": stats}


def evaluate(room, plan, text, device):
    """Called under the room lock. Only cache classification, never eligibility."""
    from .group_dispatch import unavailable
    profile = _profile(room)
    if profile["mode"] == "off" or not 1 <= len(text) <= 512 or room.closed:
        return None
    if (room.mode() != "discuss" or room.state.get("debate_active") or plan["policy"]["mode"] != "free"
            or plan["wait_hint"] or plan["wait_message_id"] is not None or plan["recommended_count"] < 2
            or text.startswith("/") or any(c in text for c in ("@", "＠", "://", chr(96)))
            or _COLLECTIVE.search(text)):
        return None
    context = access.DispatchContext.from_speaker("你", device)
    candidates = [a for a in room.ais if not access.human(a)
                  and plan["endpoints"].get(a) != "member" and not unavailable(room, a, context)]
    if len(candidates) < 2:
        return None
    # A preview and its send share a single classification. Entries contain
    # no message text, expire quickly and never survive a restart.
    key = hashlib.sha256(text.encode("utf-8", "replace")).digest()
    now = time.monotonic()
    cache = room.state.setdefault("semantic_cache", {})
    while cache and now - next(iter(cache.values()))[0] > 120:
        cache.pop(next(iter(cache)))
    if key not in cache:
        start = time.perf_counter_ns()
        topic, reason = classify(text)
        elapsed = (time.perf_counter_ns() - start) // 1000
        if len(cache) >= 32:
            cache.pop(next(iter(cache)))
        cache[key] = (now, topic, reason, elapsed)
    _, topic, reason, elapsed = cache[key]
    ai = profile["owners"].get(topic)
    if topic and ai not in candidates:
        reason = "unassigned"
    return {"reason": reason, "target": ai if reason == "match" else None,
            "topic": TOPICS.get(topic, ""), "local_us": elapsed, "revision": profile["revision"]}


def observe(room, plan, text, device, manual):
    """Keep aggregate signals only. A default send isn't an endorsement."""
    result = evaluate(room, plan, text, device)
    if result:
        row = {k: result[k] for k in ("reason", "revision", "local_us")}
        if manual and result["target"]:
            row["agrees"] = plan["targets"] == [result["target"]]
        plan["semantic"] = row
