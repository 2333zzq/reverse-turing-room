import asyncio
import json
import os
import socket
import sys
from urllib.parse import urlsplit

import httpx
import pytest


@pytest.mark.live
@pytest.mark.parametrize("batch", [False, True] if os.name == "nt" else [False])
async def test_real_entrypoint_graceful_shutdown_releases_socket(batch, tmp_path):
    cmd = ["cmd.exe", "/d", "/c", "start.bat"] if batch else [sys.executable, "run.py"]
    p = await asyncio.create_subprocess_exec(
        *cmd,
        "--no-browser",
        "--stop-on-eof",
        "--port",
        "0",
        "--data-dir",
        str(tmp_path),
        env={**os.environ, "PYTHONUTF8": "1"},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(18):
            first = await p.stdout.readline()
            assert b"V2.3" in first
            address = (await p.stdout.readline()).decode().strip()
            parsed = urlsplit(address)
            key = parsed.fragment.removeprefix("key=")
            assert parsed.hostname == "127.0.0.1" and len(key) > 32
            async with httpx.AsyncClient(
                base_url=address.split("#")[0], trust_env=False, headers={"X-Studio-Key": key}
            ) as client:
                html = await client.get("/")
                assert html.status_code == 200 and "反向图灵审讯室" in html.text and key not in html.text
                assert (await client.post("/api/studio/rehearse", json={"count": 3})).is_success
                while True:
                    data = (await client.get("/api/studio/rehearse")).json()
                    if data["status"] == "done":
                        break
                    assert not data.get("error")
                    await asyncio.sleep(0.08)
                path = "/api/replays/" + data["report"]["games"][0]["id"]
                assert (await client.get(path + "/verify")).json()["valid"]
                assert "镜头建议" in (await client.get(path + "/export/md")).text
                raw = await client.get(path + "/export/json")
                assert "sha256" in json.loads(raw.content)
                init = await client.post("/api/studio/start")
                assert (await client.get("/api/fog/state")).json()["id"] == init.json()["id"]
                assert (await client.get("/api/replays/" + init.json()["id"])).status_code == 403
    finally:
        p.stdin.close()
        await p.wait()
        err = await p.stderr.read()
    assert p.returncode == 0 and not err, err
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as check:
        check.settimeout(0.5)
        assert check.connect_ex((parsed.hostname, parsed.port)) != 0
    assert not list(tmp_path.glob("*.tmp"))
