"""pytest verification for P0 changes: extra_body, cache_key, L1.5 removal."""
import json, sqlite3, tempfile, os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kb_harness.llm_providers import FakeLLMProvider


def test_fake_provider_accepts_extra_body():
    """FakeLLMProvider should accept extra_body without error."""
    p = FakeLLMProvider()
    resp = p.chat_json(
        model="test", messages=[{"role": "user", "content": "hi"}],
        temperature=0, timeout_seconds=5, json_mode=False,
        extra_body={"reasoning_effort": "max"}
    )
    assert resp.content is not None


def test_fake_provider_accepts_extra_body_none():
    """extra_body=None should be backward compatible."""
    p = FakeLLMProvider()
    resp = p.chat_json(
        model="test", messages=[{"role": "user", "content": "hi"}],
        temperature=0, timeout_seconds=5
    )
    assert resp.content is not None


def test_cache_key_differs_with_extra_body():
    """Different extra_body should produce different cache keys."""
    from kb_harness.llm_gateway import LLMGatewayConfig
    tmp = Path(tempfile.mkdtemp())
    wd = tmp / "workspace"
    wd.mkdir()
    cfg = LLMGatewayConfig()
    cfg.cache_enabled = True
    gw = __import__('kb_harness.llm_gateway', fromlist=['LLMGateway']).LLMGateway(wd, cfg)
    gw.config = cfg
    k1 = gw.cache_key(file_hash="test", task_type="gov", model="ds", prompt_version="v1", input_hash="abc", extra_body=None)
    k2 = gw.cache_key(file_hash="test", task_type="gov", model="ds", prompt_version="v1", input_hash="abc", extra_body={"reasoning_effort": "max"})
    assert k1 != k2, f"Same key! {k1}"


def test_cache_key_no_extra_body_works():
    """Cache key without extra_body should still work (backward compat)."""
    from kb_harness.llm_gateway import LLMGatewayConfig
    tmp = Path(tempfile.mkdtemp())
    wd = tmp / "workspace"
    wd.mkdir()
    cfg = LLMGatewayConfig()
    gw = __import__('kb_harness.llm_gateway', fromlist=['LLMGateway']).LLMGateway(wd, cfg)
    gw.config = cfg
    k = gw.cache_key(file_hash="test", task_type="gov", model="ds", prompt_version="v1", input_hash="abc")
    assert len(k) > 0


def test_generate_answers_no_provider_override():
    """generate_answers.py should not have provider_override param name."""
    code = (Path(__file__).resolve().parents[1] / "tools" / "generate_answers.py").read_text()
    assert "provider_override" not in code
    assert "final_answer" not in code


def test_agent_context_no_l1p5():
    """agent_context.py should not mention L1.5 anywhere."""
    code = (Path(__file__).resolve().parents[1] / "tools" / "agent_context.py").read_text()
    assert "L1.5" not in code


def test_fact_type_split():
    """govern_documents.py should have both fact_type and epistemic_type enums."""
    code = (Path(__file__).resolve().parents[1] / "tools" / "govern_documents.py").read_text()
    assert "epistemic_type" in code
    assert '"enum": ["fact", "judgment", "opinion"]' in code


def test_triage_tool_exists():
    """triage_documents.py should be importable."""
    path = Path(__file__).resolve().parents[1] / "tools" / "triage_documents.py"
    assert path.exists()


def test_compileall_core_clean():
    """Core modules should compile without errors."""
    import subprocess
    root = Path(__file__).resolve().parents[1]
    venv = os.path.expanduser("~/.hermes/hermes-agent/venv/bin/python")
    r = subprocess.run([venv, "-m", "compileall", "-q", str(root / "kb_harness"), str(root / "tools")],
                       capture_output=True, text=True, timeout=15, cwd=str(root))
    assert len(r.stdout.strip()) == 0, f"Compile errors:\n{r.stdout[:500]}"
