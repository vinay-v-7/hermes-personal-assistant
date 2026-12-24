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
