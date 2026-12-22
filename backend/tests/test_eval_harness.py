"""The Claude eval harness runs end to end with a stubbed interpreter (no network, no key)."""
import importlib.util
import json
import pathlib

from forge.ai import RuleInterpreter

spec = importlib.util.spec_from_file_location("eval_claude", pathlib.Path(__file__).parents[1] / "scripts/eval_claude.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


class StubLLM:
    """Stands in for LLMInterpreter: same interpret() shape, records usage."""
    def __init__(self):
        self.usage = {"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 9000,
                      "cache_creation_input_tokens": 0, "calls": 2}

    def interpret(self, message, current, history):
        return RuleInterpreter().interpret(message, current)


def test_harness_grades_and_prices(tmp_path, monkeypatch):
    r = ev.run(StubLLM(), "claude", ev.CASES[:4])
    assert r["total"] == 4 and r["passed"] == 4
    assert ev.cost(StubLLM().usage, "claude-opus-5-5") == (1000 * 4 + 500 * 20 + 9000 * 0.2) / 1e6
    bad = ev.CASES[0][:3] + ("bracket", {})  # wrong expected template must fail
    ok, why = ev.grade(bad, RuleInterpreter().interpret(bad[1], None))
    assert not ok and any("template" in w for w in why)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert ev.main(["--rules-only", "--limit", "3", "--out", str(tmp_path)]) == 0
    rep = json.loads(next(tmp_path.glob("*.json")).read_text())
    assert rep["results"][0]["engine"] == "rules" and rep["usage"] is None


def test_a_rate_limited_case_is_retried_then_counted_apart(tmp_path):
    """A provider's rate limit is not a wrong answer: the case is retried, and if the limit holds
    it is reported as not answered (never as a pass)."""
    from forge import ai

    class Limited(StubLLM):
        def __init__(self, fail_first):
            super().__init__()
            self.left = fail_first
            self.calls = 0

        def interpret(self, message, current, history):
            self.calls += 1
            if self.left > 0:
                self.left -= 1
                raise ai.LLMError("Stub's rate limit for this key was reached; wait a minute and try again.")
            return super().interpret(message, current, history)

    once = Limited(2)
    r = ev.run(once, "gemini", ev.CASES[:1], retry_wait=0)
    assert once.calls == 3 and r["passed"] == 1 and r["not_answered"] == 0 and "not_answered" not in r["rows"][0]
    always = Limited(99)
    r = ev.run(always, "gemini", ev.CASES[:2], retry_wait=0)
    assert always.calls == 8 and r["passed"] == 0 and r["not_answered"] == 2
    assert all(row["not_answered"] and not row["pass"] for row in r["rows"])


def test_provider_key_comes_from_the_environment_or_env_file_and_is_never_reported(tmp_path, monkeypatch, capsys):
    key = "AIza" + "Q" * 35
    env = tmp_path / ".env"
    env.write_text(f"# mine\nexport GEMINI_API_KEY='{key}'\n")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert ev.read_env("GEMINI_API_KEY", env) == key and ev.read_env("GROQ_API_KEY", env) is None
    monkeypatch.setenv("GEMINI_API_KEY", key)
    monkeypatch.setenv("FORGE_GEMINI_MODEL", "")  # main() sets it; monkeypatch puts it back

    class Fake(StubLLM):
        def __init__(self, provider, api_key):
            super().__init__()
            assert provider.id == "gemini" and api_key == key and provider.model == "some-model"
    monkeypatch.setattr(ev.llm_compat, "CompatInterpreter", Fake)
    assert ev.main(["--provider", "gemini", "--provider-model", "some-model", "--limit", "2", "--out", str(tmp_path / "o")]) == 0
    rep = next((tmp_path / "o").glob("*.json")).read_text()
    data = json.loads(rep)
    assert data["provider"] == "gemini" and data["model"] == "some-model" and data["cost_usd"] is None
    assert [r["engine"] for r in data["results"]] == ["rules", "gemini"]
    written = rep + next((tmp_path / "o").glob("*.md")).read_text() + capsys.readouterr().out
    assert key not in written
