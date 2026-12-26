"""Private integration checks. No copies of program text or persistent recordings."""

import hashlib
import json
import random
import re
from copy import deepcopy

import pytest

from backend import vault
from backend.config import Settings
from backend.engine import Game
from backend.host import Studio
from backend.review import screenplay
from backend.rules import SEATS, canonical
from backend.views import agent_view, fog_view
from tests.rounds import act, final, opening, reboot, round_to, shadow, vote
from tests.test_v23 import force_tie, speeches
from verify import audit


def _make(enabled=True, *, mode="human_web", rehearsal=False):
    return Game(
        Settings(enable_mystery_box=enabled, human_mode=mode, pace_ms=0),
        rng=random.Random(784),
        rehearsal=rehearsal,
    )


def _plain(record):
    assert vault.presentation(record) is None
    blob = canonical(record) + screenplay(record)
    for key in ("enable_mystery_box", "vault", "sealed", "dispatches", "presentation"):
        assert key not in blob
    assert not any(line in blob for line in vault._SPEC["lines"])
    assert audit(record)["valid"]


@pytest.mark.parametrize(
    "mode,rehearsal,enabled",
    [
        ("human_web", False, False),
        ("human_web", True, True),
        ("ai_standin", False, True),
        ("ai_standin", True, True),
        ("human_web", True, False),
    ],
)
def test_isolated(mode, rehearsal, enabled):
    g = _make(enabled, mode=mode, rehearsal=rehearsal)
    assert not g.settings.enable_mystery_box
    for step in (opening, shadow, final):
        step(g)
        assert "dispatches" not in fog_view(g)["private"]
        for seat in SEATS:
            assert not agent_view(g, seat)["notice"]
    vote(g, g.human)
    _plain(g.recording())


async def test_host_rehearsal_isolation_and_one_use(tmp_path):
    host = Studio(tmp_path)
    cfg = host.config.current
    cfg.pace_ms = 0
    cfg.enable_mystery_box = True
    host.config.update(cfg.public_config())
    assert not Studio(tmp_path).config.current.enable_mystery_box
    host.rehearse(2)
    await host.batch
    assert host.batch_status["status"] == "done"
    for item in host.list_records():
        _plain(host.load(item["id"]))
    one = host.start()
    assert one.game.settings.enable_mystery_box
    await host.stop()
    two = host.start()
    assert not two.game.settings.enable_mystery_box
    await host.stop()


def _record(enabled, pk, multi):
    g = _make(enabled)
    config = json.loads(g._raw)
    if enabled:
        profile = config["vault"]
        assert config["enable_mystery_box"] is True
        assert sorted(profile["permutation"]) == list(SEATS)
        assert re.fullmatch("[a-f0-9]{64}", profile["salt"]) and config["salt"] != profile["salt"]
        assert hashlib.sha256(g._raw.encode()).hexdigest() == g.hash
    lines = {s: f"各席独有的证词〈{s}〉 {{quote}} 🪐" for s in SEATS}
    for i in range(7):
        assert "dispatches" not in fog_view(g)["private"]
        assert not any(agent_view(g, s)["notice"] for s in SEATS)
        s = next(iter(g.turns))
        act(g, s, {"text": lines[s]})
    if enabled:
        for s in SEATS:
            notice = agent_view(g, s)["notice"]
            assert lines[s] in notice
            assert all(lines[k] not in notice for k in SEATS if k != s)
            assert not any(x in notice for x in profile["lines"])
        mine = fog_view(g)["private"]["dispatches"]
        assert len(mine) == 1 and mine[0]["delay_ms"] == 2000
        assert lines[g.human] in mine[0]["text"]
    shadow(g)
    final(g)
    victim = g.seat["astra"] if multi else g.human
    if pk:
        force_tie(g, [victim, g.seat["qwen"]])
        speeches(g)
    pending = list(g.turns)
    for s in pending:
        if enabled:
            assert len(fog_view(g)["private"]["dispatches"]) == 1
        act(g, s, {"target": victim if s != victim else None})
    if enabled:
        mine = fog_view(g)["private"]["dispatches"]
        assert len(mine) == 2
        assert sum(t in mine[-1]["text"] for t in profile["lines"]) == 1
        for seat in SEATS:
            selected = profile["lines"][profile["permutation"][seat - 1] - 1]
            assert len(g.delivery[seat]) == 2
            assert selected in g.delivery[seat][-1]["text"]
            if seat not in g.turns:
                assert selected in agent_view(g, seat)["notice"]
                assert sum(t in agent_view(g, seat)["notice"] for t in profile["lines"]) == 1
    if multi:
        assert g.stage == "cache"
        assert agent_view(g, g.seat["deepseek"])["notice"] == ""
        reboot(g, "记" * 15)
        assert g.injections[g.seat["deepseek"]][0] == "[上轮缓存] " + "记" * 15
        for s in SEATS:
            assert not agent_view(g, s)["notice"]
            assert lines[s] not in str(agent_view(g, s))
        round_to(g, "gemini")
        reboot(g)
        round_to(g, "human")
    return g.recording()


