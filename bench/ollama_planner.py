"""Three fixed planner probes on a disposable local Ollama. Never pulls a model.

Start Ollama with OLLAMA_KEEP_ALIVE=0 and qwen3:1.7b already installed.
Run this script from the same environment with --out pointing to a new CSV.
Nothing from the desktop, user's configuration or prompts is used.
"""
import argparse
import csv
import os
import tempfile
import time
from pathlib import Path


def measure(out):
    import httpx
    from jester_core import budget, config
    from jester_core.providers.base import Message
    from jester_core.providers.router import Router
    from jester_desktop import local_install

    model = local_install.SMALL
    cfg = config.load()
    if not local_install._standard(cfg):
        raise SystemExit("This benchmark needs the standard local Ollama endpoint.")
    with httpx.Client(timeout=5, trust_env=False) as client:
        if not local_install._present(client, model):
            raise SystemExit("Install the pinned Qwen3 1.7B in the test instance first.")
    cfg.roles["planner"] = ["ollama:" + model.name]
    router = Router(cfg)
    router.budget = budget.Budget(cfg.limits, task_limited=False)
    try:
        with out.open("x", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(["run", "seconds", "client_cpu_s", "tokens_in", "tokens_out", "ok", "usd"])
            failed = 0
            for i in range(3):
                start, cpu = time.monotonic(), time.process_time()
                try:
                    got = router.complete("planner", [Message("user", "Reply only with OK.")],
                                          max_tokens=96, temperature=0, chain=[("ollama", model.name)])
                    ok = got.response.text.strip().upper().rstrip(".") == "OK"
                    usage = got.response.usage
                    metrics = [usage.tokens_in, usage.tokens_out, int(ok), got.cost_usd]
                except Exception:
                    metrics = ["", "", 0, ""]
                    ok = False
                writer.writerow([i, round(time.monotonic() - start, 5), round(time.process_time() - cpu, 5), *metrics])
                stream.flush()
                failed += not ok
        return int(bool(failed))
    finally:
        router.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(JESTER_HOME=home, JESTER_CONFIG=str(Path(home) / "settings.toml"))
        raise SystemExit(measure(args.out))
