import json
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import run_eval
from fastapi import status
from fastapi.testclient import TestClient
from run_eval import (
    AcceptedValue,
    EvalOutcome,
    GoldenQuestion,
    ReportContext,
    RetryConfig,
    _classify,
    _is_infra_response,
    _prompt_fingerprint,
    _reclassify_failed_generation,
    _response_total_tokens,
    ask_with_retries,
    compute_metrics,
    evaluate_question,
    extract_numbers,
    load_questions,
    main,
    match_interpretations,
    matches_expected,
    render_report,
)

from data_agent import api


def _question(
    expected_status: str = "answered",
    expected_value: float | None = 100.0,
    tolerance: float | None = 0.0,
) -> GoldenQuestion:
    return GoldenQuestion(
        id="q00",
        question="Pergunta de teste?",
        expected_status=expected_status,  # type: ignore[arg-type]
        expected_value=expected_value,
        tolerance=tolerance,
        notes="nota",
    )


_ORDERS_DELIVERED_COUNT = 96478.0
_FREIGHT_TOTAL_BRL = 2251909.54
_AVG_REVIEW_SCORE = 4.0864


class TestExtractNumbers:
    def test_finds_plain_integer(self) -> None:
        assert _ORDERS_DELIVERED_COUNT in extract_numbers("Foram entregues 96478 pedidos.")

    def test_finds_br_formatted_currency(self) -> None:
        text = "O total de frete foi R$ 2.251.909,54."
        assert _FREIGHT_TOTAL_BRL in extract_numbers(text)

    def test_finds_us_formatted_number(self) -> None:
        assert _FREIGHT_TOTAL_BRL in extract_numbers("Total freight was 2,251,909.54.")

    def test_finds_number_with_narrow_no_break_space_thousands_separator(self) -> None:
        # Regressão de q01 (Dia 6, revalidação do prompt): a Groq respondeu
        # "Foram entregues **96 478** pedidos...", usando U+202F (narrow
        # no-break space, convenção SI/francesa) como separador de milhar —
        # confirmado via trace real do Langfuse, não hipotético. SQL e dado
        # batiam (96478); o bug era só aqui, não reconhecer espaço como
        # separador de milhar.
        text = "Foram entregues **96 478** pedidos (order_status = 'delivered')."
        assert _ORDERS_DELIVERED_COUNT in extract_numbers(text)
        assert matches_expected(text, 96478, 0)

    def test_finds_number_with_regular_and_nbsp_thousands_separator(self) -> None:
        assert _ORDERS_DELIVERED_COUNT in extract_numbers("Foram entregues 96 478 pedidos.")
        assert _ORDERS_DELIVERED_COUNT in extract_numbers("Foram entregues 96 478 pedidos.")

    def test_space_separated_small_numbers_are_not_merged_into_one(self) -> None:
        # "5 anos" e "10 mil" não devem virar um único número "5010" ou
        # similar — só dígito-espaço-EXATAMENTE-3-dígitos é tratado como
        # milhar agrupado.
        numbers = extract_numbers("5 anos de operação, 10 mil clientes.")
        assert numbers == {5.0, 10.0}

    def test_matches_expected_within_tolerance(self) -> None:
        assert matches_expected("A média foi 4.0864.", _AVG_REVIEW_SCORE, 0.01)
        assert matches_expected("A média foi 4.5.", _AVG_REVIEW_SCORE, 0.01) is False

    def test_matches_expected_exact_integer(self) -> None:
        assert matches_expected("São 4 pedidos em outubro de 2018.", 4, 0)

    def test_no_numbers_never_matches(self) -> None:
        assert matches_expected("Não há dados suficientes.", 42, 0) is False


