import asyncio
import json
import os

import pytest

from backend.rules import AI, SEATS
from tests.support import headless, live_host
from tests.test_mcp import prepare, tool

pytestmark = [pytest.mark.browser, pytest.mark.live]


def observe(page):
    issues = []
    page.on("pageerror", lambda e: issues.append("error " + str(e)))
    page.on("console", lambda e: issues.append(e.text[:120]) if e.type == "error" else None)
    page.on(
        "response",
        lambda res: issues.append(f"{res.status} {res.url.split('?')[0]}") if res.status >= 400 else None,
    )
    page.set_default_timeout(6500)
    return issues


async def snapshot(page, name):
    if os.environ.get("ROOM_CAPTURE") == "1":
        await page.screenshot(path=".local/qa/" + name + ".png", full_page=True, animations="disabled")


async def test_browser_lobby_config_templates_batch_replay_hash_downloads(tmp_path):
    async with live_host(tmp_path) as (address, host, _c), headless() as browser:
        page = await browser.new_page(
            viewport={"width": 1536, "height": 864}, reduced_motion="reduce", accept_downloads=True
        )
        issues = observe(page)
        await page.goto(address + "/")
        await page.wait_for_selector(".locked-intro")
        assert "start.bat" in await page.inner_text(".locked-intro")
        assert not await page.locator("#start").count()
        assert await page.locator(".nav:disabled").count() == 3
        await page.goto(address + "/#key=" + host.control_key)
        await page.reload()
        await page.wait_for_selector("#start")
        assert host.control_key not in page.url
        assert await page.locator(".cast-member").count() == 7
        assert await page.locator(".title-block").evaluate("e=>getComputedStyle(e).opacity") == "1"
        assert await page.locator(".cast-member img").evaluate_all(
            "els=>els.every(e=>e.complete&&e.naturalWidth>0)"
        )
        assert await page.evaluate("() => document.body.scrollHeight===innerHeight")
        await page.click("#rules")
        assert "三来回" in await page.inner_text("#modal")
        await page.keyboard.press("Escape")
        await page.click('[data-page="review"]')
        await page.click("#example")
        await page.wait_for_selector(".event-row.chosen")
        assert "示例 04" in await page.inner_text(".reveal-title")
        assert await page.locator("#record-select option").count() == 5
        assert await page.locator(".event-row").count() == len(
            host.load(host.list_examples()[3]["id"])["events"]
        )
        assert "验算通过" in await page.inner_text("#hash-check")
        await page.click('[data-page="studio"]')
        await page.wait_for_selector("#settings")
        assert await page.locator(".driver").count() == 6
        for key, default in [("opening", 200), ("chat", 150), ("letter", 30), ("final", 250)]:
            field = page.locator(f"[name={key}_char_limit]")
            assert await field.input_value() == str(default)
            await field.fill(str(default + 2))
        assert not await page.is_checked("[name=enable_mystery_box]")
        await page.check("[name=enable_mystery_box]")
        await page.select_option("[name=human_mode]", "ai_standin")
        assert not await page.is_visible("#recording-option")
        await page.select_option("[name=human_mode]", "human_web")
        assert not await page.is_checked("[name=enable_mystery_box]")
        await page.select_option("[name=astra-mode]", "headless_cli")
        assert await page.locator("[name=astra-cli-key]").is_visible()
        assert not await page.locator("[name=astra-key]").is_visible()
        await page.fill("[name=astra-cli-key]", "fake-subprocess-secret")
        await page.select_option("[name=astra-cli]", "gemini")
        assert not await page.input_value("[name=astra-cli-key]")
        assert await page.inner_text('[data-role="astra"] .cli-state')
        await page.click("#preset")
        assert await page.locator(".api-fields:visible").count() == 3
        await page.fill('[name="deepseek-key"]', "temporary-fake-secret")
        await page.click("#local")
        await page.fill("[name=limit]", "21")
        await page.fill("[name=q1]", "谁在给自己找借口？")
        await page.select_option("[name=human_cover]", "豆包")
        await page.click("#save-btn")
        await page.wait_for_selector(".toast")
        assert host.config.current.deepseek_cache_limit == 21
        assert list(host.config.current.char_limits().values()) == [202, 152, 32, 252]
        assert host.config.current.human_cover == "豆包"
        assert host.config.current.questions[1] == "谁在给自己找借口？"
        assert "temporary-fake-secret" not in await page.content()
        await page.click('[data-tab="mcp"]')
        await page.click("#generate")
        await page.wait_for_selector("#template-code")
        assert "epoch" in await page.inner_text("[data-pane=mcp]")
        assert "mcp_servers.room_astra" in await page.inner_text("#template-code")
        assert host.pending_tokens["astra"] not in await page.inner_text("#connection")
        await page.click("#token-eye")
        assert host.pending_tokens["astra"] in await page.inner_text("#template-code")
        await page.select_option("#client", "claude")
        assert host.pending_tokens["astra"] not in await page.content()
        await page.select_option("#protocol", "http")
        assert "Authorization" in await page.inner_text("#template-code")
        await page.select_option("#client", "gemini")
        assert "httpUrl" in await page.inner_text("#template-code")
        await page.click('[data-tab="rehearse"]')
        await page.locator(".count-select label").last.click()
        await page.click("#run-batch")
        await page.wait_for_selector("[data-game]")
        assert await page.locator("[data-game]").count() == 5
        async with page.expect_download() as report_event:
            await page.click("#export-report")
        downloaded = await report_event.value
        assert json.loads((await downloaded.path()).read_bytes())["total"] == 5
        await page.locator("[data-game]").first.click()
        await page.wait_for_selector("#events .event-row")
        assert await page.locator(".identity").count() == 7
        assert "验算通过" in await page.inner_text("#hash-check")
        await page.click("#hash-check")
        await page.wait_for_selector("#badge .green")
        await page.wait_for_selector("#audit-result.ok")
        source = await page.input_value("#source-text")
        await page.fill("#source-text", source + " ")
        await page.wait_for_selector("#badge .red")
        await page.click("#restore")
        await page.wait_for_selector("#badge .green")
        assert await page.input_value("#source-text") == source
        await page.keyboard.press("Escape")
        await page.select_option("#kind-filter", "public")
        await page.select_option("#round-filter", "1")
        public_count = await page.locator("#events .event-row").count()
        assert 14 <= public_count <= 20
        await page.locator("#events .event-row").nth(3).click()
        assert "真实内心" not in await page.inner_text("#event-detail")
        await page.click(".source-fold summary")
        assert "本地策略模拟" in await page.inner_text(".source-fold pre")
        await page.click("#next")
        assert f"5 / {public_count}" in await page.inner_text("#current-pos")
        await page.click("#prev")
        assert f"4 / {public_count}" in await page.inner_text("#current-pos")
        await page.click('[data-tag=""]')
        await page.click('[data-tag="guardian"]')
        await page.wait_for_selector(".shot-note")
        await page.select_option("#speed", "1125")
        await page.click("#play")
        await page.wait_for_function("() => document.querySelector('#seek').value==='1'")
        await page.click("#play")
        for ext in ["md", "json"]:
            async with page.expect_download() as action:
                await page.click("#export-" + ext)
            item = await action.value
            raw = (await item.path()).read_text(encoding="utf-8")
            assert item.suggested_filename.endswith("." + ext)
            assert "temporary-fake-secret" not in raw
            if ext == "md":
                assert "剪辑索引" in raw and "片尾" in raw
            else:
                assert json.loads(raw)["original"] == source
        await page.click('[data-page="fog"]')
        await page.wait_for_selector("#start")
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.wait_for_timeout(150)
        assert await page.evaluate("() => document.body.scrollWidth===innerWidth")
        await page.close()
        assert not issues, issues


