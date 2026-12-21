"""Screenshots stay in memory by default, saved ones hide password fields, and old task logs are deleted."""
import os
import time

from PIL import Image

from jester_core import config as jconfig
from jester_core import log as jlog


def test_screenshots_are_off_by_default(tmp_path):
    cfg = jconfig.load(tmp_path / "none.toml")
    assert cfg.log["screenshots"] is False and cfg.log["keep_days"] == 7
    lg = jlog.StepLogger("t1", tmp_path)
    assert lg.screenshot(1, Image.new("RGB", (40, 30), "white")) is None
    assert not list((tmp_path / "t1").glob("*.jpg"))
    lg.close()


def test_saved_screenshot_blacks_out_password_fields(tmp_path):
    lg = jlog.StepLogger("t2", tmp_path, screenshots=True)
    name = lg.screenshot(1, Image.new("RGB", (100, 60), "white"), hide=[(10, 10, 30, 12)])
    lg.close()
    img = Image.open(tmp_path / "t2" / name).convert("L")
    assert img.getpixel((25, 16)) < 40          # inside the password field: black
    assert img.getpixel((80, 45)) > 215         # elsewhere: untouched


def test_old_task_logs_are_pruned(tmp_path):
    old, new, other = tmp_path / "old", tmp_path / "new", tmp_path / "not-a-log"
    for d in (old, new, other):
        d.mkdir()
    (old / "steps.jsonl").write_text("{}\n")
    (old / "step001.jpg").write_bytes(b"x")
    (new / "steps.jsonl").write_text("{}\n")
    ten_days = time.time() - 10 * 86400
    os.utime(old, (ten_days, ten_days))
    os.utime(other, (ten_days, ten_days))
    assert jlog.prune(tmp_path, keep_days=0) == 0       # 0 keeps everything
    assert jlog.prune(tmp_path, keep_days=7) == 1
    assert not old.exists() and new.exists() and other.exists()
