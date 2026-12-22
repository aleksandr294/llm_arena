"""One-command demo of LLM Arena through its public HTTP API.

Usage: ``python scripts/demo.py [--yes]`` (or ``make demo``)

The API and the worker must run (see README). Settings come from the
environment: ``DEMO_API_URL`` (default http://127.0.0.1:8000), ``DEMO_EMAIL``
and ``DEMO_PASSWORD`` of an existing user. The script creates a small dataset,
runs an experiment on two cheap models, waits for the worker and prints the
progress and a result table. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, Protocol, TextIO

DEFAULT_URL = "http://127.0.0.1:8000"
OPENAI_MODEL = "gpt-4o-mini"
ANTHROPIC_MODEL = "claude-haiku-4-5"
WIDTH = 60

# (question, exact expected answer)
CASES: tuple[tuple[str, str], ...] = (
    ("What is the capital of France?", "Paris"),
    ("What is 12 multiplied by 12?", "144"),
    ("Which planet is known as the Red Planet?", "Mars"),
    ("What is the chemical symbol for water?", "H2O"),
)
PROMPT = (
    "Reply with only the answer: one word or number, no punctuation, "
    "no explanation.\n\n{{input}}"
)
MAX_TOKENS = 20


class DemoError(Exception):
    """A problem explained to the user in plain words."""


class ApiLike(Protocol):
    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any: ...

    def set_token(self, token: str) -> None: ...


# ---------------------------------------------------------------- output


def say(text: str = "", out: TextIO | None = None) -> None:
    print(text, file=out or sys.stdout, flush=True)


def banner(text: str) -> str:
    line = "=" * WIDTH
    return f"\n{line}\n  {text}\n{line}"


def step(number: int, total: int, text: str) -> str:
    return f"\n[{number}/{total}] {text}"


def fmt_ms(value: float | None) -> str:
    if value is None:
        return "unknown"
    if value >= 1000:
        return f"{value / 1000:.1f} s"
    return f"{value:.0f} ms"


def fmt_int(value: int | None) -> str:
    return "unknown" if value is None else str(value)


def fmt_rate(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def fmt_cost(cost: dict[str, Any] | None) -> str:
    """Estimated cost, or unknown: a missing price is never invented."""
    if not cost or not cost.get("priced"):
        return "unknown"
    if cost.get("estimated_cost") is None:
        return "unknown"
    return f"~{cost['estimated_cost']} {cost.get('currency') or ''}".strip()


def format_table(rows: list[tuple[str, str]], width: int = 24) -> list[str]:
    return [f"  {label:<{width}}{value}" for label, value in rows]


def render_target(target: dict[str, Any]) -> list[str]:
    counts = target.get("counts", {})
    total = counts.get("total", 0)
    ok = counts.get("succeeded", 0)
    evaluators = target.get("evaluators") or []
    pass_rate = evaluators[0].get("pass_rate") if evaluators else None
    tokens = (target.get("tokens") or {}).get("total_tokens") or {}
    latency = target.get("latency") or {}
    lines = [
        "",
        f"  {target['provider']} / {target['model']}",
        "  " + "-" * (WIDTH - 2),
    ]
    lines += format_table(
        [
            ("Answered", f"{ok} of {total}"),
            ("Correct answers", fmt_rate(pass_rate)),
            ("Average latency", fmt_ms(latency.get("mean_ms"))),
            ("Tokens used", fmt_int(tokens.get("total"))),
            ("Estimated cost", fmt_cost(target.get("cost"))),
        ]
    )
    return lines


def render_report(comparison: dict[str, Any]) -> list[str]:
    lines = [banner("RESULTS")]
    for target in comparison.get("targets", []):
        lines += render_target(target)
    lines.append("")
    lines.append(
        "  Latency and tokens are measured; cost is an estimate "
        "(unknown without a pricing file)."
    )
    return lines


def missing_keys(comparison: dict[str, Any]) -> list[str]:
    """Providers where every call failed authentication."""
    names = []
    for target in comparison.get("targets", []):
        kinds = target.get("error_kinds") or {}
        total = (target.get("counts") or {}).get("total", 0)
        if total and kinds.get("authentication", 0) == total:
            names.append(str(target["provider"]))
    return names


def progress_line(counts: dict[str, Any]) -> str:
    total = counts.get("total", 0)
    done = counts.get("succeeded", 0) + counts.get("failed", 0)
    done += counts.get("cancelled", 0)
    filled = int(20 * done / total) if total else 0
    bar = "#" * filled + "." * (20 - filled)
    return f"  [{bar}] {done} of {total} answers received"


# ------------------------------------------------------------------- API


class Api:
    """Minimal JSON client; every failure becomes a ``DemoError``."""

    def __init__(self, base_url: str, timeout: float = 15.0) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise DemoError(
                "DEMO_API_URL must start with http:// or https://, "
                f"got {base_url!r}."
            )
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._token: str | None = None

    def set_token(self, token: str) -> None:
        self._token = token

    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any:
        url = f"{self.base_url}/api/v1{path}"
        data = json.dumps(body).encode() if body is not None else None
        # Scheme is checked in __init__, so file: and others are impossible.
        req = urllib.request.Request(  # noqa: S310 - http(s) only
            url, data=data, method=method
        )
        req.add_header("Content-Type", "application/json")
        if self._token:
            req.add_header("Authorization", f"Bearer {self._token}")
        try:
            with urllib.request.urlopen(  # noqa: S310 - http(s) only
                req, timeout=self.timeout
            ) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raise DemoError(_http_message(exc.code, path)) from None
        except (urllib.error.URLError, OSError):
            raise DemoError(
                f"Cannot reach the API at {self.base_url}.\n"
                "  Start it first (see README): docker compose up -d "
                "postgres rabbitmq,\n  alembic upgrade head, "
                "python main.py API and the worker.\n"
                "  Or set DEMO_API_URL to where it runs."
            ) from None
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            raise DemoError(
                f"The API returned an unreadable reply ({path})."
            ) from None


def _http_message(code: int, path: str) -> str:
    if code == 401:
        return (
            "The API rejected the login. Check DEMO_EMAIL and "
            "DEMO_PASSWORD (an existing user, e.g. the superadmin)."
        )
    if code == 429:
        return "The API is rate limiting requests; try again in a minute."
    return f"The API answered HTTP {code} for {path}."


# ------------------------------------------------------------------ flow


def warning_text(models: list[str], cases: int) -> list[str]:
    return [
        banner("COST WARNING"),
        f"  This demo sends {cases * len(models)} PAID requests "
        "to real LLM providers:",
        *[f"    - {m}" for m in models],
        "  They are tiny, so the cost is usually far below 1 US cent,",
        "  but it is not zero and is billed to the server's API keys.",
    ]


def confirm(
    assume_yes: bool, ask: Callable[[str], str] = input, tty: bool = True
) -> bool:
    if assume_yes:
        return True
    if not tty:
        raise DemoError(
            "Paid requests need confirmation, but there is no terminal.\n"
            "  Run it again with --yes to accept the cost."
        )
    try:
        answer = ask("\n  Continue? Type yes to run the demo: ")
    except EOFError:
        return False
    return answer.strip().lower() in {"y", "yes"}


def wait_finished(
    api: ApiLike,
    experiment_id: str,
    timeout: float,
    out: TextIO,
    sleep: Callable[[float], None] = time.sleep,
    interval: float = 1.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last = ""
    while True:
        summary = api.request("GET", f"/experiments/{experiment_id}/summary")
        line = progress_line(summary["counts"])
        if line != last:
            say(line, out)
            last = line
        if summary["finished"]:
            return dict(summary)
        if time.monotonic() > deadline:
            raise DemoError(
                "Timed out waiting for the experiment. Is the worker "
                "running?\n  Start it: taskiq worker taskiq_app:broker "
                '--fs-discover --tasks-pattern "components/*/tasks.py"'
            )
        sleep(interval)


def wait_evaluated(
    api: ApiLike,
    experiment_id: str,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 20,
) -> None:
    """Best effort: judge answers, then wait a little for the worker."""
    api.request("POST", f"/experiments/{experiment_id}/evaluate")
    for _ in range(attempts):
        done = api.request(
            "GET", f"/experiments/{experiment_id}/evaluations/summary"
        )
        if done["unevaluated_results"] == 0:
            return
        sleep(1.0)


def experiment_body(
    dataset_id: str, name: str, models: list[tuple[str, str]]
) -> dict[str, Any]:
    return {
        "name": name,
        "dataset_id": dataset_id,
        "prompt_template": PROMPT,
        "config": {
            "targets": [{"provider": p, "model": m} for p, m in models],
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
            "max_attempts": 2,
        },
        "evaluator_config": {
            "evaluators": [
                {
                    "id": "correct",
                    "type": "exact_match",
                    "case_sensitive": False,
                }
            ]
        },
    }


def run_demo(
    api: ApiLike,
    email: str,
    password: str,
    models: list[tuple[str, str]],
    assume_yes: bool,
    out: TextIO,
    timeout: float = 120.0,
    ask: Callable[[str], str] = input,
    tty: bool = True,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    total = 6
    say(banner("LLM ARENA DEMO"), out)
    say("  Compare two models on a tiny quiz, end to end.", out)

    say(step(1, total, "Checking the API..."), out)
    api.request("GET", "/health/live")
    say("  API is up.", out)

    say(step(2, total, "Signing in..."), out)
    tokens = api.request(
        "POST", "/auth/login", {"email": email, "password": password}
    )
    api.set_token(tokens["access_token"])
    say(f"  Signed in as {email}.", out)

    for line in warning_text([f"{p}: {m}" for p, m in models], len(CASES)):
        say(line, out)
    if not confirm(assume_yes, ask, tty):
        say("\n  Cancelled. Nothing was created and nothing was charged.", out)
        return 0

    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    say(step(3, total, f"Creating a dataset of {len(CASES)} questions..."), out)
    dataset = api.request("POST", "/datasets", {"name": f"Demo quiz {stamp}"})
    for question, expected in CASES:
        api.request(
            "POST",
            f"/datasets/{dataset['id']}/cases",
            {"input": question, "expected_output": expected},
        )
    say(f"  {len(CASES)} questions added.", out)

    say(step(4, total, "Starting the experiment..."), out)
    experiment = api.request(
        "POST",
        "/experiments",
        experiment_body(dataset["id"], f"Demo {stamp}", models),
    )
    api.request("POST", f"/experiments/{experiment['id']}/start")
    say("  Queued. Waiting for the worker...", out)

    say(step(5, total, "Models are answering..."), out)
    wait_finished(api, experiment["id"], timeout, out, sleep)

    say(step(6, total, "Judging the answers..."), out)
    wait_evaluated(api, experiment["id"], sleep)
    comparison = api.request(
        "GET", f"/experiments/{experiment['id']}/comparison"
    )

    for line in render_report(comparison):
        say(line, out)
    bad = missing_keys(comparison)
    if bad:
        say("", out)
        for provider in bad:
            say(
                f"  {provider}: the server has no valid API key. Set "
                f"{provider.upper()}_API_KEY in .env and restart the "
                "API and worker.",
                out,
            )
        return 1
    say("\n  Done.", out)
    return 0


def main(
    argv: list[str] | None = None,
    env: dict[str, str] | None = None,
    out: TextIO | None = None,
    api: ApiLike | None = None,
    ask: Callable[[str], str] = input,
    sleep: Callable[[float], None] = time.sleep,
    tty: bool | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="LLM Arena demo")
    parser.add_argument("--yes", action="store_true", help="accept the cost")
    parser.add_argument("--openai-model", default=OPENAI_MODEL)
    parser.add_argument("--anthropic-model", default=ANTHROPIC_MODEL)
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)
    env = dict(os.environ) if env is None else env
    out = out or sys.stdout

    email, password = env.get("DEMO_EMAIL"), env.get("DEMO_PASSWORD")
    if not email or not password:
        say(
            "Missing login. Set DEMO_EMAIL and DEMO_PASSWORD to an "
            "existing user, for example:\n"
            "  python cli.py create-superadmin --email you@example.com\n"
            "  DEMO_EMAIL=you@example.com DEMO_PASSWORD=... make demo",
            out,
        )
        return 2
    models = [
        ("openai", args.openai_model),
        ("anthropic", args.anthropic_model),
    ]
    if tty is None:
        tty = sys.stdin is not None and sys.stdin.isatty()
    try:
        client = api or Api(env.get("DEMO_API_URL", DEFAULT_URL))
        return run_demo(
            client,
            email,
            password,
            models,
            args.yes,
            out,
            args.timeout,
            ask,
            tty,
            sleep,
        )
    except DemoError as exc:
        say(f"\n  Cannot continue: {exc}", out)
        return 1
    except KeyboardInterrupt:
        say("\n  Interrupted.", out)
        return 130


if __name__ == "__main__":
    sys.exit(main())