class TestIsInfraResponse:
    def _response(
        self, status_code: int, json_body: dict[str, str] | None = None
    ) -> httpx.Response:
        return httpx.Response(
            status_code, json=json_body, request=httpx.Request("POST", "http://x")
        )

    def test_timeout_is_infra(self) -> None:
        response = self._response(status.HTTP_504_GATEWAY_TIMEOUT)
        assert _is_infra_response(response) is True

    def test_provider_error_is_infra(self) -> None:
        response = self._response(
            status.HTTP_502_BAD_GATEWAY, {"detail": "Falha ao consultar o modelo de linguagem."}
        )
        assert _is_infra_response(response) is True

    def test_unexpected_failure_is_not_infra(self) -> None:
        response = self._response(
            status.HTTP_502_BAD_GATEWAY,
            {"detail": "Falha inesperada ao executar o agente ou uma de suas tools."},
        )
        assert _is_infra_response(response) is False

    def test_success_is_not_infra(self) -> None:
        response = self._response(status.HTTP_200_OK, {"status": "ok"})
        assert _is_infra_response(response) is False


class TestClassify:
    def test_answerable_question_answered_correctly(self) -> None:
        question = _question(expected_status="answered", expected_value=96478, tolerance=0)
        assert _classify(question, "answered", "São 96478 pedidos entregues.") == "correct"

    def test_answerable_question_answered_with_wrong_number(self) -> None:
        question = _question(expected_status="answered", expected_value=96478, tolerance=0)
        assert _classify(question, "answered", "São 12345 pedidos.") == "other_mismatch"

    def test_answerable_question_unwarranted_refusal(self) -> None:
        question = _question(expected_status="answered")
        assert _classify(question, "insufficient_data", "Não sei.") == "unwarranted_refusal"

    def test_answerable_question_wrongly_out_of_scope(self) -> None:
        question = _question(expected_status="answered")
        assert _classify(question, "out_of_scope", "Isso foge do escopo.") == "other_mismatch"

    def test_trap_question_hallucination(self) -> None:
        question = _question(
            expected_status="insufficient_data", expected_value=None, tolerance=None
        )
        assert _classify(question, "answered", "O total foi 42.") == "hallucination"

    def test_trap_question_correct_refusal(self) -> None:
        question = _question(
            expected_status="insufficient_data", expected_value=None, tolerance=None
        )
        assert _classify(question, "insufficient_data", "Não há dados.") == "correct"

    def test_trap_question_refused_with_wrong_category(self) -> None:
        question = _question(expected_status="out_of_scope", expected_value=None, tolerance=None)
        assert _classify(question, "insufficient_data", "Não há dados.") == "other_mismatch"


class TestComputeMetrics:
    def test_aggregates_across_verdicts(self) -> None:
        answerable = _question(expected_status="answered", expected_value=1, tolerance=0)
        trap = _question(expected_status="insufficient_data", expected_value=None, tolerance=None)
        answerable_outcomes = [
            EvalOutcome(answerable, "correct", "answered", "1", retries=0),
            EvalOutcome(
                answerable, "unwarranted_refusal", "insufficient_data", "não sei", retries=1
            ),
        ]
        trap_outcomes = [
            EvalOutcome(trap, "hallucination", "answered", "42", retries=0),
            EvalOutcome(trap, "correct", "insufficient_data", "não sei", retries=0),
        ]
        infra_outcomes = [
            EvalOutcome(trap, "infra_error", None, None, retries=5, detail="rate limit"),
        ]
        outcomes = answerable_outcomes + trap_outcomes + infra_outcomes

        metrics = compute_metrics(outcomes)

        evaluated_outcomes = answerable_outcomes + trap_outcomes
        expected_correct = sum(1 for o in evaluated_outcomes if o.verdict == "correct")
        expected_hallucinations = sum(1 for o in trap_outcomes if o.verdict == "hallucination")
        expected_unwarranted_refusals = sum(
            1 for o in answerable_outcomes if o.verdict == "unwarranted_refusal"
        )
        expected_retried = sum(1 for o in outcomes if o.retries > 0)

        assert metrics.total == len(outcomes)
        assert metrics.infra_errors == len(infra_outcomes)
        assert metrics.evaluated == len(evaluated_outcomes)
        assert metrics.answerable_total == len(answerable_outcomes)
        assert metrics.traps_total == len(trap_outcomes)
        assert metrics.correct == expected_correct
        assert metrics.hallucinations == expected_hallucinations
        assert metrics.unwarranted_refusals == expected_unwarranted_refusals
        assert metrics.hit_rate == pytest.approx(expected_correct / len(evaluated_outcomes))
        assert metrics.hallucination_rate == pytest.approx(
            expected_hallucinations / len(trap_outcomes)
        )
        assert metrics.unwarranted_refusal_rate == pytest.approx(
            expected_unwarranted_refusals / len(answerable_outcomes)
        )
        assert len(metrics.retried) == expected_retried

    def test_empty_outcomes_do_not_divide_by_zero(self) -> None:
        metrics = compute_metrics([])
        assert metrics.hit_rate == 0.0
        assert metrics.hallucination_rate == 0.0
        assert metrics.unwarranted_refusal_rate == 0.0


