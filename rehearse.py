"""Run a local-only rehearsal, without loading the recording host's keys or opening a port."""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
from datetime import datetime
from pathlib import Path

from backend.config import ROOT, Settings, atomic_json
from backend.host import Studio
from backend.review import screenplay
from backend.rules import COVERS
from verify import audit


async def run_rehearsal(output: Path, count: int, limit=15, rollback=False, cover="Kimi"):
    if not 1 <= count <= 5:
        raise ValueError("count")
    cfg = Settings(
        human_mode="ai_standin",
        enable_mystery_box=False,
        pace_ms=0,
        deepseek_cache_limit=limit,
        enable_human_rollback_card=rollback,
        human_cover=cover,
    )
    folder = output.resolve() / (datetime.now().strftime("rehearsal-%Y%m%d-%H%M%S-") + secrets.token_hex(4))
    folder.mkdir(parents=True, exist_ok=False)
    host = Studio(folder)
    host.config.current = cfg
    try:
        host.rehearse(count, configured=False)
        async with asyncio.timeout(60):
            await host.batch
        status = host.batch_view()
        if status["status"] != "done" or status.get("archive_error"):
            raise RuntimeError("BATCH_INCOMPLETE")
        report = status["report"]
        for row in report["games"]:
            rec = host.load(row["id"])
            if not audit(rec)["valid"]:
                raise RuntimeError("AUDIT_FAILED")
            (folder / (rec["id"] + ".md")).write_text(screenplay(rec), encoding="utf-8")
        report["settings"] = {
            "human_cover": cover,
            **cfg.char_limits(),
            "deepseek_cache_limit": limit,
            "enable_human_rollback_card": rollback,
            "mode": "mock_ai",
        }
        atomic_json(folder / "report.json", report)
        return folder, report
    finally:
        await host.stop()


def main():
    p = argparse.ArgumentParser(description="离线彩排 1～5 局，七席本地模拟，自动验算及导出。")
    p.add_argument("--count", type=int, choices=range(1, 6), default=3, help="彩排局数，默认 3")
    p.add_argument(
        "--output", type=Path, default=ROOT / ".local" / "batches", help="每次在此目录下新建独立批次"
    )
    p.add_argument("--cache-limit", type=int, default=15, help="缓存字数 1～80，默认 15")
    p.add_argument("--rollback", action="store_true", help="启用首次命中人类时的备用回滚卡")
    p.add_argument("--cover", choices=COVERS, default="Kimi", help="人类掩护名")
    args = p.parse_args()
    if not 1 <= args.cache_limit <= 80:
        p.error("缓存字数必须在 1～80 之间")
    try:
        folder, report = asyncio.run(
            run_rehearsal(args.output, args.count, args.cache_limit, args.rollback, args.cover)
        )
    except KeyboardInterrupt:
        return 130
    except (RuntimeError, OSError, TimeoutError):
        print("彩排未完成，请检查写入权限和运行环境。", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n已验算 {report['total']} 局，分镜与报告保存在 {folder}")
    print(f'打开剪辑台　"{sys.executable}" run.py --data-dir "{folder}"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