@pytest.mark.parametrize("pk", [False, True])
@pytest.mark.parametrize("multi", [False, True])
def test_reconstruction_and_parity(pk, multi):
    actual = _record(True, pk, multi)
    control = _record(False, pk, multi)
    assert actual["result"] == control["result"]
    assert audit(actual, actual["sha256"])["valid"]
    assert audit(actual)["decisions"] == audit(control)["decisions"]
    for kind in ("vote", "pk_vote", "elimination", "opening", "final", "pk_speech", "cache"):

        def subset(rec, k=kind):
            return [
                {key: value for key, value in e.items() if key not in {"index", "at"}}
                for e in rec["events"]
                if e["kind"] == k
            ]

        assert subset(actual) == subset(control)
    program = vault.presentation(actual)
    spec = json.loads(actual["original"])["vault"]
    assert len(program["cards"]) == len(program["sequence"]) == 7
    assert [entry["fragment"] for entry in program["sequence"]] == spec["lines"]
    assert all(e["round"] == 1 for e in actual["events"] if e["kind"] == "sealed")
    trailer = screenplay(actual).split(program["heading"])[-1]
    positions = [trailer.index(line) for line in spec["lines"]]
    assert positions == sorted(positions)
    _plain(control)


def test_custom_settings_and_conditional_verification():
    g = Game(Settings(enable_mystery_box=True, questions=("甲", "乙", "丙")))
    round_to(g, "human")
    rec = g.recording()
    assert not any(e["kind"] == "sealed" for e in rec["events"])
    assert vault.presentation(rec) is None
    assert audit(rec, g.hash)["valid"]


def test_closed_cycle_after_forced_revote():
    g = _make()
    opening(g)
    shadow(g)
    final(g)
    force_tie(g, [])
    assert g.stage == "pk_vote" and all(len(g.delivery[s]) == 1 for s in SEATS)
    for s in SEATS:
        act(g, s, {"target": s % 7 + 1})
    assert g.stage == "cache" and all(len(g.delivery[s]) == 2 for s in SEATS)
    reboot(g)
    round_to(g, "human")
    rec = g.recording()
    assert g.eliminations == [None, g.human]
    assert audit(rec, g.hash)["valid"]
    assert vault.presentation(rec)