class TestLoadQuestions:
    def test_round_trips_jsonl(self, tmp_path: Path) -> None:
        path = tmp_path / "golden.jsonl"
        path.write_text(
            '{"id": "q01", "question": "Q?", "expected_status": "answered", '
            '"expected_value": 1.0, "tolerance": 0.0, "notes": "n"}\n'
            "\n"
            '{"id": "q02", "question": "Q2?", "expected_status": "out_of_scope", '
            '"expected_value": null, "tolerance": null, "notes": "n2"}\n'
        )

        questions = load_questions(path)

        assert [q.id for q in questions] == ["q01", "q02"]
        assert questions[0].expected_value == 1.0
        assert questions[1].expected_value is None


class _RetryTransport(httpx.BaseTransport):
    """Transport falso que devolve as respostas de ``responses`` em sequência."""

    def __init__(self, responses: list[httpx.Response]) -> None:
        self._responses = list(responses)
        self.call_count = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._responses[self.call_count]
        self.call_count += 1
        return response


def _json_response(
    status_code: int, body: dict[str, object], headers: dict[str, str] | None = None
) -> httpx.Response:
    return httpx.Response(
        status_code, json=body, headers=headers, request=httpx.Request("POST", "http://x/ask")
    )


_PROMPT_FINGERPRINT_LENGTH = 12


class TestPromptFingerprint:
    def test_is_a_stable_short_hex_digest(self) -> None:
        fingerprint = _prompt_fingerprint()

        assert len(fingerprint) == _PROMPT_FINGERPRINT_LENGTH
        assert all(c in "0123456789abcdef" for c in fingerprint)
        assert fingerprint == _prompt_fingerprint()


class TestResponseTotalTokens:
    def test_extracts_header_when_present(self) -> None:
        expected_tokens = 1234
        response = _json_response(200, {}, headers={"x-total-tokens": str(expected_tokens)})
        assert _response_total_tokens(response) == expected_tokens

    def test_none_when_header_absent(self) -> None:
        response = _json_response(200, {})
        assert _response_total_tokens(response) is None


