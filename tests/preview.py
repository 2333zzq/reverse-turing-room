"""Capture the actual local site against a disposable host. No production settings touched."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from .support import headless, live_host

OUT = Path(".local/qa")


async def render():
    OUT.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as d:
        async with live_host(Path(d)) as (address, host, _client), headless() as browser:
            page = await browser.new_page(viewport={"width": 1536, "height": 864}, reduced_motion="reduce")
            page.on("pageerror", lambda error: print("pageerror", error))
            page.on(
                "console",
                lambda msg: print(msg.type, msg.text[:160]) if msg.type in ("warning", "error") else None,
            )
            page.set_default_timeout(4500)
            await page.goto(address + "/#key=" + host.control_key)

            async def capture(name, full=False):
                await page.wait_for_timeout(400)
                print(
                    name,
                    await page.evaluate(
                        "() => [innerWidth, innerHeight, document.body.scrollWidth,document.body.scrollHeight]"
                    ),
                )
                await page.screenshot(path=OUT / (name + ".png"), full_page=full)

            await page.wait_for_selector("#start")
            await capture("01_lobby")
            await page.click('[data-page="review"]')
            await page.click("#example")
            await page.wait_for_selector(".event-row.chosen")
            await page.set_viewport_size({"width": 1536, "height": 1180})
            await page.click('[data-tag="pk"]')
            await page.locator('.event-row:has-text("裁决")').last.click()
            await page.wait_for_selector("#event-detail .ballot-table")
            await capture("04_sample_review", True)
            await page.click('[data-page="fog"]')
            await page.set_viewport_size({"width": 1536, "height": 864})
            await page.click("#practice")
            await page.wait_for_selector("#run-batch")
            await page.click("#run-batch")
            await page.wait_for_selector("[data-game]")
            await capture("02_report", True)
            await page.locator("[data-game]").first.click()
            await page.wait_for_selector("[data-event]")
            await page.click('[data-tag="hunt"]')
            await capture("03_review", True)
            await page.click('[data-page="studio"]')
            await page.wait_for_selector("#save-btn")
            await capture("04_setup", True)
            await page.click("#preset")
            await capture("05_api", True)
            await page.click("#local")
            await page.fill("[name=pace]", "25")
            await page.click("#save-start")
            await page.wait_for_selector("[name=text]")
            await capture("06_opening")
            await page.fill("[name=text]", "不按。只剩我自己，以后我说的话谁还会听？")
            await page.click("#turn-form [type=submit]")
            await page.wait_for_selector(".action-modes")
            await capture("07_shadow")
            await page.set_viewport_size({"width": 1366, "height": 768})
            await capture("08_compact")
            await page.set_viewport_size({"width": 390, "height": 844})
            await capture("09_mobile", True)
            await page.click("#leave")
            await page.click("#abort")
            await page.wait_for_selector("#start")
            await capture("10_mobile_lobby", True)
            await page.close()


if __name__ == "__main__":
    asyncio.run(render())