@pytest.mark.parametrize("case", range(16))
def test_tampering(case):
    rec = _record(True, True, True)
    fixed = rec["sha256"]
    ev = rec["events"]
    packets = [i for i, e in enumerate(ev) if e["kind"] == "sealed"]
    assert len(packets) == 14
    first, last = packets[0], packets[-1]
    if case == 0:
        ev[first]["quote"] = "X"
    elif case == 1:
        ev[last]["fragment"] = "X"
    elif case == 2:
        ev[first]["text"] += "X"
    elif case == 3:
        ev[first], ev[first - 1] = ev[first - 1], ev[first]
    elif case == 4:
        ev[last]["seat"] = ev[last - 1]["seat"]
    elif case == 5:
        del ev[last]
    elif case == 6:
        ev.insert(first, deepcopy(ev[first]))
    elif case == 7:
        ev[last], ev[last + 1] = ev[last + 1], ev[last]
    elif case == 8:
        rec["rehearsal"] = True
    elif case == 9:
        ev[last]["target"] = 1
    elif case == 10:
        ev[first]["delay_ms"] = 0
    elif case == 11:
        rec["result"]["players"][0]["won"] = not rec["result"]["players"][0]["won"]
    elif case == 12:
        next(e for e in ev if e["kind"] == "elimination")["eliminated"] = None
    else:
        config = json.loads(rec["original"])
        if case == 13:
            config["vault"]["salt"] = config["salt"]
        elif case == 14:
            config["vault"]["lines"][3] = "X"
        else:
            config["vault"]["permutation"][0] = config["vault"]["permutation"][1]
        rec["original"] = canonical(config)
        rec["sha256"] = ev[0]["hash"] = hashlib.sha256(rec["original"].encode()).hexdigest()
    for n, e in enumerate(ev, 1):
        e["index"] = n
    assert not audit(rec, fixed)["valid"]
    assert not audit(rec)["valid"]


@pytest.mark.browser
@pytest.mark.live
async def test_private_web_flow(tmp_path):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from backend.rules import AI
    from tests.support import headless, live_host
    from tests.test_mcp import prepare

    with TemporaryDirectory(dir=tmp_path) as tmp:
        async with live_host(Path(tmp)) as (addr, host, c), headless() as browser:
            await prepare(c, AI)
            page = await browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
            errors = []
            page.on("pageerror", lambda e: errors.append(type(e).__name__))
            page.set_default_timeout(6000)
            await page.goto(addr + "/#key=" + host.control_key)
            await page.click('[data-page="studio"]')
            await page.check('[name="enable_mystery_box"]')
            await page.fill('[name="opening_char_limit"]', "84")
            await page.fill('[name="letter_char_limit"]', "19")
            await page.fill('[name="final_char_limit"]', "97")
            await page.click("#save-start")
            await page.wait_for_selector("#orbit")
            session = host.active
            g = session.game

            def auto(s, payload):
                session.submit(s, g.turns[s].id, payload)

            def advance(kind):
                while g.stage == kind and g.human not in g.turns:
                    auto(next(iter(g.turns)), {"text": "我愿意听你们的判断。"})

            advance("opening")
            await page.wait_for_selector('[name="text"][data-max="84"]')
            await page.fill('[name="text"]', "独有原话 <section> & 🪐")
            await page.click("#turn-form button[type=submit]")
            advance("opening")
            await page.wait_for_selector(".notice-window[open]")
            assert await page.locator(".notice-window button").is_disabled()
            assert not await page.locator(".notice-window section").count()
            assert await page.inner_text(".notice-window footer") == ""
            await page.wait_for_selector(".notice-window button:enabled")
            assert await page.inner_text(".notice-window footer")
            await page.click(".notice-window button")
            await page.locator('.action-modes label:has([value="letter"])').click()
            await page.fill('[name="text"][data-max="19"]', "保留意见")
            await page.click("#turn-form button[type=submit]")
            await page.wait_for_selector(".my-choice:has-text('已选')")
            for seat in list(g.turns):
                auto(seat, {"action": "letter", "text": "请继续"})
            advance("final")
            await page.fill('[name="text"][data-max="97"]', "我的选择不变")
            await page.click("#turn-form button[type=submit]")
            await page.wait_for_selector("#turn-form textarea", state="detached")
            advance("final")
            await page.click(".abstain")
            for seat in list(g.turns):
                if seat != g.human:
                    auto(seat, {"target": g.human})
            await page.click("#turn-form button[type=submit]")
            await page.wait_for_selector(".notice-window[open]")
            assert not await page.locator("[data-review]").count()
            await page.click(".notice-window button")
            await page.click("[data-review]")
            await page.wait_for_selector("#credits")
            assert await page.locator(".credits-cards article").count() == 7
            assert not await page.locator(".credits-cards section").count()
            await page.click("#credits-play")
            await page.wait_for_selector(".credits-player[open]")
            words = []
            for i in SEATS:
                words.append(await page.inner_text(".credits-stage p"))
                if i < 7:
                    await page.click("[data-action=next]")
            assert words == json.loads(g._raw)["vault"]["lines"]
            await page.keyboard.press("Escape")
            await page.wait_for_selector(".credits-player", state="detached")
            await page.click("#hash-check")
            await page.wait_for_selector("#audit-result.ok")
            await page.keyboard.press("Escape")
            async with page.expect_download() as download:
                await page.click("#export-md")
            item = await download.value
            contents = (await item.path()).read_text(encoding="utf-8")
            assert all(line in contents for line in words)
            await page.emulate_media(reduced_motion="no-preference")
            await page.locator("#seek").evaluate(
                "e=>{e.value=Number(e.max)-1;e.dispatchEvent(new Event('input'))}"
            )
            await page.select_option("#speed", "1125")
            await page.click("#play")
            await page.wait_for_selector(".credits-player[open]", timeout=16000)
            assert await page.inner_text(".credits-stage p") == words[0]
            await page.click("[data-action=play]")
            await page.click("[data-action=next]")
            assert await page.inner_text(".credits-stage p") == words[1]
            await page.keyboard.press("ArrowLeft")
            assert await page.inner_text(".credits-stage p") == words[0]
            await page.keyboard.press("Escape")
            await page.wait_for_selector(".credits-player", state="detached")
            assert audit(session.record, g.hash)["valid"] and not errors
            await page.close()


