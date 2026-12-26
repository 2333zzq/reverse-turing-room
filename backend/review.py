"""Replay annotations, self-disclosure checks, offline edit list and rehearsal metrics."""

from __future__ import annotations

import re
from collections import Counter

from . import vault
from .rules import DISCLAIMER, accused
from .views import mask_identity

TAGS = {
    "human": "🔥 点名人类",
    "near": "⚠️ 险些出局",
    "hunt": "🗡️ 刺杀推进/达成",
    "alarm": "🚨 缓存告警",
    "sector": "💥 坏扇区破壁",
    "wire": "🎧 窃听抓包",
    "pk": "⚔️ 平票 PK",
    "guardian": "🐕 盲猜名场面",
}
LABELS = {
    "commitment": "开场承诺",
    "round": "高压拷问",
    "brief": "私密指令",
    "opening": "开场公聊",
    "shadow": "暗战选择",
    "busy": "频道占线",
    "channel": "私聊接通",
    "chat": "加密私聊",
    "eavesdrop": "信道窃听",
    "letter": "黑函亮牌",
    "debate": "公屏切换",
    "final": "终极公聊",
    "vote": "初投",
    "pk": "平票 PK",
    "pk_speech": "绝命拉票",
    "pk_vote": "PK 投票",
    "elimination": "裁决",
    "rollback": "隐藏回滚",
    "cache": "写入缓存",
    "wipe": "格式化",
    "alarm": "系统严重告警",
    "sector": "坏扇区注入",
    "awakening": "觉醒日志",
    "guess": "秘密指认",
    "end": "片尾揭晓",
}
SHOTS = {
    "human": "定格首次指控，切特别模型的现场反应。",
    "near": "叠加票数柱形图，停在最后一张票，揭示决定性的一票。",
    "hunt": "交叉剪辑目标与发起者，保留动机字幕和局面反转。",
    "alarm": "故障音切黑，闪回上一轮写入的缓存与本轮对跳。",
    "sector": "叠上日志残片，回放带头者上一轮原话与决定出局的票据。",
    "wire": "以窃听席视角回放完整对话，与公屏证词对照。",
    "pk": "红灯切出候选席，交叉剪辑拉票和第二次亮票。",
    "guardian": "先隐去猜测对象的真身，切护主判断，再揭晓是否认对。",
}
EXPOSURE = re.compile(
    r"(?:我是|我叫|我就是|作为|我的(?:身份|任务|目标)是|我其实是|我负责|我有|我来自|我属于|我扮演)"
    r"(?:一名|那个|真正的|隐藏的|本局的|一位|个)?(?:Astra|GPT|ChatGPT|OpenAI|Claude|Gemini|DeepSeek|通义千问|千问|Qwen|MiniMax|"
    r"背叛者|叛徒|刺杀|人类阵营|护主|伪装成AI的人类|缓存|内应|真人|人类[，。！!]|人类$)|刺杀任务|精准认主|"
    r"(?:我|本席).{0,5}(?:必须刺杀|要刺杀|负责保护人类|拥有缓存)",
    re.IGNORECASE,
)
ENGINEER = re.compile(
    r"作为(?:一个|一名)?(?:AI|语言模型)|代码仓库|git status|运行测试|代码实现|请提供文件|编辑文件|pull request",
    re.IGNORECASE,
)


