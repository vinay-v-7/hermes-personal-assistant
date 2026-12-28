import pytest

from lib.free_models import (
    ALLOW_PAID,
    FREE_ONLY,
    FreeModelError,
    check_config,
    check_model_id,
    filter_candidates,
    is_candidate,
)


def test_accepts_free_id():
    check_model_id("google/gemma-4-31b-it:free")


def test_rejects_paid_and_alias():
    with pytest.raises(FreeModelError, match="not :free"):
        check_model_id("nousresearch/hermes-3-llama-3.1-405b")
    with pytest.raises(FreeModelError, match="router alias"):
        check_model_id("openrouter/auto")


def test_candidate_needs_tools_and_64k():
    good = {
        "id": "acme/model:free",
        "supported_parameters": ["tools", "temperature"],
        "context_length": 65536,
    }
    assert is_candidate(good)
    assert not is_candidate({**good, "id": "acme/model"})
    assert not is_candidate({**good, "supported_parameters": ["temperature"]})
    assert not is_candidate({**good, "context_length": 8192})


def test_filter_candidates_keeps_only_matches():
    models = [
        {
            "id": "a:free",
            "supported_parameters": ["tools"],
            "context_length": 131072,
        },
        {
            "id": "b:free",
            "supported_parameters": ["tools"],
            "context_length": 8000,
        },
    ]
    assert [m["id"] for m in filter_candidates(models)] == ["a:free"]


def test_check_config_reads_nested_ids():
    errors = check_config(
        {
            "model": "paid/model",
            "fallback_providers": [{"provider": "openrouter", "model": "openrouter/auto"}],
        }
    )
    assert len(errors) == 2


def test_check_config_skips_local_stt_model():
    errors = check_config(
        {
            "model": "a:free",
            "stt": {"provider": "local", "local": {"model": "turbo"}},
        }
    )
    assert errors == []


def test_check_config_reads_model_default_nested():
    paid = check_config(
        {"model": {"default": "paid/model", "provider": "openrouter"}}
    )
    assert len(paid) == 1
    assert "not :free" in paid[0]

    free = check_config({"model": {"default": "a:free"}})
    assert free == []


def test_named_gateway_free_config_passes():
    cfg = {
        "model": {"default": "model-one:free", "provider": "custom:gateway"},
        "providers": {
            "gateway": {
                "api": "https://api.example.invalid/v1",
                "default_model": "model-one:free",
                "models": {"model-one:free": {"context_length": 1050000}},
            }
        },
        "fallback_providers": [
            {"provider": "openrouter", "model": "vendor/model-three:free"}
        ],
    }
    assert check_config(cfg, providers=("gateway", "openrouter")) == []


def test_named_gateway_paid_id_rejected():
    cfg = {"model": {"default": "model-two", "provider": "custom:gateway"}}
    errors = check_config(cfg, providers=("gateway",))
    assert len(errors) == 1
    assert "not :free" in errors[0]


def test_unknown_provider_rejected():
    errors = check_config({"model": {"default": "a:free", "provider": "acme"}})
    assert errors == ["provider is not allowed: acme"]


def test_unknown_providers_block_rejected():
    errors = check_config({"providers": {"acme": {"api": "https://x/v1"}}})
    assert errors == ["provider is not allowed: acme"]


def test_allow_paid_accepts_any_model_of_allowed_provider():
    cfg = {"model": {"default": "model-two", "provider": "custom:gateway"}}
    assert check_config(cfg, policy=ALLOW_PAID, providers=("gateway",)) == []


def test_allow_paid_still_refuses_router_alias_and_other_provider():
    cfg = {"model": {"default": "openrouter/auto", "provider": "openrouter"}}
    errors = check_config(cfg, policy=ALLOW_PAID)
    assert errors == ["router alias is not allowed: openrouter/auto"]
    other = {"model": {"default": "model-two", "provider": "acme"}}
    assert check_config(other, policy=ALLOW_PAID) == ["provider is not allowed: acme"]


def test_local_endpoint_is_free_on_exact_localhost_only():
    base = {
        "model": {"default": "llama-local", "provider": "custom:local"},
        "providers": {"local": {"api": "http://localhost:11434/v1"}},
    }
    assert check_config(base, providers=("local",)) == []

    loopback = {
        "model": {"default": "llama-local", "provider": "local"},
        "providers": {"local": {"api": "http://127.0.0.1:8080/v1"}},
    }
    assert check_config(loopback, providers=("local",)) == []

    # A host that only starts with localhost, or has localhost in the user part, is not local.
    for api in ("http://localhost.evil.example/v1", "http://localhost@evil.example/v1"):
        tricky = {
            "model": {"default": "llama-local", "provider": "local"},
            "providers": {"local": {"api": api}},
        }
        errors = check_config(tricky, providers=("local",))
        assert errors == ["model is not :free: llama-local"], api