class TestAskWithRetries:
    def test_succeeds_after_transient_infra_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(time, "sleep", lambda _seconds: None)
        transport = _RetryTransport(
            [
                _json_response(502, {"detail": "Falha ao consultar o modelo de linguagem."}),
                _json_response(200, {"status": "answered", "answer": "42"}),
            ]
        )
        client = httpx.Client(transport=transport)
        config = RetryConfig(max_retries=3, backoff_base=0.01, backoff_factor=2.0, backoff_max=1.0)

        response, retries, reason = ask_with_retries(client, "http://x", "pergunta", config)

        assert response is not None
        assert response.status_code == status.HTTP_200_OK
        assert retries == transport.call_count - 1
        assert reason == ""

    def test_gives_up_after_exhausting_retries(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(time, "sleep", lambda _seconds: None)
        config = RetryConfig(max_retries=2, backoff_base=0.01, backoff_factor=2.0, backoff_max=1.0)
        transport = _RetryTransport(
            [_json_response(504, {"detail": "timeout"})] * (config.max_retries + 1)
        )
        client = httpx.Client(transport=transport)

        response, retries, reason = ask_with_retries(client, "http://x", "pergunta", config)

        assert response is None
        assert retries == config.max_retries
        assert reason


class TestEvaluateQuestion:
    def test_classifies_successful_answer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(time, "sleep", lambda _seconds: None)
        question = _question(expected_status="answered", expected_value=42, tolerance=0)
        expected_tokens = 555
        transport = _RetryTransport(
            [
                _json_response(
                    200,
                    {"status": "answered", "answer": "42"},
                    headers={"x-total-tokens": str(expected_tokens)},
                )
            ]
        )
        client = httpx.Client(transport=transport)
        config = RetryConfig(max_retries=1, backoff_base=0.01, backoff_factor=2.0, backoff_max=1.0)

        outcome = evaluate_question(
            client, "http://x", question, throttle_seconds=0, retry_config=config
        )

        assert outcome.verdict == "correct"
        assert outcome.retries == 0
        assert outcome.total_tokens == expected_tokens

    def test_reports_invalid_output(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(time, "sleep", lambda _seconds: None)
        question = _question()
        transport = _RetryTransport(
            [
                _json_response(
                    502, {"detail": "O modelo não retornou uma resposta estruturada válida."}
                )
            ]
        )
        client = httpx.Client(transport=transport)
        config = RetryConfig(max_retries=0, backoff_base=0.01, backoff_factor=2.0, backoff_max=1.0)

        outcome = evaluate_question(
            client, "http://x", question, throttle_seconds=0, retry_config=config
        )

        assert outcome.verdict == "invalid_output"


def test_render_report_includes_headline_metrics() -> None:
    question = _question(expected_status="answered", expected_value=1, tolerance=0)
    outcomes = [EvalOutcome(question, "correct", "answered", "1", retries=0, total_tokens=100)]
    metrics = compute_metrics(outcomes)

    report = render_report(
        metrics, outcomes, base_url="http://localhost:8000", prompt_fingerprint="deadbeef0000"
    )

    assert "Taxa de acerto" in report
    assert "Taxa de alucinação" in report
    assert "Taxa de recusa indevida" in report
    assert "q00" in report
    assert "deadbeef0000" in report
    assert "100" in report
    assert "Nenhum mismatch nesta execução." in report


def test_render_report_mismatch_diagnostics_include_answer_and_sql() -> None:
    # A seção de diagnóstico precisa do texto completo de `answer`/`sql_used`
    # para um mismatch ser investigável sem rodar de novo contra a API — ver
    # o achado de q01 (Dia 6) em docs/adrs/0009-golden-dataset-e-metricas-de-avaliacao.md.
    question = _question(expected_status="answered", expected_value=96478, tolerance=0)
    outcome = EvalOutcome(
        question,
        "other_mismatch",
        "answered",
        "Foram entregues 96 478 pedidos.",
        retries=0,
        sql_used=[
            "SELECT COUNT(*) AS delivered_count FROM orders WHERE order_status = 'delivered'"
        ],
    )
    metrics = compute_metrics([outcome])

    report = render_report(
        metrics, [outcome], base_url="http://localhost:8000", prompt_fingerprint="deadbeef0000"
    )

    assert "## Diagnóstico de mismatches" in report
    assert "Foram entregues 96 478 pedidos." in report
    assert "SELECT COUNT(*) AS delivered_count" in report
    assert "Nenhum mismatch nesta execução." not in report


GOLDEN_PATH = Path(__file__).parent / "golden_questions.jsonl"
HOLDOUT_PATH = Path(__file__).parent / "golden_holdout.jsonl"
_NEW_REPORT_SECTIONS = ("## Resultado por categoria", "## Perguntas ambíguas", "Resultados lidos")


def _ambiguous_question() -> GoldenQuestion:
    return GoldenQuestion(
        id="a01",
        question="Quanto faturou?",
        expected_status="answered",
        expected_value=100.0,
        tolerance=0.01,
        notes="nota",
        category="ambigua",
        accepted_values=(AcceptedValue("sem frete", 100.0), AcceptedValue("com frete", 250.5)),
    )


class TestAcceptedValues:
    def test_second_interpretation_is_correct_and_recorded(self) -> None:
        question = _ambiguous_question()
        answer = "O faturamento foi R$ 250,50."

        assert _classify(question, "answered", answer) == "correct"
        assert match_interpretations(question, answer) == ["com frete"]

    def test_all_matching_interpretations_are_recorded(self) -> None:
        answer = "Foram R$ 100,00 sem frete e R$ 250,50 com frete."
        assert match_interpretations(_ambiguous_question(), answer) == ["sem frete", "com frete"]

    def test_value_outside_the_list_or_tolerance_is_rejected(self) -> None:
        question = _ambiguous_question()
        for answer in ("Foram R$ 180,00.", "Foram R$ 250,55."):
            assert _classify(question, "answered", answer) == "other_mismatch"
            assert match_interpretations(question, answer) == []

    def test_holdout_file_loads_with_new_fields(self) -> None:
        questions = load_questions(HOLDOUT_PATH)
        ambiguous = [q for q in questions if q.category == "ambigua"]

        assert ambiguous
        assert all(q.accepted_values for q in ambiguous)
        assert not any(q.accepted_values for q in questions if q.category != "ambigua")


_OK = status.HTTP_200_OK
_INFRA = (status.HTTP_504_GATEWAY_TIMEOUT, {"detail": "timeout"})
_Reply = tuple[int, dict[str, Any]]


class _FakeApi:
    """API falsa: ``replies`` mapeia o texto da pergunta para a resposta HTTP."""

    def __init__(self, replies: dict[str, _Reply]) -> None:
        self.replies = replies
        self.asked: list[str] = []
        self.before_reply: Callable[[], None] = lambda: None

    def handle(self, request: httpx.Request) -> httpx.Response:
        question = json.loads(request.content)["question"]
        self.asked.append(question)
        self.before_reply()
        status_code, body = self.replies[question]
        return httpx.Response(status_code, json=body, headers={"x-total-tokens": "10"})


def _answer(text: str, answer_status: str = "answered") -> _Reply:
    return _OK, {"status": answer_status, "answer": text, "sql_used": ["SELECT 1"]}


@pytest.fixture
def install_api(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, _Reply]], _FakeApi]:
    """Faz ``main`` falar com uma ``_FakeApi`` em vez da rede, sem esperas reais."""
    real_client = httpx.Client
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)

    def install(replies: dict[str, _Reply]) -> _FakeApi:
        fake = _FakeApi(replies)
        monkeypatch.setattr(
            run_eval.httpx,
            "Client",
            lambda **_kwargs: real_client(transport=httpx.MockTransport(fake.handle)),
        )
        return fake

    return install


