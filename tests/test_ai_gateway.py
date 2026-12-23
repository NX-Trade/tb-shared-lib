# pylint: disable=unused-argument,protected-access  # fakes mirror the real signatures
"""The AI gateway: model order, failover, budget, recording, and the OpenAI request it sends."""

import json
from unittest.mock import MagicMock, patch

import pytest

from tb_utils.ai import client as gateway
from tb_utils.ai.backends import Answer, GeminiBackend, OpenAiBackend, Question
from tb_utils.ai.client import AiClient, ai_unavailable
from tb_utils.ai.config import AiConfig, AiPurposeEnum, AiTarget, parse_prices, parse_targets
from tb_utils.ai.schema import to_strict_json_schema
from tb_utils.ai.transcript import Transcript, read_transcript
from tb_utils.http.client import ExternalClient
from tb_utils.http.errors import (
    AiBudgetExceeded,
    AiSchemaInvalid,
    CircuitOpen,
    RateLimited,
    UpstreamAuthError,
    UpstreamTimeout,
)
from tb_utils.http.gemini import GeminiConfig
from tb_utils.http.providers import ApiProviderEnum
from tb_utils.http.redaction import REDACTED, redact_headers

OPENAI, GEMINI = ApiProviderEnum.OPENAI, ApiProviderEnum.GEMINI
LUNA, FLASH = AiTarget(OPENAI, "gpt-6-luna"), AiTarget(GEMINI, "gemini-3.8-flash")
SCHEMA = {"type": "OBJECT", "properties": {"verdict": {"type": "STRING"}}, "required": ["verdict"]}
CHECK = AiPurposeEnum.SIGNAL_CHECK


class FakeRedis:
    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return None
        self.store[key] = str(value)
        return True

    def incr(self, key):
        self.store[key] = str(int(float(self.store.get(key, 0))) + 1)

    def incrbyfloat(self, key, amount):
        self.store[key] = str(float(self.store.get(key, 0)) + amount)

    def expire(self, key, seconds):
        return True

    def ttl(self, key):
        return 600 if key in self.store else -2


class FakeBackend:
    def __init__(self, *script, configured=True):
        self.script, self.configured, self.asked = list(script), configured, []

    def ask(self, model, question):
        self.asked.append((model, question))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def answer(text='{"verdict": "APPROVE"}', model="gpt-6-luna", cost=None):
    return Answer(text, model, 1000, 100, 50, "completed", cost_inr=cost)


def build(luna, flash, redis=None, sessions=None, **config):
    settings = AiConfig(
        **{
            "targets": (LUNA, FLASH),
            "usd_inr": 100.0,
            "prices": {"gpt-6-luna": (0.1, 0.5)},
            **config,
        }
    )
    return AiClient(redis or FakeRedis(), settings, sessions, {OPENAI: luna, GEMINI: flash})


def ask(client, **kwargs):
    return client.generate(CHECK, "sys", "user", SCHEMA, **kwargs)


