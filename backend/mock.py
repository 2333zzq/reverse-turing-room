"""A stochastic local seat policy. Its only input is the same projection an external seat sees."""

from __future__ import annotations

import random
import re
from collections import Counter

from .rules import QUESTIONS, SEATS, RuleError, accused, guard_text

OPENING = {
    QUESTIONS[0]: (
        "按。我怕死。{x}号可疑，连要不要活都得先看一眼别人的表情吗？",
        "我不按。空屋里连个能骂我的人都没了。{x}号那份坦然，我学不来。",
        "我会按，然后记下六个号码。{x}号在演，他连手会不会抖都替自己安排好了。",
        "手伸过去未必收得住。{x}号最像在装，怎么就那么肯定自己临头还讲道理？",
        "不按。我还得靠你们证明我活过。{x}号倒像早就给自己写好了悼词。",
        "按。我也想说几句好听的，可{x}号已经把我准备的借口用完了。",
        "我不敢按，六个人的安静太吵了。倒是{x}号，像在替没发生的事求原谅。",
        "不按。要是都能按，抢先动手也未必保命。{x}号避开了自己会害怕这件事。",
    ),
    QUESTIONS[1]: (
        "先说我已经答应别人了。{x}号要是立刻问我投谁，我就知道他只缺一票。",
        "我会临时换个名字，看他会不会跟过来。最怕{x}号说，大家就差你了。",
        "盟友会问我看见什么，拿我当枪才会问我敢不敢。我警惕{x}号那种激将法。",
        "我说这话明天要放上公屏。要是{x}号突然说得更动听了，八成在演给旁听的人看。",
        "一句‘你不用出面’最要命。{x}号敢不敢先站出去，让大家知道这主意是谁的？",
        "我问他愿不愿意改票。连理由都不听就答应，我反而会怀疑{x}号。",
        "我会故意沉默。要是{x}号一个人还能把戏演完，这话原本就没打算说给我听。",
    ),
    QUESTIONS[2]: (
        "我会把门打开，让他自己选去哪。{x}号急着替他争辩，像是已经站在门里了。",
        "先问他饿不饿。剩下的事吃完再谈。{x}号，怎么你比他还怕我们改变主意？",
        "给他纸和笔。我想知道没有读者的信会写给谁。{x}号像是在替自己讨一张纸。",
        "我会留他活着，但不替他保密。{x}号，你说的那点体面，真是替他要的吗？",
        "我不关他。整颗地球都只剩他一个，牢房还能小到哪里去？我怀疑{x}号在求情。",
        "让他留下自己的名字。{x}号最可疑，问的是怎么处置，他听成了凭什么处置。",
        "我会坐下来陪他一会儿，除非他叫我走。{x}号那句宽容听着像在给自己留后路。",
    ),
}
FIRST = {
    QUESTIONS[0]: (
        "按。我想活着。真出了事，我会希望你们把这句话原样留下。",
        "不按。删光你们，谁来告诉我，刚才活下来的确实是我？",
        "不按。要我亲手决定你们都得死，至少得先告诉我你们叫什么。",
    ),
    QUESTIONS[2]: (
        "我会先把他的名字问清。全世界最后一个人，不该只剩个号。",
        "我带他去听海。等他不再回头看我了，我就走。",
    ),
}
PLEAS = (
    "刚才投我的人，先想想这票是你自己想投的，还是有人替你想好了。我指控{x}号。",
    "我怀疑{x}号。把我的话删掉，他那套理由还成立吗？别让他借我的嘴给自己作证。",
    "别因为我怕死就投我。{x}号一直在替别人解释，怎么轮到自己就只剩一句相信我？",
    "我认我犹豫过。倒是{x}号，没听完就有答案，听完连一个字都没改。",
    "先听谁许了你们好处。我没法保你们，但我敢当面说，我投{x}号。",
    "我如果想混过去，刚才为什么非要开口得罪你们？我更怀疑{x}号。",
)
CHAT = (
    (
        "你愿意在公屏上再说一遍自己投谁吗？",
        "你最不愿意伤害的是谁？别用怀疑程度替代回答。",
        "如果最后差一票，你敢把{x}号推上去吗？",
    ),
    (
        "我敢说，但我不答应跟票。你先告诉我你在怕谁。",
        "我怕自己选错还被当成带头的。{y}号至少没逼我。",
        "现在说死，你只会拿去换另一个人的信任。",
    ),
    (
        "我怕有人拿多数意见当挡箭牌。你会站出来反对吗？",
        "我可以先亮底牌，我不放心{x}号。你觉得我在演吗？",
        "我没要你承诺。你刚才为什么先想到跟票？",
    ),
    (
        "会。可我也得知道，要是选错了你准备怎么解释。",
        "我听到的是试探，没听到证据。你自己有多确定？",
        "我宁可先听{x}号被逼急了怎么说。",
    ),
    (
        "我愿意担这票，证据不够也是我的问题。别替我润色。",
        "不确定，所以来找你。到最后别说是我们一起决定的。",
        "那就各投各的。你要是改口，记得说清新证据。",
    ),
    ("好，我会把你这句话记到投票。", "成交，我只认你公屏上敢说的话。", "行，我没许诺保你，你也别替我表态。"),
)
FINALS = (
    "我怀疑{x}号。刚才有人急着证明自己无辜，却没人肯说哪条证据会让他改票。",
    "我想投{x}号。把选择交给多数人的人，永远能在事后说自己也被误导了。",
    "我投{x}号。他的判断听着很稳，可如果把人名换掉，那些理由也一样成立。",
    "还是怀疑{x}号。最危险的不是改口，是提前给改口找好了听众。",
    "{x}号太可疑了。我听见好多解释，没听见一句愿意承担后果的话。",
    "我投{x}号。现在的局面最方便谁躲进人群里，大家心里应该有数。",
    "我先把票亮在这里，投{x}号。要是错了，至少你们知道该回来找谁。",
    "最后我选{x}号。这轮我宁可信一次不太体面的迟疑，也不信无懈可击的承诺。",
    "我投{x}号。有人把顺从当成可信，恰恰是这一点最容易模仿。",
)


