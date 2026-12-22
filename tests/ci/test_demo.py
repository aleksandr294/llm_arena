import importlib.util
import io
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "demo", ROOT / "scripts" / "demo.py"
)
assert spec and spec.loader
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)

ENV = {"DEMO_EMAIL": "a@example.com", "DEMO_PASSWORD": "secret-pass-123"}


def target(provider: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "provider": provider,
        "model": f"{provider}-m",
        "counts": {"total": 4, "succeeded": 4},
        "error_kinds": {},
        "latency": {"mean_ms": 850.0},
        "tokens": {"total_tokens": {"total": 120}},
        "evaluators": [{"pass_rate": 0.75}],
        "cost": {"priced": False},
    }
    base.update(over)
    return base


class FakeApi:
    def __init__(
        self,
        comparison: dict[str, Any] | None = None,
        fail_on: str | None = None,
        finishes_after: int = 2,
    ) -> None:
        self.calls: list[tuple[str, str]] = []
        self.token: str | None = None
        self.fail_on = fail_on
        self.polls = 0
        self.finishes_after = finishes_after
        self.comparison = comparison or {
            "targets": [target("openai"), target("anthropic")]
        }

    def set_token(self, token: str) -> None:
        self.token = token

    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any:
        self.calls.append((method, path))
        if self.fail_on and path.startswith(self.fail_on):
            raise demo.DemoError("boom")
        if path == "/auth/login":
            return {"access_token": "tok"}
        if path in ("/datasets", "/experiments"):
            return {"id": "id-1"}
        if path.endswith("/summary") and "evaluations" not in path:
            self.polls += 1
            done = self.polls >= self.finishes_after
            return {
                "finished": done,
                "counts": {
                    "total": 8,
                    "succeeded": 8 if done else 3,
                    "failed": 0,
                },
            }
        if path.endswith("/evaluations/summary"):
            return {"unevaluated_results": 0}
        if path.endswith("/comparison"):
            return self.comparison
        return {}


def run(
    api: Any, argv: list[str], env: dict[str, str] | None = None
) -> tuple[int, str]:
    out = io.StringIO()
    code = demo.main(
        argv,
        env=ENV if env is None else env,
        out=out,
        api=api,
        ask=lambda _: "yes",
        sleep=lambda _: None,
        tty=True,
    )
    return code, out.getvalue()


# ------------------------------------------------------------ formatting


def test_format_helpers() -> None:
    assert demo.fmt_ms(None) == "unknown"
    assert demo.fmt_ms(850.4) == "850 ms"
    assert demo.fmt_ms(2500) == "2.5 s"
    assert demo.fmt_rate(0.75) == "75%"
    assert demo.fmt_rate(None) == "n/a"
    assert demo.fmt_int(None) == "unknown"


def test_cost_unknown_unless_priced() -> None:
    assert demo.fmt_cost({"priced": False}) == "unknown"
    assert demo.fmt_cost(None) == "unknown"
    cost = {"priced": True, "estimated_cost": "0.0004", "currency": "USD"}
    assert demo.fmt_cost(cost) == "~0.0004 USD"


def test_progress_line() -> None:
    line = demo.progress_line({"total": 8, "succeeded": 4, "failed": 0})
    assert "4 of 8" in line
    assert line.count("#") == 10


def test_report_lists_each_model_without_json() -> None:
    text = "\n".join(
        demo.render_report({"targets": [target("openai"), target("anthropic")]})
    )
    assert "openai / openai-m" in text
    assert "Correct answers" in text and "75%" in text
    assert "850 ms" in text and "120" in text
    assert "{" not in text


def test_missing_keys_detects_authentication_failures() -> None:
    bad = target(
        "openai",
        counts={"total": 4, "failed": 4},
        error_kinds={"authentication": 4},
    )
    assert demo.missing_keys({"targets": [bad, target("anthropic")]}) == [
        "openai"
    ]


# ---------------------------------------------------------------- flow


def test_full_flow_prints_steps_and_table() -> None:
    api = FakeApi()
    code, text = run(api, ["--yes"])
    assert code == 0
    assert api.token == "tok"
    for marker in ("[1/6]", "[6/6]", "COST WARNING", "RESULTS", "Done."):
        assert marker in text
    assert ("POST", "/experiments/id-1/start") in api.calls
    assert api.calls.count(("POST", "/datasets/id-1/cases")) == 4


def test_declined_cost_creates_nothing() -> None:
    api = FakeApi()
    out = io.StringIO()
    code = demo.main(
        [],
        env=ENV,
        out=out,
        api=api,
        ask=lambda _: "no",
        sleep=lambda _: None,
        tty=True,
    )
    assert code == 0
    assert "Nothing was created" in out.getvalue()
    assert ("POST", "/datasets") not in api.calls


def test_no_terminal_without_yes_is_explained() -> None:
    out = io.StringIO()
    code = demo.main(
        [], env=ENV, out=out, api=FakeApi(), sleep=lambda _: None, tty=False
    )
    assert code == 1
    assert "--yes" in out.getvalue()


# -------------------------------------------------------------- errors


def test_missing_credentials_explained() -> None:
    code, text = run(FakeApi(), ["--yes"], env={})
    assert code == 2
    assert "DEMO_EMAIL" in text and "Traceback" not in text


def test_api_error_is_a_message_not_a_traceback() -> None:
    code, text = run(FakeApi(fail_on="/auth"), ["--yes"])
    assert code == 1
    assert "Cannot continue: boom" in text


def test_missing_provider_key_reported() -> None:
    bad = target(
        "anthropic",
        counts={"total": 4, "failed": 4},
        error_kinds={"authentication": 4},
    )
    api = FakeApi({"targets": [target("openai"), bad]})
    code, text = run(api, ["--yes"])
    assert code == 1
    assert "ANTHROPIC_API_KEY" in text


def test_timeout_mentions_worker() -> None:
    api = FakeApi(finishes_after=10**9)
    code, text = run(api, ["--yes", "--timeout", "0"])
    assert code == 1
    assert "worker" in text


def test_unreachable_api_explained() -> None:
    # Port 9 on loopback refuses connections.
    code, text = run(
        None, ["--yes"], env={**ENV, "DEMO_API_URL": "http://127.0.0.1:9"}
    )
    assert code == 1
    assert "Cannot reach the API" in text and "Traceback" not in text


def test_bad_url_scheme_rejected() -> None:
    code, text = run(None, ["--yes"], env={**ENV, "DEMO_API_URL": "file:///x"})
    assert code == 1
    assert "http://" in text


@pytest.mark.parametrize(
    ("code", "word"), [(401, "login"), (429, "rate"), (500, "500")]
)
def test_http_messages(code: int, word: str) -> None:
    assert word in demo._http_message(code, "/x")