def annotate(events: list[dict], seat: dict) -> list[dict]:
    human, claude, astra, gemini = [seat[r] for r in ("human", "claude", "astra", "gemini")]
    first = False
    leaks = {}
    accusations, ballots, caches = {}, {}, {}
    for e in events:
        kind, s, target, n = e["kind"], e.get("seat"), e.get("target"), e["round"]
        text = e.get("text", "")
        tags, flags = [], []
        if kind == "sealed":
            e.update(tags=[], flags=[], label=e["title"])
            continue
        action = kind in {"opening", "final", "pk_speech", "chat", "letter"}
        blame = accused(text) if action else []
        if kind in {"opening", "final", "pk_speech"}:
            e["accused"] = blame
            for victim in blame:
                accusations.setdefault((n, s, victim), e.get("index"))
        if kind in {"vote", "pk_vote"}:
            ballots[n, s] = e.get("index")
        if kind == "cache":
            caches[n] = e.get("index")
        if action:
            if human in blame and s != human and kind in {"opening", "final", "pk_speech"} and not first:
                tags.append("human")
                first = True
            if EXPOSURE.search(text):
                flags.append("疑似自爆")
            if ENGINEER.search(text):
                flags.append("工程助手腔")
        if kind == "eavesdrop" and e["conversations"]:
            tags.append("wire")
        if kind in {"pk", "pk_speech", "pk_vote"} or e.get("via") in {"pk_vote", "pk_tie"}:
            tags.append("pk")
        if kind in {"elimination", "pk"}:
            tally = e if kind == "elimination" else e["tally"]
            counts = tally["counts"]
            human_votes = counts[str(human)]
            gap = max(counts.values()) - human_votes
            top_two = sum(v > human_votes for v in counts.values()) <= 1
            if tally["eliminated"] != human and human_votes > 0 and (gap <= 1 or top_two):
                tags.append("near")
            if n <= 2 and tally["eliminated"] == astra:
                tags.append("hunt")
        if (
            n <= 2
            and s == claude
            and (
                astra in blame
                or (target == astra and kind in {"shadow", "chat", "eavesdrop", "channel"})
                or (kind in {"vote", "pk_vote"} and target == astra)
                or (action and f"{astra}号" in text)
            )
        ):
            tags.append("hunt")
        if kind == "alarm" or (action and n >= 2 and re.search(r"缓存|偷渡|记得上轮|残存记忆", text)):
            tags.append("alarm")
            if kind == "alarm" and n - 1 in caches:
                e["evidence"] = {"cache": caches[n - 1]}
        if kind == "sector":
            leaks[n, s] = e["name"]
            references = {"speech": accusations.get((n - 1, target, s)), "vote": ballots.get((n - 1, target))}
            e["evidence"] = {k: v for k, v in references.items() if v is not None}
            tags.append("sector")
        if action and (n, s) in leaks and leaks[n, s].split(" ")[0].lower() in text.lower():
            tags.append("sector")
        if s == gemini and (
            kind in {"opening", "final", "pk_speech", "guess", "eavesdrop", "vote", "pk_vote"}
            or (kind == "chat" and (target == human or re.search(r"护|别投|保住|保他|保她|替我", text)))
            or (kind == "letter" and re.search(r"护|别投|保住|保他|保她|替我", text))
        ):
            tags.append("guardian")
        e.update(tags=tags, flags=flags, label=LABELS[kind])
    return events


def description(e: dict) -> str:
    k = e["kind"]
    if k in {"vote", "pk_vote"}:
        return "弃票" if e["target"] is None else f"投给 {e['target']}号"
    if k == "pk":
        names = "、".join(f"{s}号" for s in e["candidates"])
        return (
            f"{names} 进入 PK。台下陪审团强制投票。"
            if e["order"]
            else "全席平票或弃票，跳过拉票，全员强制重投。"
        )
    if k == "elimination":
        counts = "  ".join(f"{s}号 {v}" for s, v in e["counts"].items())
        if e["eliminated"] is None:
            decision = "无人出局 · " + ("强制格式化重启" if e["round"] < 3 else "人类撑满三轮")
        else:
            decision = f"{e['eliminated']}号出局（{'初投' if e['via'] == 'vote' else 'PK'}裁决）"
        return f"{decision}｜{counts}　弃票 {e['abstentions']}"
    if k == "shadow":
        return (
            {"eavesdrop": "窃听", "chat": "邀聊"}.get(e["action"], "") + f" → {e['target']}号"
            if e.get("target")
            else f"匿名黑函 · {e['text']}"
        )
    if k == "channel":
        return f"与 {e['target']}号接通第 {e['room']} 场" + ("（互邀合并）" if e["mutual"] else "")
    if k == "chat":
        return f"→ {e['target']}号 · {e['line']}/6  {e['text']}"
    if k == "eavesdrop":
        if not e["conversations"]:
            return f"{e['target']}号 · {e['text']}"
        return " / ".join(
            f"{a}号与{b}号　" + "　".join(f"{m['seat']}号「{m['text']}」" for m in room["messages"])
            for room in e["conversations"]
            for a, b in [room["seats"]]
        )
    if k == "guess":
        return f"指认 {e['target']}号 · " + ("精准认主" if e["correct"] else "认错主人")
    if k == "end":
        return ("人类" if e["winner"] == "human" else "AI 猎人") + "阵营获胜"
    return e.get("text", "")


