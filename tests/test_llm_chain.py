"""The provider chain: one provider failing must never lose the turn."""
import logging

import httpx
import pytest
from sqlalchemy import select

from app.db import session as dbsession
from app.db.models import LlmCall
from app.providers.base import ProviderUnavailable
from app.providers.llm_chain import ChainLink, LLMChain, build_chain

SESOTHO_REPLY = "Lumela! Re butsoe ka Mantoba ho fihla ka Labohlano."


def _chain(handlers, transport_hook=None):
    """handlers: {provider: callable(request) -> httpx.Response}"""
    links = [
        ChainLink("groq", "https://api.groq.com/openai/v1", "k1", "openai/gpt-oss-120b"),
        ChainLink("google", "https://generativelanguage.googleapis.com/v1beta/openai", "k2",
                  "gemini-3.1-flash-lite"),
        ChainLink("openrouter", "https://openrouter.ai/api/v1", "k3", "google/gemma-4-31b-it:free"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        for provider, fn in handlers.items():
            if provider in host:
                return fn(request)
        return httpx.Response(404, json={"error": "no handler"})

    transport = transport_hook(handler) if transport_hook else httpx.MockTransport(handler)
    return LLMChain(links, transport=transport)


def _ok(_request):
    return httpx.Response(200, json={"choices": [{"message": {"content": SESOTHO_REPLY}}],
                                     "usage": {"total_tokens": 42}})


def test_first_provider_answering_is_the_one_used():
    chain = _chain({"groq": _ok, "google": _ok, "openrouter": _ok})
    result = chain.complete([{"role": "user", "content": "hi"}])
    assert result.text == SESOTHO_REPLY
    assert result.provider == "groq"
    assert result.fallback_used is False
    assert len(result.attempts) == 1


def test_rate_limit_falls_through_to_the_second_provider(caplog):
    caplog.set_level(logging.INFO, logger="nahalabs.llm_chain")
    chain = _chain({"groq": lambda r: httpx.Response(429, json={"error": "rate limit"}),
                    "google": _ok, "openrouter": _ok})
    result = chain.complete([{"role": "user", "content": "hi"}])
    assert result.text == SESOTHO_REPLY
    assert result.provider == "google"
    assert result.fallback_used is True
    assert result.answered_by == "google:gemini-3.1-flash-lite"
    assert [a["ok"] for a in result.attempts] == [False, True]
    assert result.attempts[0]["error_kind"] == "rate_limit"
    assert result.attempts[0]["http_status"] == 429
    answered = [r.message for r in caplog.records if "llm.answered" in r.message]
    assert answered and "provider=google" in answered[0] and "fallback=True" in answered[0]


def test_server_error_and_timeout_also_fall_through():
    chain = _chain({"groq": lambda r: httpx.Response(503, text="upstream down"),
                    "google": lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("too slow")),
                    "openrouter": _ok})
    result = chain.complete([{"role": "user", "content": "hi"}])
    assert result.provider == "openrouter"
    assert [a["error_kind"] for a in result.attempts[:2]] == ["server", "timeout"]
    assert result.attempts[2]["ok"] is True


def test_an_empty_answer_is_not_accepted():
    chain = _chain({"groq": lambda r: httpx.Response(200, json={"choices": [{"message": {"content": ""}}]}),
                    "google": _ok})
    result = chain.complete([{"role": "user", "content": "hi"}])
    assert result.provider == "google"
    assert result.attempts[0]["error_kind"] == "empty"


def test_bad_key_on_one_provider_does_not_stop_the_turn():
    chain = _chain({"groq": lambda r: httpx.Response(401, json={"error": "invalid key"}),
                    "google": _ok})
    result = chain.complete([{"role": "user", "content": "hi"}])
    assert result.provider == "google"
    assert result.attempts[0]["error_kind"] == "client"


def test_every_provider_failing_raises_with_the_reason():
    chain = _chain({"groq": lambda r: httpx.Response(429),
                    "google": lambda r: httpx.Response(500),
                    "openrouter": lambda r: httpx.Response(503)})
    with pytest.raises(ProviderUnavailable) as excinfo:
        chain.complete([{"role": "user", "content": "hi"}])
    message = str(excinfo.value)
    assert "groq" in message and "google" in message and "openrouter" in message


def test_chain_is_built_only_from_the_keys_that_exist():
    chain = build_chain({"google": "only-this-one", "google_models": ["gemini-3.1-flash-lite"]})
    assert [link.label for link in chain.links] == ["google:gemini-3.1-flash-lite"]
    with pytest.raises(ProviderUnavailable):
        build_chain({})


def test_keys_are_sent_as_bearer_headers_and_never_in_the_body():
    seen = {}

    def capture(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"choices": [{"message": {"content": SESOTHO_REPLY}}]})

    chain = _chain({"groq": capture})
    chain.complete([{"role": "user", "content": "hi"}])
    assert seen["auth"] == "Bearer k1"
    assert "k1" not in seen["body"]


def test_a_fallback_turn_is_recorded_row_by_row(app_env):
    """The worker writes one llm_calls row per attempt, so the fallback is a fact in the database."""
    from app.providers.mock import MockASR, MockTTS
    from app.whatsapp.client import WhatsAppClient
    from app.whatsapp.worker import process_message

    audio = MockTTS().synthesize("hello", app_env["tmp_path"] / "in.wav").audio_path
    audio_bytes = audio.read_bytes()

    def graph(request: httpx.Request) -> httpx.Response:
        if request.url.host == "lookaside.test":
            return httpx.Response(200, content=audio_bytes)
        if request.method == "GET":
            return httpx.Response(200, json={"url": "https://lookaside.test/x", "mime_type": "audio/wav"})
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "m1"})
        return httpx.Response(200, json={"messages": [{"id": "wamid.OUT"}]})

    client = WhatsAppClient(access_token="t", phone_number_id="100000000000001",
                            base_url="https://graph.test", transport=httpx.MockTransport(graph))
    chain = _chain({"groq": lambda r: httpx.Response(429), "google": _ok})
    with dbsession.session_scope() as db:
        result = process_message(db, {
            "phone_number_id": "100000000000001", "from_wa_id": "27821234567",
            "wa_message_id": "wamid.CHAIN1", "kind": "audio", "media_id": "m1"}, client,
            asr=MockASR(), tts=MockTTS(), llm=chain)
    assert result["outbound_id"] == "wamid.OUT"
    with dbsession.session_scope() as db:
        rows = db.scalars(select(LlmCall).order_by(LlmCall.attempt_no)).all()
        assert [r.provider for r in rows] == ["groq", "google"]
        assert rows[0].ok is False and rows[0].http_status == 429 and rows[0].error_kind == "rate_limit"
        assert rows[1].ok is True and rows[1].fallback_used is True