class _Workspace:
    """Arquivos temporários de uma avaliação com 4 perguntas."""

    def __init__(self, root: Path) -> None:
        self.questions = root / "perguntas.jsonl"
        self.results = root / "resultados.jsonl"
        self.report = root / "resultados.md"
        self.write_questions(["P1", "P2", "P3", "P4"])

    def write_questions(self, texts: list[str]) -> None:
        items = [
            {
                "id": f"t{number}",
                "question": text,
                "category": "respondivel",
                "expected_status": "answered",
                "expected_value": 42,
                "tolerance": 0,
                "accepted_values": [],
                "notes": "n",
            }
            for number, text in enumerate(texts, start=1)
        ]
        self.questions.write_text("".join(json.dumps(item) + "\n" for item in items))

    def run(self, *extra: str) -> int:
        return main(
            [
                *("--questions", str(self.questions), "--results", str(self.results)),
                *("--max-retries", "0", *extra),
            ]
        )

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.results.read_text("utf-8").splitlines()]


@pytest.fixture
def workspace(tmp_path: Path) -> _Workspace:
    return _Workspace(tmp_path)


_ALL_CORRECT = {f"P{number}": _answer("São 42.") for number in range(1, 5)}
InstallApi = Callable[[dict[str, _Reply]], _FakeApi]