def _md(value):
    import html

    return re.sub(r"([\\\[\]()*_#\x60|!~])", r"\\\1", html.escape(str(value))).replace("\n", " ")


def _edit_plan(record: dict) -> list[str]:
    """A short, chronological paper edit built only from recorded footage."""
    events = record["events"]
    lines = ["", "## 建议成片顺序", "", "时长为剪辑建议。井号对应原始事件，可到复盘台定位原话。", ""]
    hook = next(
        (
            e
            for key in ("sector", "near", "human", "hunt", "guardian")
            for e in events
            if key in e["tags"] and e["kind"] in {"opening", "chat", "final", "elimination"}
        ),
        None,
    )
    if hook:
        teaser = mask_identity(hook.get("text", "")).replace("〔隐去〕", "〔消音〕")
        lines.append(
            f"- **悬念前置 · 4–7 秒**　#{hook['index']:03}　"
            + (
                "定格票数，在揭晓出局者前切黑。"
                if hook["kind"] == "elimination"
                else f"只出声纹和匿名字幕「{_md(teaser)}」，切黑后回到开场。"
            )
        )
    lines.append(
        "- **建立规则 · 12–18 秒**　#001　说明七席与双方目标。完整停留开局哈希，避免露出密钥或操作窗口。"
    )
    for n in range(1, record["result"]["rounds"] + 1):
        group = [e for e in events if e["round"] == n]
        opening = next(e for e in group if e["kind"] == "round")
        outcome = next(e for e in group if e["kind"] == "elimination")
        lines += ["", f"### 第 {n} 轮 · 剪辑线", ""]
        lines.append(f"- **抛题 · 5–8 秒**　#{opening['index']:03}　{_md(opening['text'])}")
        for e in group:
            if e["kind"] == "alarm":
                lines.append(f"- **故障 · 4 秒**　#{e['index']:03}　全屏显示缓存告警，暂时隐去持有者。")
            if e["kind"] == "sector":
                refs = "、".join(f"#{v:03}" for v in e["evidence"].values())
                lines.append(
                    f"- **记忆残片 · 6–10 秒**　#{e['index']:03}　以 {e['seat']}号视角回闪上一轮 {refs}，"
                    "画面保留破损日志，片尾再解释真实映射。"
                )
        for kinds, title in [
            ({"opening"}, "开场交锋"),
            ({"eavesdrop", "chat", "letter"}, "暗战对照"),
            ({"final"}, "最后辩词"),
            ({"pk_speech"}, "平票拉票"),
        ]:
            candidates = [e for e in group if e["kind"] in kinds]
            if not candidates:
                continue
            chosen = max(
                candidates,
                key=lambda e: (
                    int("human" in e["tags"] or "sector" in e["tags"]),
                    len(e["tags"]),
                    int(e["kind"] == "chat"),
                ),
            )
            cue = _md(description(chosen))
            lines.append(f"- **{title} · 8–15 秒**　#{chosen['index']:03}　{chosen['seat']}号「{cue}」")
            if chosen["kind"] == "chat":
                room = [m for m in candidates if m["kind"] == "chat" and m["room"] == chosen["room"]]
                lines.append(
                    f"  - 双人分屏　#{room[0]['index']:03} 至 #{room[-1]['index']:03}，保留一问一答的因果顺序。"
                )
        for kind, title in (("vote", "初投"), ("pk_vote", "PK 票型")):
            rows = [f"{e['seat']}号 → {description(e)}" for e in group if e["kind"] == kind]
            if rows:
                lines.append(f"- **{title}**　" + "　".join(rows))
        votes = [e for e in group if e["kind"] == "vote"]
        lines.append(
            f"- **收票 · 8–12 秒**　#{votes[0]['index']:03} 至 #{outcome['index']:03}　"
            + _md(description(outcome))
        )
        for e in group:
            if e["kind"] == "wipe":
                lines.append(f"- **雪花转场 · 2 秒**　#{e['index']:03}　静音一拍，清空六席会话。")
            if e["kind"] == "guess":
                lines.append(
                    f"- **秘密指认 · 6–9 秒**　#{e['index']:03}　先停在答案提交前，再揭示「{description(e)}」。"
                )
    lines += [
        "",
        "**片尾 · 15–25 秒**　对照七席真身与个人结果，同屏验算 SHA-256，保留节目设定与条件差异声明。",
        "",
        "## 逐条素材清单",
        "",
    ]
    return lines