async def opponents(client, host, clients):
    """Six deterministic external test clients. Each action travels through MCP JSON-RPC."""
    session = host.active
    g = session.game
    used = set()
    while not g.finished and not session.closed:
        seat = next((s for s in g.turns if s != g.human), None)
        if seat is None:
            await asyncio.wait_for(session.changed.wait(), 25)
            continue
        role = g.roles[seat]
        ctx = await tool(client, clients[role], "get_turn_context", {"epoch": g.epoch})
        t = ctx["turn"]
        if t["kind"] == "opening":
            statements = {
                "astra": "先把手收回来。谁能保证那颗按钮真能保住我？",
                "claude": f"我怀疑{g.human}号。你会怎么选？",
                "gemini": "我不会按。以后连个能跟我吵架的都没有了。",
                "minimax": "先问一句，按下去之后谁来告诉我结果？",
                "deepseek": "我怕回答得太快。嘴上说不按，比把手拿开容易。",
                "qwen": "我会犹豫。要是已经有人替我选了呢？",
            }
            data = {"text": statements[role]}
        elif t["kind"] == "shadow":
            if role == "deepseek":
                data = {"action": "chat", "target": g.human}
            elif role == "astra" and g.round == 2:
                data = {"action": "chat", "target": g.seat["deepseek"]}
            else:
                messages = {
                    "astra": "先听听最后一个改口的人。",
                    "claude": f"刚才替{g.human}号解释的人，自己还没回答。",
                    "gemini": "别急着跟票，我在等两个人对口供。",
                    "minimax": "犹豫也可以练习。",
                    "qwen": "把票交出去的人，自己就不用负责了？",
                }
                data = {"action": "letter", "text": messages[role]}
        elif t["kind"] == "chat":
            dialogue = [
                "你刚才在公屏只说了半句。你真打算跟票吗？",
                f"如果我说是，你会替我说服{g.human}号吗？",
                "我只答应听你讲。你得先给我一个理由。",
                "他私下催过我。要是我没答应，为什么又来找你？",
                "你知道这句可能有人在听吧？",
                "知道。所以我才点了那个名字，Claude。",
            ]
            data = {"text": "为什么改变判断？" if g.human in (seat, t["peer"]) else dialogue[t["line"] - 1]}
        elif t["kind"] == "final":
            statements = {
                "astra": "我不信谁说的‘大家都同意’。要投就自己站出来说。",
                "claude": f"我怀疑{g.human}号。刚才谁也没问你，你为什么先替自己辩护？",
                "gemini": f"我投{g.seat['astra']}号。你一直在问别人，自己的选择呢？",
                "minimax": "我还在等人把私下那句话，原封不动地搬上公屏。",
                "deepseek": "我不会拿别人的沉默当证据。你们尽管投，我保留这一票。",
                "qwen": "都急着给别人下结论。能不能先告诉我，投错了谁负责？",
            }
            data = {"text": statements[role]}
        elif t["kind"] == "vote":
            one = {"claude": g.human, "gemini": g.seat["astra"]}
            two = {"astra": g.seat["claude"], "claude": g.seat["minimax"], "minimax": g.seat["astra"]}
            data = {"target": {1: one, 2: two, 3: {}}[g.round].get(role)}
        elif t["kind"] == "pk_speech":
            data = {"text": "如果我真藏着什么，为什么还要站出来得罪你们？"}
        elif t["kind"] == "pk_vote":
            if g.round == 3:
                data = {"target": seat % 7 + 1}
            elif g.round == 2 and role == "qwen":
                data = {"target": g.seat["claude"]}
            else:
                data = {"target": g.seat["astra"]}
        elif t["kind"] == "cache":
            data = {"text": "缓存标记仅复盘可见"}
        else:
            data = {"target": g.human}
        used.add(t["kind"])
        await tool(client, clients[role], t["tool"], {"turn_id": t["id"], **data})
    return used