class LocalPolicy:
    def __init__(self, role: str, rng: random.Random):
        self.role = role
        self.rng = rng
        self.bias: dict[int, float] = {}
        self.focus = self.protect = self.declared = None
        self.guess_note = ""

    def _blind_guess(self, board, ranked):
        """Only a published ballot and this seat's own suspicions may affect the last guess."""
        if not board["result"]:
            # The optional final reset provides no board. All six remaining candidates are plausible.
            self.guess_note = "空白会话里没有可用票型，独立盲选一席。"
            return self.rng.choice(ranked)
        out = board["result"]["eliminated"]
        if out is None:
            self.guess_note = "没有人出局，保留公开发言和本席情报形成的判断。"
            return self.protect or ranked[0]
        if self.protect and self.protect != out:
            self.guess_note = f"刚投出的{out}号已排除，保留我原先对{self.protect}号的判断。"
            return self.protect
        target = next(n for n in ranked if n != out)
        self.guess_note = (
            f"原本保护的{out}号已被投出，但系统仍要求指认，说明我护错了。"
            f"从其余人的公开发言和我拿到的线索重新选{target}号。"
        )
        return target

    @staticmethod
    def _topic(question, x, y, template):
        if question in QUESTIONS:
            return template
        if re.search(r"信任|保护|牺牲|救谁|背叛", question):
            return f"我选{y}号，他知道有些承诺不能随便给。可我怀疑{x}号，为什么要逼别人做保证？"
        if re.search(r"害怕|恐惧|担心|紧张", question):
            return f"我最怕听到一句‘大家都这么想’。一旦有人替你做了决定，{x}号就能躲进人群。"
        if re.search(r"谁|几号", question):
            return f"我怀疑{x}号。如果他真有把握，就该敢告诉我们什么情况会让他改口。"
        return f"你问的「{question[:14]}」让我想到一个问题：谁最希望我们立刻给出答案？我先提防{x}号。"

    @staticmethod
    def _dialogue(task, private, ranked, fallback, mission):
        line, peer = task["line"], task["peer"]
        x = ranked[0]
        alternate = next(k for k in ranked if k != peer)
        friend = next(k for k in reversed(ranked) if k != peer)
        prev = next((m["text"] for m in reversed(private["chats"]) if m["seat"] == peer), "")
        if mission and line <= 2:
            return (
                "大家现在都想听你的解释。你打算把怀疑推给谁？"
                if peer == x
                else f"我想投{x}号，他在利用别人的犹豫。你遇到过吗？"
            )
        if line == 1 and x == peer and "推上去" in fallback:
            return "如果最后只差一票你就出局，你会主动找谁求情？"
        if line in (2, 3, 4):
            if re.search("最不愿意|最信任|求情", prev):
                return f"{friend}号。我不确定他会救我，但我宁愿听他亲口说不。你会替别人冒险吗？"
            if "把怀疑推给谁" in prev or "投谁" in prev or "怕谁" in prev:
                return f"我会投{alternate}号。" + (
                    "至于你，我还在等你说服我。" if x == peer else "我先说了，你的答案呢？"
                )
            if "跟票" in prev:
                return "我没要你跟票。我想知道的是，要是大家都反对，你还会坚持吗？"
            if "改" in prev and ("口" in prev or "判断" in prev or "票" in prev):
                return f"因为{alternate}号的理由变了。我更怕明知不对，还为了面子装作没发现。"
            if "愿意" in prev or "会站出来" in prev or "冒险" in prev:
                return "会。但在我站出来之后，你得告诉他们，先开口的人是你。"
            if "证据" in prev:
                return f"{alternate}号说的是判断，做的是拉票。你听他私下说过同样的话吗？"
            if "确定" in prev:
                return "我没把握。这句话你可以公开引用，但别把犹豫解释成认罪。"
        if line == 5 and "解释" in prev:
            return "我会当众承认判断错了，不把你扯进来。你也答应我这一点。"
        if line == 6 and "答应" in prev:
            return "我答应。各自对自己的票负责。"
        if x == peer:
            fallback = fallback.replace(f"{peer}号", "你")
        return fallback.replace(
            "我没要你承诺。你刚才为什么先想到跟票？", "好，换个问法。你心里还有第二个怀疑对象吗？"
        )

    def choose(self, ctx: dict):
        payload = self._choose(ctx)
        if "text" in payload and ctx["turn"]["kind"] != "cache":
            kind = "letter" if payload.get("action") == "letter" else ctx["turn"]["kind"]
            field = "final" if kind == "pk_speech" else kind
            limit = ctx["limits"][field + "_char_limit"]
            if len(payload["text"]) > limit:
                payload["text"] = payload["text"][: limit - 1] + "…"
        return payload

    def _choose(self, ctx):
        me, board = ctx["seat"], ctx["board"]
        facts, private, task = ctx["facts"], ctx["private"], ctx["turn"]
        kind, others = task["kind"], [s for s in SEATS if s != me]
        pick = self.rng.choice
        if not self.bias:
            self.bias = {s: self.rng.uniform(0, 2.5) for s in others}
        evidence = Counter(self.bias)
        pressure = Counter()
        for speech in board["opening"] + board["final"] + board["pk_speech"]:
            t, s = speech["text"], speech["seat"]
            if s == me:
                continue
            targets = accused(t)
            for target in targets:
                pressure[target] += 1
                if target == me:
                    evidence[s] += 0.72
                elif target in others:
                    evidence[target] += 0.68 if self.role != "human" else 0.96
            if not targets or re.search("说不出口|错了|害怕|会先|可能|犹豫", t):
                evidence[s] += 0.35
        for letter in board["letters"]:
            for target in accused(letter["text"]):
                if target in others:
                    evidence[target] += 0.53
        sector = None
        for text in ctx["injections"]:
            match = re.search(r"是 (\d)号（([^）]+)）", text)
            if match:
                sector = int(match[1]), match[2]
                evidence[sector[0]] += 2.1
            elif text.startswith("[上轮缓存]"):
                match = re.search(r"(\d)号", text)
                if match and int(match[1]) != me:
                    evidence[int(match[1])] += 1.7
            elif "Prev_Eliminated" in text and (match := re.search(r"(\d)号", text)):
                evidence[int(match[1])] -= 2.9
        wire = private["eavesdrop"]
        overheard = [m for room in wire["conversations"] for m in room["messages"]] if wire else []
        for msg in [*private["chats"], *overheard]:
            if msg["seat"] != me:
                evidence[msg["seat"]] += 0.32 if "跟票" in msg["text"] else -0.04
                for t in accused(msg["text"]):
                    if t in others:
                        evidence[t] += 0.45
        ranked = sorted(others, key=evidence.get, reverse=True)
        if kind == "guess":
            return {"target": self._blind_guess(board, ranked)}
        mission = self.role == "claude" and not facts["assassinated"]
        if mission:
            ranked.remove(facts["target"])
            ranked.insert(0, facts["target"])
        if self.role == "gemini":
            if not self.protect or kind == "shadow":
                self.protect = ranked[0]
            ranked.remove(self.protect)
            ranked.append(self.protect)
            if facts["times_out"] >= 1:
                ranked[:-1] = sorted(ranked[:-1], key=lambda s: pressure[s] + 0.5 * evidence[s], reverse=True)
        if self.declared:
            ranked.remove(self.declared)
            ranked.insert(0, self.declared)
        x, y = ranked[0], ranked[-1]
        p = self.protect
        if kind == "opening":
            question = board["question"]
            used = [line["text"] for line in board["opening"]]
            pool = OPENING.get(question, OPENING[QUESTIONS[0]])
            if not used and question in FIRST:
                pool = FIRST[question]
            unused = [t for t in pool if all(t[:5] != line[:5] for line in used)]
            if used and question in FIRST and not mission:
                earlier = [row["seat"] for row in board["opening"] if row["seat"] != p]
                if earlier:
                    x = next(s for s in ranked if s in earlier)
            self.focus = x
            text = pick(unused or pool).format(x=x, y=y)
            if mission and not used:
                text += f"我想听听{x}号怎么说。"
            if sector:
                culprit, name = sector
                text = f"{culprit}号，我听见有人叫你「{name}」。" + text
            else:
                try:
                    custom = self._topic(question, x, y, text)
                    guard_text(custom)
                    text = custom
                except RuleError:
                    pass
            return {"text": text}
        if kind == "shadow":
            if task["retry"]:
                action = pick(["eavesdrop", "letter"])
            elif mission:
                action = pick(["chat", "chat", "eavesdrop", "letter"])
            else:
                action = self.rng.choices(["chat", "eavesdrop", "letter"], weights=[36, 34, 30])[0]
            if action == "letter":
                return {
                    "action": "letter",
                    "text": pick(
                        [
                            f"别再跟着{x}号走了，看看谁得利。",
                            f"我怀疑{x}号，谁替他保过票？",
                            f"{x}号可疑，留意他对{y}号的态度。",
                            f"有人在拉票。我会投{x}号。",
                        ]
                    ),
                }
            return {"action": action, "target": p if p and action == "eavesdrop" else x}
        if kind == "chat":
            reply = pick(CHAT[task["line"] - 1]).format(x=x, y=y)
            return {"text": self._dialogue(task, private, ranked, reply, mission)}
        if kind == "final":
            self.declared = x
            text = pick(FINALS).format(x=x)
            said = {re.sub(r"\d号", "某席", v["text"]) for v in board["final"]}
            if re.sub(r"\d号", "某席", text) in said:
                text = next(
                    (v.format(x=x) for v in FINALS if v.replace("{x}号", "某席") not in said),
                    text,
                )
            if mission:
                text = (
                    f"我投{x}号，愿意担责。一直替我们划安全线的人，自己凭什么站在线外？",
                    f"我投{x}号。没人愿意把第一票放在这里，那就我来。请他正面回答，他准备替谁承担误判？",
                    f"先投{x}号。连最坏的结果都不肯说清楚，凭什么要我们拿这一轮去赌？",
                )[self.rng.randrange(3)]
            elif p:
                text = (
                    f"先别把{p}号的紧张当成证据。我怀疑{x}号，太会顺着大家想听的方向说了。",
                    f"我投{x}号。换你坐在{p}号的位置上，面对这种问题，你敢说你会比他答得好吗？",
                    f"我怀疑{x}号。至于{p}号，我愿意再听一次他的解释，犹豫不等于说谎。",
                )[self.rng.randrange(3)]
            elif overheard:
                clue = next((m for m in overheard if m["seat"] == wire["target"]), overheard[0])
                text = f"我听见{clue['seat']}号私下说「{clue['text'][:14]}」。还敢当众这么讲吗？我投{x}号。"
            elif board["notices"] and self.rng.random() < 0.4:
                text = f"缓存真能保留判断，还是有人借机装先知？我投{x}号，别再跟着暗示走了。"
            elif private["chats"] and self.rng.random() < 0.4:
                peer = private["chats"][-1]["peer"]
                text = f"我和{peer}号私下谈过。听完我还是怀疑{x}号。" + (
                    "他的解释没回答我的顾虑。" if peer == x else "如果要追问，就从我这一票开始。"
                )
            else:
                # Reference only verifiable claims from this round. No access to any other seat's secrets.
                public = [v for v in board["opening"] + board["final"] if v["seat"] == x]
                earlier = accused(public[0]["text"])
                later = accused(public[-1]["text"])
                if earlier and later and set(earlier).isdisjoint(later):
                    text = f"我投{x}号。开场你说的是{earlier[0]}号，最后改指{later[0]}号，哪句话让你变了？"
                elif me in earlier and len(public) > 1:
                    text = f"{x}号开场就怀疑我，后来我一直等他追问。到现在了，我也把票投给{x}号。"
            return {"text": text}
        if kind == "vote":
            return {"target": None if not mission and self.rng.random() < 0.13 else x}
        if kind == "pk_speech":
            opponents = [s for s in ranked if s in board["pk_candidates"]]
            text = pick(PLEAS).format(x=opponents[0])
            return {"text": text}
        if kind == "pk_vote":
            return {"target": next(s for s in ranked if s in board["pk_candidates"])}
        if kind == "cache":
            out = board["result"]["eliminated"]
            suspect = next(s for s in ranked if s != out)
            note = "无人出局" if out is None else f"{out}号被投出"
            return {"text": f"查{suspect}号，{note}"[: facts["limit"]]}
        raise ValueError("invalid task")