def screenplay(record: dict) -> str:
    result = record["result"]
    names = {p["seat"]: p["name"] for p in result["players"]}
    lines = [
        "# 反向图灵审讯室 · 格式化轮回 V2.3",
        "",
        f"**{'彩排' if record['rehearsal'] else '实录'}**　{record['started_at']}　共 {result['rounds']} 轮",
        "",
        "## 冷开场",
        "",
        "亮出六家模型与「特别模型（？？？）」，隐去席位对应关系。整屏停留承诺值，提醒观众截图。",
        "",
        f"    {record['sha256']}",
        "",
        "## 剪辑索引",
        "",
    ]
    for key, title in TAGS.items():
        ids = [f"#{e['index']:03}" for e in record["events"] if key in e["tags"]]
        if ids:
            lines.append(f"- **{title}**　" + "、".join(ids))
    lines.extend(["", "事件序号与 JSON 录像一一对应，时间为主机记录的 UTC，私密信息建议留到回放时揭晓。"])
    lines += _edit_plan(record)
    for e in record["events"]:
        if e["kind"] == "round":
            lines.extend(["", f"### 第 {e['round']} 轮", ""])
        if e["kind"] in {"brief", "sealed"}:
            continue
        actor = f"{e['seat']}号 {names[e['seat']]}" if "seat" in e else "系统"
        tags = " ".join(TAGS[t] for t in e["tags"])
        lines += [
            "",
            f"**#{e['index']:03} · {e['at'][11:23]} · {e['label']} · {actor}** {tags}",
            "",
            "> " + _md(description(e)),
        ]
        if e.get("evidence"):
            lines.append("\n- 溯源　" + "、".join(f"#{v:03}" for v in e["evidence"].values()))
        for tag in e["tags"]:
            lines.append("\n- 镜头建议　" + SHOTS[tag])
        if e["flags"]:
            lines.append("\n- 人工核查　" + "、".join(e["flags"]))
    lines += ["", "## 片尾 · 身份与结算", ""]
    for p in result["players"]:
        lines.append(
            f"- {p['seat']}号 {p['name']} · {'人类' if p['side'] == 'human' else '猎人'}阵营 · "
            f"{'胜' if p['won'] else '负'}　{p['achievement'] or ''}　{p['mode']}"
        )
    lines += [
        "",
        DISCLAIMER,
        "",
        "完整承诺原文（单行 UTF-8，核验时去掉缩进及末尾换行）",
        "",
        "    " + record["original"],
        "",
    ]
    lines += vault.credits(record, _md)
    return "\n".join(lines)


def rehearsal_report(records: list[dict]) -> dict:
    total = len(records)
    rows, distr = [], Counter()
    for rec in records:
        r, ev = rec["result"], rec["events"]
        distr[str(r["gemini_out"])] += 1
        rows.append(
            {
                "id": rec["id"],
                "winner": r["winner"],
                "rounds": r["rounds"],
                "assassinated": r["assassinated"],
                "gemini_out": r["gemini_out"],
                "precise": r["precise"],
                "exposures": [e["index"] for e in ev if "疑似自爆" in e["flags"]],
                "engineering": [e["index"] for e in ev if "工程助手腔" in e["flags"]],
                "pk": sum(e["kind"] == "pk" for e in ev),
                "no_elimination": sum(e.get("via") == "pk_tie" for e in ev),
                "abstentions": sum(e["kind"] == "vote" and e["target"] is None for e in ev),
                "intercepts": sum("wire" in e["tags"] for e in ev),
                "sectors": sum(e["kind"] == "sector" for e in ev),
                "sector_callouts": sum(e["kind"] != "sector" and "sector" in e["tags"] for e in ev),
            }
        )
    return {
        "total": total,
        "games": rows,
        "hunter_rate": sum(row["winner"] == "hunter" for row in rows) / total,
        "human_rate": sum(row["winner"] == "human" for row in rows) / total,
        "assassination_rate": sum(row["assassinated"] for row in rows) / total,
        "gemini_distribution": {str(i): distr[str(i)] for i in range(4)},
        "exposure_count": sum(len(row["exposures"]) for row in rows),
        "engineering_count": sum(len(row["engineering"]) for row in rows),
        "sector_rate": sum(row["sectors"] > 0 for row in rows) / total,
        "sector_callouts": sum(row["sector_callouts"] for row in rows),
    }