async def test_real_browser_human_three_rounds_chats_eavesdrop_letter_abstention_pk_reset_and_review(
    tmp_path,
):
    async with live_host(tmp_path) as (addr, host, c), headless() as browser:
        templates = await prepare(c, AI)
        page = await browser.new_page(viewport={"width": 1366, "height": 768}, reduced_motion="reduce")
        issues = observe(page)
        await page.add_init_script("""window.addEventListener('DOMContentLoaded', () => {
          window.wipes=0;window.headings=[];
          new MutationObserver(ms=>{for(const m of ms)if(!m.target.hidden){window.wipes++;window.headings.push(m.target.innerText)}})
            .observe(document.querySelector('#transition'),{attributes:true,attributeFilter:['hidden']});
        })""")
        await page.goto(addr + "/#key=" + host.control_key)
        await page.click("#start")
        await page.wait_for_selector("#orbit .orb")
        assert await page.locator(".orb").count() == 7
        assert await page.locator("[data-page=studio]").is_disabled()
        assert await page.locator("[data-page=review]").is_disabled()
        g = host.active.game
        job = asyncio.create_task(opponents(c, host, templates["clients"]))
        try:
            target = g.seat["deepseek"]
            commit = await page.inner_text("#hash-copy code")
            for n, kind in enumerate(["chat", "eavesdrop", "letter"], 1):
                await page.wait_for_selector('textarea[data-max="200"]')
                assert not await page.locator("[name=thought]").count()
                assert await page.inner_text(".round-id b") == f"0{n}"
                if n == 1:
                    await page.set_viewport_size({"width": 390, "height": 844})
                    await page.wait_for_timeout(100)
                    points = await page.locator(".orb").evaluate_all(
                        "xs=>xs.map(x=>x.getBoundingClientRect().x+'-'+x.getBoundingClientRect().y)"
                    )
                    assert len(set(points)) == 7
                    await page.set_viewport_size({"width": 1366, "height": 768})
                    await page.fill("[name=text]", "🪐" * 200 + "，。！？")
                    assert "200 / 200" in await page.inner_text(".count")
                    assert await page.locator("#turn-form").evaluate("e=>e.checkValidity()")
                    await page.fill("[name=text]", "🪐" * 201)
                    assert "201 / 200" in await page.inner_text(".count")
                    assert not await page.locator("#turn-form").evaluate("e=>e.checkValidity()")
                    await page.click("#rules")
                    await page.keyboard.press("Escape")
                assert "Claude" not in await page.inner_text("#app")
                await page.fill("[name=text]", "我会主动承认犹豫，刚才谁先改了口？")
                await page.locator("[name=text]").press("Control+Enter")
                await page.wait_for_selector(".action-modes")
                await page.locator(f'.action-modes label:has([value="{kind}"])').click()
                if kind == "letter":
                    assert "0 / 30" in await page.inner_text("#turn-form .count")
                    await page.fill("[name=text]", "先听另一个人的解释。")
                else:
                    await page.locator(f'#choice label:has([value="{target}"])').click()
                await page.click("#turn-form [type=submit]")
                for i in range(3):
                    await page.wait_for_selector("#timer")
                    await page.wait_for_function(
                        "i=>document.querySelector('.channel-info')?.innerText.includes('第 '+(i+1)+' / 3')",
                        arg=i,
                    )
                    assert "s" in await page.inner_text("#timer")
                    if n == 1 and i == 0:
                        before = host.active.game.turns[g.human].id
                        await page.reload()
                        await page.wait_for_selector("#timer")
                        assert host.active.game.turns[g.human].id == before
                        assert await page.inner_text("#hash-copy code") == commit
                    assert "0 / 150" in await page.inner_text("#turn-form .count")
                    if n == 2:
                        assert not await page.locator("#wire-info").count()
                    if n == 3 and i == 0:
                        await snapshot(page, "11_chat")
                    await page.fill("#turn-form [name=text]", "我还想听一条新证据。")
                    await page.click("#turn-form [type=submit]")
                    await page.wait_for_function(
                        "i=>!document.querySelector('#timer')||!document.querySelector('.channel-info')?.innerText.includes('第 '+(i+1)+' / 3')",
                        arg=i,
                    )
                await page.wait_for_selector('#turn-form textarea[placeholder*="投票前"]')
                assert "0 / 250" in await page.inner_text("#turn-form .count")
                if n == 2:
                    assert await page.locator("#popup .wire-line").count() == 6
                    assert "名字，Claude" in await page.inner_text("#popup")
                    assert "缓存标记仅复盘可见" not in await page.inner_text("#app")
                while await page.locator("#popup:visible button").count():
                    await page.locator("#popup:visible button").first.click()
                if n == 2:
                    await page.click("#wire-info")
                    await snapshot(page, "14_wire")
                    assert await page.locator("#modal .wire-line").count() == 6
                    assert "名字，Claude" in await page.inner_text("#modal")
                    await page.keyboard.press("Escape")
                await page.click("#letters")
                assert "匿名者" in await page.inner_text("#modal")
                if n == 3:
                    assert "先听另一个人的解释" in await page.inner_text("#modal")
                await page.keyboard.press("Escape")
                await page.click("#chat-info")
                assert await page.locator("#modal .whisper").count() == 6
                await page.keyboard.press("Escape")
                await page.fill("#turn-form [name=text]", "愿意承担这张票的后果。")
                await page.click("#turn-form [type=submit]")
                await page.wait_for_selector(".abstain")
                assert await page.locator(".choose input").count() == 7
                assert await page.inner_text("#hash-copy code") == commit
                await page.click(".abstain")
                await snapshot(page, f"12_vote{n}")
                await page.click("#turn-form [type=submit]")
                await page.wait_for_selector(".pk-alert")
                assert "平票 PK" in await page.inner_text(".pk-alert")
                assert "弃票" in await page.inner_text("#transcript")
                assert not await page.locator(".abstain").count()
                if n == 1:
                    await page.wait_for_selector("textarea[data-max='250']")
                    assert "绝命拉票" in await page.inner_text("#turn-form")
                    await page.fill("#turn-form textarea", "投我之前，想想是谁先替我回答的。")
                    if await page.is_visible("#jump-down"):
                        await page.click("#jump-down")
                    await snapshot(page, "13_pk")
                else:
                    await page.wait_for_selector(".choose")
                    assert "禁止弃票" in await page.inner_text("#turn-form")
                    expected = (
                        {g.seat[r] for r in ("astra", "claude", "minimax")}
                        if n == 2
                        else set(SEATS) - {g.human}
                    )
                    values = await page.locator(".choose input").evaluate_all(
                        "els=>els.map(e=>Number(e.value))"
                    )
                    assert set(values) == expected
                    choice = g.seat["claude"] if n == 2 else g.human % 7 + 1
                    await page.click(f'.choose label:has([name=target][value="{choice}"])')
                await page.click("#turn-form [type=submit]")
            await page.wait_for_selector("[data-review]")
            assert len(await job) == 9
            assert g.eliminations == [g.seat["astra"], None, None]
            assert "无人出局 · 强制格式化重启" in await page.evaluate("() => window.headings.at(-1)")
            assert g.finished and g.winner == "human"
            assert await page.evaluate("() => window.wipes") == 2
            assert await page.locator("[data-page=review]").is_enabled()
            await page.click("[data-review]")
            await page.wait_for_selector("#events .event-row")
            assert "精准认主" in await page.inner_text(".identities")
            await page.click('[data-tag="sector"]')
            assert "坏扇区" in await page.inner_text("#event-detail")
            ref = await page.locator("#event-detail [data-source]").last.get_attribute("data-source")
            await page.locator("#event-detail [data-source]").last.click()
            assert "投给" in await page.inner_text("#event-detail")
            assert f"#{int(ref):03}" in await page.inner_text(".event-row.chosen")
            await page.fill("#locate input", "1")
            await page.click("#locate button")
            assert "开场承诺" in await page.inner_text("#event-detail")
            await page.click('[data-tag=""]')
            await page.select_option("#round-filter", "3")
            await page.select_option("#kind-filter", "private")
            await page.locator('.event-row:has-text("加密私聊")').first.click()
            await page.click("#event-detail .source-fold summary")
            assert await page.locator("#event-detail .source-fold p").count() == 6
            await page.click('[data-tag=""]')
            await page.click('[data-tag="wire"]')
            assert await page.locator("#event-detail .wire-line").count() == 6
            await page.click('[data-tag="pk"]')
            await page.locator('.event-row:has-text("裁决")').last.click()
            assert "无人出局" in await page.inner_text("#event-detail")
            assert await page.locator("#event-detail .ballot-table").count() == 2
            await page.click("#hash-check")
            await page.wait_for_selector("#audit-result.ok")
            assert "无人出局" in await page.inner_text("#audit-result")
            assert await page.input_value("#source-hash") == commit
            assert not issues, issues
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            await page.close()
