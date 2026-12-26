"""Windows-friendly loopback entry point. No API keys, messages or seat tokens in logs."""

from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent


async def serve(options):
    import uvicorn

    from backend.app import create_app

    app = create_app(options.data_dir)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", options.port))
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}/#key={app.state.studio.control_key}"
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="critical",
            proxy_headers=False,
            access_log=False,
            ws="websockets-sansio",
            timeout_graceful_shutdown=4,
        )
        server = uvicorn.Server(config)

        async def ready():
            while not server.started and not server.should_exit:
                await asyncio.sleep(0.04)
            if server.started:
                print("反向图灵审讯室 V2.3 已就绪。Ctrl+C 关闭。请勿录入下方控制链接。", flush=True)
                print(url, flush=True)
                if not options.no_browser:
                    await asyncio.to_thread(webbrowser.open, url)
                if options.stop_on_eof:
                    # A supervising process may close its input pipe to request graceful shutdown.
                    await asyncio.to_thread(sys.stdin.buffer.read)
                    server.should_exit = True

        job = asyncio.create_task(ready())
        try:
            await server.serve(sockets=[sock])
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)


def main():
    parser = argparse.ArgumentParser(description="反向图灵审讯室 · 格式化轮回")
    parser.add_argument("--port", type=int, default=8722)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--stop-on-eof", action="store_true", help="由父进程关闭标准输入后优雅退出")
    parser.add_argument("--data-dir", type=Path, default=ROOT)
    opts = parser.parse_args()
    try:
        asyncio.run(serve(opts))
    except KeyboardInterrupt:
        return 0
    except ModuleNotFoundError:
        print("缺少依赖。请双击 start.bat 或用项目 .venv 安装 requirements.txt。")
        return 1
    except OSError:
        print("启动失败 [HOST_BIND]，请检查端口是否占用，或加 --port 0 自动选端口。")
        return 1
    except Exception:  # noqa: BLE001 - startup errors may contain secret configuration values
        print("启动失败 [HOST_SETUP]，请核对本地配置文件和依赖版本。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