class TestOrderAndFailover:
    def test_the_first_model_answers_and_the_second_is_not_asked(self):
        luna, flash = FakeBackend(answer()), FakeBackend()
        result = ask(build(luna, flash))
        assert (result.provider, result.fallback_used, flash.asked) == ("OPENAI", False, [])
        assert result.parsed == {"verdict": "APPROVE"}
        assert result.cost_inr == pytest.approx((1000 * 0.1 + 150 * 0.5) / 1e6 * 100, abs=1e-4)

    @pytest.mark.parametrize(
        "failure",
        [
            UpstreamTimeout("slow"),
            UpstreamAuthError("wrong key", status_code=401),
            RateLimited("no credit", status_code=429),
            CircuitOpen("open"),
            answer(text="not json"),
        ],
    )
    def test_any_failure_asks_the_next_model(self, failure):
        result = ask(build(FakeBackend(failure), FakeBackend(answer(model="g", cost=0.3))))
        assert (result.provider, result.fallback_used, result.cost_inr) == ("GEMINI", True, 0.3)

    def test_an_answer_the_caller_rejects_asks_the_next_model(self):
        def validate(parsed):
            if parsed["verdict"] != "APPROVE":
                raise AiSchemaInvalid("not in the vocabulary")
            return parsed["verdict"].lower()

        client = build(FakeBackend(answer('{"verdict": "MAYBE"}')), FakeBackend(answer()))
        result = ask(client, validate=validate)
        assert (result.value, result.fallback_used) == ("approve", True)

    def test_each_model_gets_the_full_timeout(self):
        luna, flash = FakeBackend(UpstreamTimeout("slow")), FakeBackend(answer())
        ask(build(luna, flash))
        assert [b.asked[0][1].timeout for b in (luna, flash)] == [60.0, 60.0]

    def test_a_provider_without_a_key_is_left_out(self):
        luna = FakeBackend(configured=False)
        assert ask(build(luna, FakeBackend(answer()))).fallback_used is False
        assert not luna.asked

    def test_no_key_at_all_is_a_value_error(self):
        none = FakeBackend(configured=False)
        with pytest.raises(ValueError, match="No AI model configured"):
            ask(build(none, none))

    def test_a_failed_answer_outranks_a_model_that_was_not_asked(self):
        """Otherwise the gatekeeper reads "never asked" and retries the same signal for ever."""
        client = build(FakeBackend(UpstreamTimeout("slow")), FakeBackend(CircuitOpen("open")))
        with pytest.raises(UpstreamTimeout):
            ask(client)

    def test_nothing_asked_stays_a_refusal(self):
        with pytest.raises(CircuitOpen):
            ask(build(FakeBackend(CircuitOpen("a")), FakeBackend(CircuitOpen("b"))))

    def test_a_job_can_have_its_own_models(self):
        luna, flash = FakeBackend(), FakeBackend(answer())
        ask(build(luna, flash, overrides={"SIGNAL_CHECK": (FLASH,)}))
        assert not luna.asked and len(flash.asked) == 1


class TestBudget:
    def test_stops_before_asking_and_alerts_once(self):
        luna = FakeBackend(answer(), answer())
        client = build(luna, FakeBackend(), max_calls_per_day=1)
        ask(client)
        with patch.object(gateway, "send_telegram_alert") as alert:
            for _ in range(2):
                with pytest.raises(AiBudgetExceeded):
                    ask(client)
        assert len(luna.asked) == 1 and alert.call_count == 1

    def test_a_bad_answer_is_still_paid_for(self):
        client = build(FakeBackend(answer("bad")), FakeBackend(answer(cost=0.3)))
        ask(client)
        calls, cost = client.used_today()
        assert calls == 2 and cost > 0.3

    def test_share_of_the_budget(self):
        client = build(FakeBackend(answer()), FakeBackend(), max_calls_per_day=2)
        ask(client)
        assert client.within_budget() and not client.within_budget(share=0.5)


class TestRecording:
    def rows(self, client_args, expect=None, **kwargs):
        db = MagicMock()
        client = build(*client_args, sessions=lambda: db)
        if expect:
            with pytest.raises(expect):
                ask(client, **kwargs)
        else:
            ask(client, **kwargs)
        return [c.args[0] for c in db.add.call_args_list]

    def test_one_row_per_attempt_under_one_call_id(self):
        failed, ok = self.rows(
            (FakeBackend(UpstreamTimeout("slow")), FakeBackend(answer(model="g", cost=0.3))),
            symbol="INFY",
            signal_id=7,
        )
        assert failed.call_id == ok.call_id and failed.correlation_id != ok.correlation_id
        assert (failed.status, failed.error_code, failed.is_fallback) == (
            "ERROR",
            "UPSTREAM_TIMEOUT",
            False,
        )
        assert (ok.status, ok.provider, ok.is_fallback, ok.attempt) == ("OK", "GEMINI", True, 2)
        assert (ok.purpose, ok.symbol, ok.signal_id) == ("SIGNAL_CHECK", "INFY", 7)
        assert len(ok.correlation_id) <= 36

    def test_an_open_breaker_is_skipped_and_a_bad_answer_keeps_its_tokens(self):
        skipped, bad = self.rows(
            (FakeBackend(CircuitOpen("open")), FakeBackend(answer("bad", cost=0.3))),
            AiSchemaInvalid,
        )
        assert skipped.status == "SKIPPED"
        assert (bad.status, bad.prompt_tokens, bad.error_code) == (
            "ERROR",
            1000,
            "AI_SCHEMA_INVALID",
        )

    def test_a_database_problem_never_reaches_the_caller(self):
        db = MagicMock()
        db.commit.side_effect = RuntimeError("db down")
        client = build(FakeBackend(answer()), FakeBackend(), sessions=lambda: db)
        assert ask(client).parsed == {"verdict": "APPROVE"}
        db.rollback.assert_called_once()
        db.close.assert_called_once()