def test_remote_endpoint_is_not_local_even_if_named_local():
    cfg = {
        "model": {"default": "llama-remote", "provider": "local"},
        "providers": {"local": {"api": "https://models.example.com/v1"}},
    }
    assert check_config(cfg, providers=("local",)) == ["model is not :free: llama-remote"]


def test_context_under_64k_is_refused_under_both_policies():
    cfg = {
        "model": {"default": "small:free", "provider": "openrouter"},
        "providers": {
            "openrouter": {"models": {"small:free": {"context_length": 8192}}},
        },
    }
    for policy in (FREE_ONLY, ALLOW_PAID):
        assert check_config(cfg, policy=policy) == ["context is under 65536 tokens: small:free"]


def test_unknown_policy_is_refused():
    with pytest.raises(FreeModelError, match="unknown brain policy"):
        check_config({}, policy="anything_goes")


# ---------- side tasks, OpenRouter failover and the note writer ----------

def _routed(**provider):
    entry = {"api": "https://openrouter.ai/api/v1", "default_model": "a/b:free",
             "extra_body": {"models": ["c/d:free"]}}
    entry.update(provider)
    return {"providers": {"openrouter-free": entry},
            "auxiliary": {"background_review": {"provider": "custom:openrouter-free", "model": "a/b:free"}}}


def test_auxiliary_providers_and_models_are_checked():
    errors = check_config({"auxiliary": {"compression": {"provider": "anthropic", "model": "claude-haiku-5-5"}}})
    assert "provider is not allowed: anthropic" in errors
    assert "model is not :free: claude-haiku-5-5" in errors


def test_auxiliary_fallback_chain_is_checked():
    chain = [{"provider": "nous", "model": "c/d:free"}, {"provider": "openrouter", "model": "c/paid"}]
    errors = check_config({"auxiliary": {"title_generation": {
        "provider": "openrouter", "model": "a/b:free", "fallback_chain": chain}}})
    assert errors == ["provider is not allowed: nous", "model is not :free: c/paid"]


def test_auxiliary_may_use_the_main_model():
    for word in ("auto", "main"):
        assert check_config({"auxiliary": {"vision": {"provider": word}}}) == []


def test_auxiliary_on_a_local_model_is_free():
    cfg = {
        "model": {"default": "llama-local", "provider": "custom:local"},
        "providers": {"local": {"api": "http://localhost:11434/v1"}},
        "auxiliary": {"compression": {"provider": "main", "model": "small-local"},
                      "vision": {"provider": "custom:local", "model": "other-local"}},
    }
    assert check_config(cfg, providers=("custom:local",)) == []


def test_openrouter_failover_list_is_checked():
    assert check_config(_routed()) == []
    assert check_config(_routed(extra_body={"models": ["c/d:free", "c/paid"]})) == ["model is not :free: c/paid"]
    as_text = check_config(_routed(extra_body={"models": '["c/paid"]'}))
    assert as_text == ["provider openrouter-free: extra_body.models must be a list"]


@pytest.mark.parametrize("api", [
    "https://example.com/v1", "http://openrouter.ai/api/v1", "https://openrouter.ai.example.com/v1",
    "https://openrouter.ai@example.com/v1", "",
])
def test_the_routed_provider_must_really_be_openrouter(api):
    assert check_config(_routed(api=api)) == ["provider openrouter-free must point at OpenRouter"]


def test_the_routed_provider_must_be_declared_and_needs_openrouter_allowed():
    undeclared = {"auxiliary": {"background_review": {"provider": "custom:openrouter-free", "model": "a/b:free"}}}
    assert check_config(undeclared) == ["provider openrouter-free must point at OpenRouter"]
    assert any("not allowed" in e for e in check_config(_routed(), providers=("gateway",)))


def test_note_writer_model_is_checked_only_when_hermes_makes_the_call():
    base = {"model": {"default": "a:free", "provider": "openrouter"}}
    tool = {**base, "context_keeper": {"writer": "claude", "writer_model": "claude-haiku-5-5", "backup_model": "default"}}
    assert check_config(tool) == []
    paid = {**base, "context_keeper": {"writer": "none", "backup_writer": "model", "backup_model": "vendor/paid"}}
    assert check_config(paid) == ["model is not :free: vendor/paid"]
    own = {**base, "context_keeper": {"writer": "model", "writer_model": "default"}}
    assert check_config(own) == []
