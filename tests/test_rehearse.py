import json
import subprocess
import sys
from pathlib import Path

import pytest

from backend.host import Studio
from backend.review import rehearsal_report
from rehearse import run_rehearsal
from verify import audit


@pytest.mark.parametrize("count", [1, 5])
async def test_offline_rehearsal_isolated_from_existing_config(count, tmp_path):
    (tmp_path / "config.local.json").write_text("invalid private config", encoding="utf-8")
    folder, data = await run_rehearsal(tmp_path, count, 22, True, "豆包")
    assert json.loads((folder / "report.json").read_bytes()) == data
    assert not (folder / "config.local.json").exists()
    assert len(list(folder.glob("*.md"))) == count
    host = Studio(folder)
    records = [host.load(row["id"]) for row in data["games"]]
    assert rehearsal_report(records) == {k: v for k, v in data.items() if k != "settings"}
    for rec in records:
        assert audit(rec)["valid"]
        assert rec["rehearsal"] and {p["mode"] for p in rec["result"]["players"]} == {"mock_ai", "ai_standin"}
        cfg = json.loads(rec["original"])
        assert (
            cfg["deepseek_cache_limit"] == 22
            and cfg["enable_human_rollback_card"]
            and cfg["human_cover"] == "豆包"
        )
        assert rec["sha256"] in (folder / (rec["id"] + ".md")).read_text(encoding="utf-8")
    assert (tmp_path / "config.local.json").read_text(encoding="utf-8") == "invalid private config"
    await host.stop()


def test_offline_runner_cli(tmp_path):
    cmd = [sys.executable, str(Path("rehearse.py").resolve()), "--output", str(tmp_path), "--count"]
    assert subprocess.run([*cmd, "1"], check=True, capture_output=True, timeout=20).returncode == 0
    assert len(list(tmp_path.glob("*/report.json"))) == 1
    for opts in [["0"], ["6"], ["2", "--cache-limit", "99"]]:
        assert subprocess.run([*cmd, *opts], check=False, capture_output=True, timeout=20).returncode == 2
    assert len(list(tmp_path.glob("*/report.json"))) == 1