def a_question(effort="low"):
    return Question("sys", "user", SCHEMA, 500, effort, 60.0, "cid-0")


class TestOpenAi:
    def ask(self, payload, monkeypatch, effort="low"):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        external = MagicMock()
        external.request.return_value.json.return_value = payload
        reply = OpenAiBackend(None, None, external).ask("gpt-6-luna", a_question(effort))
        return reply, external.request.call_args

    def payload(self, content, **extra):
        return {
            "model": "gpt-6-luna",
            "status": "completed",
            "output": [{"type": "reasoning"}, {"type": "message", "content": [content]}],
            "usage": {
                "input_tokens": 10,
                "output_tokens": 30,
                "output_tokens_details": {"reasoning_tokens": 20},
            },
            **extra,
        }

    def test_request_and_answer(self, monkeypatch):
        reply, call = self.ask(self.payload({"type": "output_text", "text": "{}"}), monkeypatch)
        body, headers = call.kwargs["json_data"], call.kwargs["headers"]
        assert call.args == ("POST", "https://api.openai.com/v1/responses")
        assert body["text"]["format"]["strict"] is True and body["store"] is False
        assert body["reasoning"] == {"effort": "low"} and body["max_output_tokens"] == 8500
        assert "temperature" not in body and "top_p" not in body
        assert redact_headers(headers)["Authorization"] == REDACTED
        assert (reply.text, reply.prompt_tokens, reply.completion_tokens, reply.thought_tokens) == (
            "{}",
            10,
            10,
            20,
        )

    def test_no_thinking_needs_no_extra_room(self, monkeypatch):
        _, call = self.ask(self.payload({"type": "output_text", "text": "{}"}), monkeypatch, "none")
        assert call.kwargs["json_data"]["max_output_tokens"] == 500

    def test_a_refusal_or_a_cut_off_answer_says_why(self, monkeypatch):
        refused, _ = self.ask(self.payload({"type": "refusal", "refusal": "no"}), monkeypatch)
        assert (refused.text, refused.finish_reason) == ("", "refusal")
        cut, _ = self.ask(
            self.payload(
                {"type": "output_text", "text": '{"a'},
                status="incomplete",
                incomplete_details={"reason": "max_output_tokens"},
            ),
            monkeypatch,
        )
        assert cut.finish_reason == "max_output_tokens"

    def test_configured_only_with_a_key(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", " ")
        assert OpenAiBackend(None, None, MagicMock()).configured is False


def test_gemini_backend_goes_through_the_gemini_client():
    external = MagicMock()
    external.request.return_value.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2},
    }
    config = GeminiConfig(api_keys=("k",), live_model="", eod_model="", max_calls_per_day=1)
    backend = GeminiBackend(FakeRedis(), None, external, config)
    for _ in range(2):  # Gemini's own daily cap does not apply: the gateway's does
        reply = backend.ask("gemini-3.8-flash", a_question("none"))
    body = external.request.call_args.kwargs["json_data"]
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert reply.cost_inr > 0 and reply.model == "gemini-3.8-flash"


class TestStrictSchema:
    def test_optional_and_nullable_fields_become_required_nulls(self):
        source = {
            "type": "OBJECT",
            "properties": {
                "kind": {"type": "STRING", "enum": ["A"]},
                "note": {"type": "STRING"},
                "order": {
                    "type": "OBJECT",
                    "nullable": True,
                    "properties": {"v": {"type": "NUMBER", "nullable": True}},
                },
                "items": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {"x": {"type": "STRING"}},
                        "required": ["x"],
                    },
                },
            },
            "required": ["kind", "items"],
        }
        before = json.dumps(source)
        strict = to_strict_json_schema(source)
        assert json.dumps(source) == before
        assert strict["required"] == ["kind", "note", "order", "items"]
        assert strict["additionalProperties"] is False
        assert strict["properties"]["kind"] == {"type": "string", "enum": ["A"]}
        assert strict["properties"]["note"]["type"] == ["string", "null"]
        order, null = strict["properties"]["order"]["anyOf"]
        assert null == {"type": "null"} and order["additionalProperties"] is False
        assert order["properties"]["v"]["type"] == ["number", "null"]
        assert strict["properties"]["items"]["items"]["additionalProperties"] is False
        assert "nullable" not in json.dumps(strict)