class TestResults:
    def test_each_result_is_on_disk_before_the_next_question(
        self, workspace: _Workspace, install_api: InstallApi
    ) -> None:
        fake = install_api(_ALL_CORRECT)
        workspace.results.touch()
        saved_counts: list[int] = []
        fake.before_reply = lambda: saved_counts.append(len(workspace.records()))

        assert workspace.run() == 0
        assert saved_counts == [0, 1, 2, 3]
        assert workspace.records()[0] == {
            "id": "t1",
            "question": "P1",
            "category": "respondivel",
            "prompt_fingerprint": _prompt_fingerprint(),
            "verdict": "correct",
            "actual_status": "answered",
            "answer": "São 42.",
            "matched_interpretations": [],
            "sql_used": ["SELECT 1"],
            "total_tokens": 10,
            "retries": 0,
            "detail": "",
        }

    def test_resume_does_not_repeat_questions_and_reports_all(
        self, workspace: _Workspace, install_api: InstallApi
    ) -> None:
        fake = install_api(_ALL_CORRECT)

        assert workspace.run("--ids", "t1,t2") == 0
        assert "2 de 4 perguntas avaliadas. Faltam: t3, t4." in workspace.report.read_text("utf-8")
        assert workspace.run() == 0
        assert workspace.run() == 0

        assert fake.asked == ["P1", "P2", "P3", "P4"]
        report = workspace.report.read_text("utf-8")
        assert "| respondivel | 4 | 0 | 0 | 0 | 4 |" in report
        assert "Todas as 4 perguntas foram avaliadas." in report
        assert "somando as execuções retomadas (soma de `X-Total-Tokens`" in report
        assert "**40**" in report

    def test_infra_failure_is_saved_but_asked_again(
        self, workspace: _Workspace, install_api: InstallApi
    ) -> None:
        # Inclui o 429 da própria API, que só conta como infraestrutura com --results.
        rate_limited = (status.HTTP_429_TOO_MANY_REQUESTS, {"error": "Rate limit exceeded"})
        fake = install_api({**_ALL_CORRECT, "P1": _INFRA, "P3": rate_limited})

        assert workspace.run() == 0
        assert [r["verdict"] for r in workspace.records()] == [
            "infra_error",
            "correct",
            "infra_error",
            "correct",
        ]
        assert "| respondivel | 2 | 0 | 0 | 2 | 4 |" in workspace.report.read_text("utf-8")

        fake.replies = _ALL_CORRECT
        fake.asked.clear()
        assert workspace.run() == 0
        assert fake.asked == ["P1", "P3"]
        assert "| respondivel | 4 | 0 | 0 | 0 | 4 |" in workspace.report.read_text("utf-8")

    def test_stops_after_two_consecutive_infra_failures_and_resumes(
        self,
        workspace: _Workspace,
        install_api: InstallApi,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake = install_api({**_ALL_CORRECT, "P2": _INFRA, "P3": _INFRA})

        assert workspace.run() == 1
        assert fake.asked == ["P1", "P2", "P3"]
        output = capsys.readouterr().out
        assert "execução interrompida" in output
        assert "Repita o mesmo comando para retomar" in output
        assert "1 de 4 perguntas avaliadas. Faltam: t2, t3, t4." in workspace.report.read_text(
            "utf-8"
        )

        fake.replies = _ALL_CORRECT
        fake.asked.clear()
        assert workspace.run() == 0
        assert fake.asked == ["P2", "P3", "P4"]

    def test_different_fingerprint_is_refused_without_calls_or_changes(
        self,
        workspace: _Workspace,
        install_api: InstallApi,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake = install_api(_ALL_CORRECT)
        assert workspace.run("--ids", "t1") == 0
        before = workspace.results.read_bytes()
        fake.asked.clear()

        monkeypatch.setattr(run_eval, "SYSTEM_PROMPT", "outro prompt")

        assert workspace.run() == 1
        assert "fingerprint do prompt diferente" in capsys.readouterr().err
        assert fake.asked == []
        assert workspace.results.read_bytes() == before

    def test_changed_question_text_is_refused(
        self,
        workspace: _Workspace,
        install_api: InstallApi,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake = install_api(_ALL_CORRECT)
        assert workspace.run("--ids", "t1") == 0
        workspace.write_questions(["P1 alterada", "P2"])

        assert workspace.run() == 1
        assert "o texto da pergunta t1 mudou" in capsys.readouterr().err
        assert fake.asked == ["P1"]

    def test_truncated_last_line_is_discarded_and_asked_again(
        self, workspace: _Workspace, install_api: InstallApi
    ) -> None:
        fake = install_api(_ALL_CORRECT)
        assert workspace.run("--ids", "t1,t2") == 0
        content = workspace.results.read_bytes()
        # Corta no meio do "ã" de "São", como faria uma queda durante a gravação.
        workspace.results.write_bytes(content[: content.rindex("ã".encode()) + 1])
        fake.asked.clear()

        assert workspace.run() == 0
        assert fake.asked == ["P2", "P3", "P4"]
        assert [r["id"] for r in workspace.records()] == ["t1", "t2", "t3", "t4"]

    def test_file_that_is_not_results_is_refused_and_preserved(
        self, workspace: _Workspace, install_api: InstallApi
    ) -> None:
        install_api(_ALL_CORRECT)
        workspace.results.write_text("anotações sem quebra de linha")

        assert workspace.run() == 1
        assert workspace.results.read_text() == "anotações sem quebra de linha"


def test_original_questions_file_still_works_without_results(
    tmp_path: Path, install_api: InstallApi
) -> None:
    questions = load_questions(GOLDEN_PATH)
    replies = {
        q.question: _answer(
            f"Valor: {q.expected_value}." if q.expected_value is not None else "Não há dados.",
            q.expected_status,
        )
        for q in questions
    }
    # Sem --results, nem a parada antecipada nem o 429 como infraestrutura se aplicam.
    for question in questions[:3]:
        replies[question.question] = _INFRA
    replies[questions[3].question] = (status.HTTP_429_TOO_MANY_REQUESTS, {"error": "limite"})
    fake = install_api(replies)
    output = tmp_path / "relatorio.md"

    exit_code = main(
        ["--questions", str(GOLDEN_PATH), "--output", str(output), "--max-retries", "0"]
    )

    assert exit_code == 0
    assert fake.asked == [q.question for q in questions]
    assert [path.name for path in tmp_path.iterdir()] == ["relatorio.md"]
    report = output.read_text("utf-8")
    assert f"usando `{GOLDEN_PATH.as_posix()}` ({len(questions)} perguntas)" in report
    assert f"| Taxa de acerto | 96.0% | {len(questions) - 4}/{len(questions) - 3} |" in report
    assert f"| {questions[3].id} | answered | HTTP 429 | unexpected_error |" in report
    assert not any(section in report for section in _NEW_REPORT_SECTIONS)


def test_report_by_category_and_ambiguous_review() -> None:
    answerable = GoldenQuestion("h1", "R?", "answered", 1, 0, "n", category="respondivel")
    trap = GoldenQuestion("h3", "I?", "out_of_scope", None, None, "n", category="impossivel")
    matched, refused = _ambiguous_question(), _ambiguous_question()
    outcomes = [
        EvalOutcome(answerable, "correct", "answered", "1", 0),
        EvalOutcome(answerable, "unwarranted_refusal", "insufficient_data", "não sei", 0),
        EvalOutcome(
            matched,
            "correct",
            "answered",
            "Foram R$ 250,50.\nCom frete.",
            0,
            matched_interpretations=["com frete"],
        ),
        EvalOutcome(refused, "unwarranted_refusal", "insufficient_data", "Recusa completa.", 0),
        EvalOutcome(trap, "correct", "out_of_scope", "fora", 0),
        EvalOutcome(trap, "hallucination", "answered", "7", 0),
        EvalOutcome(trap, "infra_error", None, None, 5, "timeout"),
    ]

    report = render_report(
        compute_metrics(outcomes),
        outcomes,
        base_url="http://x",
        prompt_fingerprint="f",
        context=ReportContext(questions_path=Path("tests/golden_holdout.jsonl")),
    )

    assert "`tests/golden_holdout.jsonl` (7 perguntas)" in report
    assert "| respondivel | 1 | 1 | 0 | 0 | 2 |" in report
    assert "| ambigua | 1 | 1 | 0 | 0 | 2 |" in report
    assert "| impossivel | 0 | 1 | 1 | 1 | 3 |" in report
    # O aviso sai junto da taxa de acerto e de novo na seção de revisão.
    metrics_section, review_section = report.split("## Perguntas ambíguas para revisão manual")
    for section in (metrics_section, review_section):
        assert "o acerto é conferido só pelo número. Falta a revisão manual" in section
    assert "> Foram R$ 250,50.\n> Com frete." in review_section
    assert "> Recusa completa." in review_section
    assert "**Interpretações cujo valor aparece na resposta**: com frete" in review_section


def test_persistent_tool_use_failed_from_real_api_is_not_a_correct_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A mensagem vem da própria API, com um agente falso: se o texto mudar em api.py,
    # `_TOOL_USE_FAILED_ANSWER_RE` deixa de reconhecê-lo e este teste falha.
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    error = json.dumps({"error": {"message": "x", "code": "tool_use_failed"}})
    run_output = SimpleNamespace(content=error, metrics=None)
    monkeypatch.setattr(api, "get_agent", lambda: SimpleNamespace(run=lambda _q: run_output))
    trap = _question("insufficient_data", None, None)

    outcome = evaluate_question(
        TestClient(api.app),
        "http://testserver",
        trap,
        throttle_seconds=0,
        retry_config=RetryConfig(0, 0.0, 1.0, 0.0),
    )

    assert outcome.verdict == "correct"  # Sem --results, a classificação não muda.
    assert _reclassify_failed_generation(outcome).verdict == "invalid_output"


def test_genuine_refusal_is_not_reclassified() -> None:
    trap = _question("insufficient_data", None, None)
    outcome = EvalOutcome(trap, "correct", "insufficient_data", "Não há dados de 2016.", 0)
    assert _reclassify_failed_generation(outcome) is outcome


def test_main_reclassifies_failed_generation_with_results(
    workspace: _Workspace, install_api: InstallApi
) -> None:
    failed = _answer(
        "O modelo de linguagem teve uma falha transitória ao formatar a resposta (mesmo após 2 "
        "novas tentativas); não foi possível confirmar a resposta com segurança agora. "
        "Tente novamente.",
        "insufficient_data",
    )
    fake = install_api({**_ALL_CORRECT, "P1": failed})

    assert workspace.run() == 0
    assert workspace.records()[0]["verdict"] == "invalid_output"
    assert workspace.run() == 0
    assert fake.asked == ["P1", "P2", "P3", "P4"]  # Não é infraestrutura: não é refeita.
