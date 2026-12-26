import asyncio
import socket
from contextlib import asynccontextmanager

import httpx
import uvicorn
from playwright.async_api import async_playwright

from backend.app import create_app


@asynccontextmanager
async def live_host(root):
    app = create_app(root)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        address = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=port,
                access_log=False,
                proxy_headers=False,
                ws="websockets-sansio",
                log_level="error",
                timeout_graceful_shutdown=2,
            )
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("startup failed")
                    await asyncio.sleep(0.02)
            async with httpx.AsyncClient(
                base_url=address,
                trust_env=False,
                timeout=20,
                headers={"X-Studio-Key": app.state.studio.control_key},
            ) as client:
                yield address, app.state.studio, client
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 12)


@asynccontextmanager
async def headless():
    async with async_playwright() as pw:
        for channel in ["chrome", "msedge", None]:
            try:
                browser = await pw.chromium.launch(channel=channel, headless=True)
                break
            except Exception:
                if channel is None:
                    raise
        try:
            yield browser
        finally:
            await browser.close()