class TestConfig:
    def test_defaults_put_luna_first(self, monkeypatch):
        for name in ("AI_MODELS", "AI_TIMEOUT_SECONDS", "AI_MODELS_SIGNAL_CHECK"):
            monkeypatch.delenv(name, raising=False)
        config = AiConfig.from_env()
        assert config.targets == (LUNA, FLASH) and config.timeout_seconds == 60.0

    def test_order_override_and_legacy_limits(self, monkeypatch):
        monkeypatch.setenv("AI_MODELS", "gemini:gemini-3.8-flash, openai:gpt-6-luna")
        monkeypatch.setenv("AI_MODELS_WEEKLY_POSTMORTEM", "openai:gpt-6.3-astra")
        monkeypatch.delenv("AI_MAX_CALLS_PER_DAY", raising=False)
        monkeypatch.setenv("GEMINI_MAX_CALLS_PER_DAY", "300")
        config = AiConfig.from_env()
        assert config.targets == (FLASH, LUNA) and config.max_calls_per_day == 300
        assert config.targets_for("WEEKLY_POSTMORTEM") == (AiTarget(OPENAI, "gpt-6.3-astra"),)
        assert config.targets_for("FILING") == (FLASH, LUNA)

    def test_bad_entries_are_ignored(self):
        assert parse_targets("nobody:x,openai:,openai:gpt-6-luna,openai:gpt-6-luna") == (LUNA,)
        assert parse_prices("a=1/2,broken") == {"a": (1.0, 2.0)}


class TestUnavailable:
    @pytest.mark.parametrize(
        "down, expected",
        [((), False), ((OPENAI,), False), ((GEMINI,), False), ((OPENAI, GEMINI), True)],
    )
    def test_only_when_every_provider_is_down(self, down, expected, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "a")
        monkeypatch.setenv("GEMINI_API_KEY", "b")
        with patch.object(gateway, "_provider_down", side_effect=lambda _, p: p in down):
            assert ai_unavailable(FakeRedis()) is expected

    def test_a_model_without_a_key_does_not_hide_an_outage(self, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.setenv("GEMINI_API_KEY", "b")
        with patch.object(gateway, "_provider_down", return_value=True):
            assert ai_unavailable(FakeRedis()) is True


class TestTranscript:
    def test_reads_both_providers(self):
        gemini = read_transcript(
            json.dumps(
                {
                    "systemInstruction": {"parts": [{"text": "S"}]},
                    "contents": [{"parts": [{"text": "U"}]}],
                }
            ),
            json.dumps(
                {
                    "candidates": [
                        {"content": {"parts": [{"text": "hm", "thought": True}, {"text": "A"}]}}
                    ]
                }
            ),
        )
        openai = read_transcript(
            json.dumps(
                {"input": [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}]}
            ),
            json.dumps(
                {
                    "output": [
                        {"type": "reasoning"},
                        {"type": "message", "content": [{"type": "output_text", "text": "A"}]},
                    ]
                }
            ),
        )
        assert gemini == openai == Transcript("S", "U", "A")

    @pytest.mark.parametrize(
        "response", ["", "<html>busy</html>", '{"error": {"code": 503}}', "[1]"]
    )
    def test_a_failed_call_still_shows_the_question(self, response):
        request = json.dumps({"input": [{"role": "user", "content": "U"}]})
        assert read_transcript(request, response) == Transcript(None, "U", None)
        assert read_transcript("not json", response) == Transcript()


class TestIdleConnection:
    """A connection left idle is dropped silently on the way: reusing it hangs until the timeout."""

    @pytest.mark.parametrize("idle, replaced", [(5.0, False), (480.0, True)])
    def test_an_idle_connection_is_not_reused(self, idle, replaced):
        client = OpenAiBackend(MagicMock(), None)._external
        before = client._http
        client._last_used -= idle
        client._drop_idle_connection()
        assert (client._http is not before) is replaced
        after = client._http
        client._drop_idle_connection()  # just used: kept
        assert client._http is after

    def test_other_clients_keep_their_connection(self):
        client = ExternalClient(ApiProviderEnum.UPSTOX, MagicMock())
        before = client._http
        client._last_used -= 3600
        client._drop_idle_connection()
        assert client._http is before