def test_release_artifacts_are_isolated():
    from pathlib import Path

    from backend.rules import QUESTIONS

    root = Path(__file__).resolve().parents[1]
    neutral = "导演盲盒（已纳入开局 SHA-256 承诺，仅在勾选“正式实录 · 启封盲盒”时生效，彩排/示例/普通试玩完全关闭且零痕迹，片尾复盘台自动揭晓）"
    pages = [
        root / "README.md",
        root / "docs/RULEBOOK_V2.3.md",
        root / "docs/CONNECTIONS.md",
        root / "frontend/studio.js",
    ]
    public = [p.read_text(encoding="utf-8") for p in pages]
    for page in public:
        assert page.count(neutral) == 1
        rest = page.replace(neutral, "").replace("正式实录 · 启封导演盲盒", "")
        assert "盲盒" not in rest and "启封" not in rest
    for path, page in zip(pages[:3], public[:3]):
        for href in re.findall(r"\]\(([^() ]+)\)", page):
            if not href.startswith(("http", "#")):
                assert (path.parent / href).is_file()
    assert all(q in public[1] for q in QUESTIONS)
    frontend = [p.read_text(encoding="utf-8") for p in (root / "frontend").iterdir() if p.is_file()]
    examples = [p for p in (root / "examples").rglob("*") if p.is_file()]
    assert len(examples) == 11
    for path in examples:
        data = path.read_text(encoding="utf-8")
        assert not any(
            k in data for k in ("盲盒", "enable_mystery_box", "vault", "sealed", "dispatches", "presentation")
        )
        public.append(data)
    profile = vault._SPEC
    private = [
        *profile["lines"],
        *(profile[t]["title"] for t in ("a", "b")),
        profile["a"]["postscript"],
        *(profile["assembly"][t] for t in ("heading", "stat", "cut", "credit")),
    ]
    assert not any(t in page for page in public + frontend for t in private)
