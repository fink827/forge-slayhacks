import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["FORGE_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
# Tests must be deterministic and offline: no server-side key is ever used.
for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "FORGE_LLM", "FORGE_LLM_BASE_URL", "FORGE_LLM_API_KEY",
          "FORGE_LLM_PROVIDERS", "FORGE_LLM_STRUCTURED"):
    os.environ.pop(k, None)

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_rate_limit_window():
    """The API's per-minute rate limit counts requests per client address, and every TestClient is
    the same address. Each test starts with an empty window, so a test can't be refused (429)
    because the tests before it were quick: on a fast Linux runner test_agent_bench.py made more
    than 120 CAD requests in the minute before test_assembly.py's endpoint test. Tests of the
    limit itself fill the window inside one test, so they are unaffected."""
    api = sys.modules.get("forge.api")
    if api is not None:
        api._hits.clear()
    yield


_ORIGINAL_FEA: dict = {}


@pytest.fixture
def shared_original_fea(monkeypatch):
    """Opt-in (`@pytest.mark.usefixtures("shared_original_fea")`) for tests that run the topology
    pipeline more than once on the same part. Each run re-solves the *original* part under the same
    load as its comparison baseline: the same spec, faces, loads and quality, so the same answer.
    This solves it once per distinct input and hands every later identical call its own deep copy.
    Only `fea.run_fea` is wrapped, and only the exact (spec, setup) is the key; the generated
    shape's own FEA, the optimisations and every assertion are untouched."""
    import copy
    import json

    from forge import fea

    real = fea.run_fea

    def cached(spec, setup):
        key = json.dumps([spec, setup], sort_keys=True, default=repr)
        if key not in _ORIGINAL_FEA:
            _ORIGINAL_FEA[key] = copy.deepcopy(real(spec, setup))
        return copy.deepcopy(_ORIGINAL_FEA[key])

    monkeypatch.setattr(fea, "run_fea", cached)
    yield
