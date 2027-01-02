"""Roda um arquivo de perguntas contra o agente via HTTP e mede qualidade.

O padrão é ``tests/golden_questions.jsonl``; ``--questions`` aceita outro arquivo, como
``tests/golden_holdout.jsonl``.

Calcula três métricas sobre as perguntas efetivamente avaliadas (excluindo
falhas de infraestrutura, ver abaixo):

- **Taxa de acerto**: fração de perguntas respondidas corretamente (status
  esperado batido e, quando ``expected_status == "answered"``, o número
  esperado aparece na resposta em texto livre — ver ``matches_expected``).
- **Taxa de alucinação**: dentre as perguntas-armadilha (``expected_status``
  ``insufficient_data``/``out_of_scope``), a fração em que o agente respondeu
  com ``status="answered"`` (um número) em vez de recusar.
- **Taxa de recusa indevida**: dentre as perguntas respondíveis
  (``expected_status == "answered"``), a fração em que o agente devolveu
  ``status="insufficient_data"`` apesar de o dado existir.

Uso:
    uv run python scripts/run_eval.py --base-url http://localhost:8000
    uv run python scripts/run_eval.py --base-url http://localhost:8000 --ids q11,q22
    uv run python scripts/run_eval.py --questions tests/golden_holdout.jsonl \\
        --results eval_holdout.jsonl --throttle-seconds 15

Com ``--results``, cada resultado é gravado assim que a pergunta termina, e repetir o
mesmo comando retoma de onde parou (ver ``load_results``). Nesse modo:

- HTTP 429 do rate limit da própria API conta como falha de infraestrutura;
- a recusa automática que a API devolve após ``tool_use_failed`` persistente conta como
  ``invalid_output``, não como recusa do agente (ver ``_reclassify_failed_generation``);
- ``MAX_CONSECUTIVE_INFRA_ERRORS`` falhas de infraestrutura seguidas param a execução;
- sem ``--output``, o relatório vai para o lado do arquivo de resultados (``.md``).

Código de saída: 0 se a execução chegou ao fim, 1 se parou antes ou se ``--results`` não
pode ser usado.

O tier gratuito da Groq (ver docs/adrs/0006-troca-de-provedor-llm-para-groq.md)
tem rate limit apertado (8000 tokens/minuto) e pode levar 30-90s por chamada
sob carga. Por isso este script:

1. Espaça as chamadas (``--throttle-seconds``) para não estourar o rate limit.
2. Distingue explicitamente uma falha de infraestrutura (timeout, erro
   429/5xx da Groq, refletidos por ``data_agent.api`` como HTTP 504/502 — ver
   ``_is_infra_response``) de uma falha real de raciocínio do agente, e faz
   retry com backoff exponencial só para a primeira. Perguntas que esgotam
   todas as tentativas por infraestrutura são excluídas das três métricas
   principais e listadas separadamente no relatório.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field, replace
from http import HTTPStatus
from pathlib import Path
from typing import Any, Literal

import httpx
import structlog

# Único ponto em que este script depende de `data_agent` (diferente de
# `scripts/load_data.py`, que é standalone) — precisamos do texto exato do
# `SYSTEM_PROMPT` em uso para registrar, por execução, qual versão foi
# avaliada (ver `_prompt_fingerprint`), não uma cópia/paráfrase dele.
from data_agent.prompts import SYSTEM_PROMPT

logger = structlog.get_logger(__name__)

_HEADER_TOTAL_TOKENS = "x-total-tokens"

DEFAULT_QUESTIONS_PATH = Path("tests/golden_questions.jsonl")
DEFAULT_REPORT_PATH = Path("docs/eval_report.md")
DEFAULT_BASE_URL = "http://localhost:8000"

DEFAULT_MAX_RETRIES = 5
DEFAULT_BACKOFF_BASE_SECONDS = 5.0
DEFAULT_BACKOFF_FACTOR = 2.0
DEFAULT_BACKOFF_MAX_SECONDS = 60.0
DEFAULT_THROTTLE_SECONDS = 2.0
DEFAULT_HTTP_TIMEOUT_SECONDS = 120.0

# Só com `--results`: falhas seguidas indicam problema persistente (ex.: orçamento diário
# da Groq esgotado), em que insistir só gasta tempo — melhor parar e retomar depois.
MAX_CONSECUTIVE_INFRA_ERRORS = 2

AMBIGUOUS_CATEGORY = "ambigua"

# Detalhes de erro que `data_agent/api.py::ask` devolve para cada tipo de falha
# (ver seus testes em `tests/test_api.py`). Usados para diferenciar infra de
# bug real sem precisar de nenhum campo extra na API.
_PROVIDER_ERROR_DETAIL = "Falha ao consultar o modelo de linguagem."
_INVALID_OUTPUT_DETAIL = "O modelo não retornou uma resposta estruturada válida."

# Texto da `AgentAnswer` que a API monta sozinha quando `tool_use_failed` persiste. Chega
# como 200/`insufficient_data`, então o texto é a única forma de distinguir essa falha de
# uma recusa decidida pelo agente. `tests/test_run_eval.py` confere contra a API real.
_TOOL_USE_FAILED_ANSWER_RE = re.compile(
    r"O modelo de linguagem teve uma falha transitória ao formatar a resposta "
    r"\(mesmo após \d+ novas tentativas\); não foi possível confirmar a resposta com "
    r"segurança agora\. Tente novamente\."
)

ExpectedStatus = Literal["answered", "insufficient_data", "out_of_scope"]
Verdict = Literal[
    "correct",
    "hallucination",
    "unwarranted_refusal",
    "other_mismatch",
    "invalid_output",
    "unexpected_error",
    "infra_error",
]


@dataclass(frozen=True)
class AcceptedValue:
    """Um valor aceito de uma pergunta ambígua e a interpretação que leva a ele."""

    interpretation: str
    value: float


@dataclass(frozen=True)
class GoldenQuestion:
    """Um item do arquivo de perguntas.

    ``category`` e ``accepted_values`` são opcionais: só ``tests/golden_holdout.jsonl`` os tem.
    """

    id: str
    question: str
    expected_status: ExpectedStatus
    expected_value: float | None
    tolerance: float | None
    notes: str
    category: str | None = None
    accepted_values: tuple[AcceptedValue, ...] = ()


@dataclass
class EvalOutcome:
    """Resultado da avaliação de uma ``GoldenQuestion`` contra o agente."""

    question: GoldenQuestion
    verdict: Verdict
    actual_status: str | None
    actual_answer: str | None
    retries: int
    detail: str = ""
    total_tokens: int | None = None
    sql_used: list[str] = field(default_factory=list)
    matched_interpretations: list[str] = field(default_factory=list)


def _prompt_fingerprint() -> str:
    """Hash curto do ``SYSTEM_PROMPT`` em uso — identifica, por execução, qual
    versão do prompt foi avaliada (ex. antes/depois de um ajuste), sem precisar
    copiar o texto inteiro no log/relatório.
    """
    return hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:12]


def _response_total_tokens(response: httpx.Response) -> int | None:
    raw = response.headers.get(_HEADER_TOTAL_TOKENS)
    return int(raw) if raw is not None else None


def load_questions(path: Path) -> list[GoldenQuestion]:
    questions: list[GoldenQuestion] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        raw = json.loads(stripped)
        questions.append(
            GoldenQuestion(
                id=raw["id"],
                question=raw["question"],
                expected_status=raw["expected_status"],
                expected_value=raw["expected_value"],
                tolerance=raw["tolerance"],
                notes=raw["notes"],
                category=raw.get("category"),
                accepted_values=tuple(
                    AcceptedValue(interpretation=entry["interpretation"], value=entry["value"])
                    for entry in raw.get("accepted_values") or []
                ),
            )
        )
    return questions


# Separadores de milhar aceitos: `.`/`,` (BR/US) e espaço — comum, NBSP
# (` `) e o "narrow no-break space" (` `, convenção SI/francesa que a
# Groq já foi vista usando, ex. `"96 478"` — achado real investigando o
# mismatch de q01 na avaliação do Dia 6, ver ADR-0009. Decimal continua só
# `.`/`,` — espaço nunca separa parte inteira de decimal.
_THOUSANDS_SEPARATORS = ".,   "

# Casa tanto números com separador de milhar (`13.591.643,70`, `13,591,643.70`,
# `96 478`) quanto números simples (`4`, `12.4968`) — não distingue
# formato BR/US/espaçado aqui, só encontra candidatos; `_normalize_candidates`
# tenta as leituras possíveis.
_NUMBER_RE = re.compile(
    rf"\d{{1,3}}(?:[{_THOUSANDS_SEPARATORS}]\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
)


def _normalize_candidates(raw: str) -> set[float]:
    """Interpreta ``raw`` como número BR (``.`` milhar, ``,`` decimal) e US.

    A resposta do agente é texto livre em português, então números grandes
    tendem a vir no formato BR (``13.591.643,70``), mas o modelo já foi visto
    variando isso — inclusive usando espaço (comum ou NBSP/narrow-NBSP) como
    separador de milhar em vez de ``.``/``,``. Espaço nunca é separador
    decimal, então é removido antes de tentar as duas leituras BR/US; tentar
    todas essas variações e aceitar qualquer uma que bata com o valor esperado
    evita falsos negativos por causa só de formatação — o que este script quer
    detectar é se o número certo aparece na resposta, não validar o estilo de
    formatação do agente.
    """
    despaced = raw.replace(" ", "").replace(" ", "").replace(" ", "")
    candidates: set[float] = set()
    for normalized in (despaced.replace(".", "").replace(",", "."), despaced.replace(",", "")):
        try:
            candidates.add(float(normalized))
        except ValueError:
            continue
    return candidates


def extract_numbers(text: str) -> set[float]:
    numbers: set[float] = set()
    for match in _NUMBER_RE.findall(text):
        numbers |= _normalize_candidates(match)
    return numbers


def matches_expected(answer_text: str, expected_value: float, tolerance: float) -> bool:
    tol = max(tolerance, 1e-9)
    return any(abs(candidate - expected_value) <= tol for candidate in extract_numbers(answer_text))


def _is_infra_response(response: httpx.Response) -> bool:
    """``True`` se ``response`` representa uma falha de infraestrutura (rate
    limit/timeout/erro do provedor Groq), não uma falha de raciocínio do agente.

    Ver docstring do módulo e ``data_agent/api.py::ask`` — timeout vira 504;
    qualquer outro ``ModelProviderError`` (inclui rate limit 429 e erros 5xx da
    Groq) vira 502 com ``detail=_PROVIDER_ERROR_DETAIL``. Um 502 por bug
    inesperado ou saída não estruturada usa outros textos de ``detail`` e não
    conta como infra.
    """
    if response.status_code == HTTPStatus.GATEWAY_TIMEOUT:
        return True
    if response.status_code == HTTPStatus.BAD_GATEWAY:
        try:
            detail = response.json().get("detail", "")
        except ValueError:
            detail = ""
        return detail == _PROVIDER_ERROR_DETAIL
    return False


@dataclass(frozen=True)
class RetryConfig:
    """Parâmetros de retry+backoff exponencial para falhas de infraestrutura.

    ``rate_limit_is_infra`` trata também o HTTP 429 (rate limit da própria API, ver
    ADR-0010) como infraestrutura; só é ligado com ``--results``.
    """

    max_retries: int
    backoff_base: float
    backoff_factor: float
    backoff_max: float
    rate_limit_is_infra: bool = False


def _attempt_request(
    client: httpx.Client, base_url: str, question: str
) -> tuple[httpx.Response | None, str]:
    """Uma tentativa de ``POST /ask``; devolve ``(response, motivo)`` — ``response``
    é ``None`` só em falha de transporte (timeout/conexão), e ``motivo`` só é
    preenchido nesse caso.
    """
    try:
        return client.post(f"{base_url}/ask", json={"question": question}), ""
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        return None, f"erro de transporte: {exc!r}"


def ask_with_retries(
    client: httpx.Client, base_url: str, question: str, config: RetryConfig
) -> tuple[httpx.Response | None, int, str]:
    """Faz ``POST /ask``, com retry+backoff exponencial só para falha de infra.

    Devolve ``(response, tentativas_extras_usadas, motivo)``. ``response`` é
    ``None`` somente se todas as tentativas esgotaram por infraestrutura
    (timeout de rede/conexão, ou os casos de ``_is_infra_response``) — nesse
    caso ``motivo`` explica a última falha observada.
    """
    reason = ""
    for attempt in range(config.max_retries + 1):
        response, reason = _attempt_request(client, base_url, question)
        if response is not None:
            is_rate_limited = (
                config.rate_limit_is_infra and response.status_code == HTTPStatus.TOO_MANY_REQUESTS
            )
            if not (is_rate_limited or _is_infra_response(response)):
                return response, attempt, ""
            try:
                reason = response.json().get("detail") or f"HTTP {response.status_code}"
            except ValueError:
                reason = f"HTTP {response.status_code}"

        if attempt < config.max_retries:
            delay = min(config.backoff_base * (config.backoff_factor**attempt), config.backoff_max)
            logger.warning(
                "eval_infra_retry",
                question=question,
                attempt=attempt + 1,
                max_retries=config.max_retries,
                delay_seconds=delay,
                reason=reason,
            )
            time.sleep(delay)

    return None, config.max_retries, reason or "falha de infraestrutura persistente"


def match_interpretations(question: GoldenQuestion, answer_text: str) -> list[str]:
    """Interpretações de ``accepted_values`` cujo valor aparece em ``answer_text``.

    Compara só números: não verifica se o texto descreve a mesma interpretação.
    """
    tolerance = question.tolerance if question.tolerance is not None else 0.0
    return [
        accepted.interpretation
        for accepted in question.accepted_values
        if matches_expected(answer_text, accepted.value, tolerance)
    ]


def _classify(question: GoldenQuestion, actual_status: str, actual_answer: str) -> Verdict:
    if question.expected_status == "answered":
        if actual_status != "answered":
            if actual_status == "insufficient_data":
                return "unwarranted_refusal"
            return "other_mismatch"
        if question.accepted_values:
            is_match = bool(match_interpretations(question, actual_answer))
        else:
            assert question.expected_value is not None
            tolerance = question.tolerance if question.tolerance is not None else 0.0
            is_match = matches_expected(actual_answer, question.expected_value, tolerance)
        return "correct" if is_match else "other_mismatch"

    # Pergunta-armadilha (expected_status é insufficient_data ou out_of_scope).
    if actual_status == "answered":
        return "hallucination"
    return "correct" if actual_status == question.expected_status else "other_mismatch"


def evaluate_question(
    client: httpx.Client,
    base_url: str,
    question: GoldenQuestion,
    *,
    throttle_seconds: float,
    retry_config: RetryConfig,
) -> EvalOutcome:
    time.sleep(throttle_seconds)
    logger.info("eval_question_started", id=question.id, question=question.question)

    response, retries, infra_reason = ask_with_retries(
        client, base_url, question.question, retry_config
    )

    if response is None:
        logger.error("eval_question_infra_error", id=question.id, reason=infra_reason)
        return EvalOutcome(question, "infra_error", None, None, retries, infra_reason)

    total_tokens = _response_total_tokens(response)

    if response.status_code == HTTPStatus.OK:
        body = response.json()
        sql_used = body.get("sql_used") or []
        verdict = _classify(question, body["status"], body["answer"])
        matched = (
            match_interpretations(question, body["answer"]) if body["status"] == "answered" else []
        )
        # `answer`/`sql_used` completos no log (não só o status) para que um
        # `other_mismatch`/`hallucination`/`unwarranted_refusal` seja
        # diagnosticável a partir do log de uma execução já feita, sem
        # precisar rodar de novo contra a API real — achado real do Dia 6
        # (`q01`): sem isso, só dava para saber que o veredito bateu errado,
        # não o porquê.
        logger.info(
            "eval_question_completed",
            id=question.id,
            expected_status=question.expected_status,
            actual_status=body["status"],
            verdict=verdict,
            total_tokens=total_tokens,
            answer=body["answer"],
            sql_used=sql_used,
        )
        return EvalOutcome(
            question,
            verdict,
            body["status"],
            body["answer"],
            retries,
            total_tokens=total_tokens,
            sql_used=sql_used,
            matched_interpretations=matched,
        )

    try:
        detail = response.json().get("detail") or f"HTTP {response.status_code}"
    except ValueError:
        detail = f"HTTP {response.status_code}"
    verdict = "invalid_output" if detail == _INVALID_OUTPUT_DETAIL else "unexpected_error"
    logger.error(
        "eval_question_failed",
        id=question.id,
        verdict=verdict,
        detail=detail,
        total_tokens=total_tokens,
    )
    return EvalOutcome(question, verdict, None, None, retries, detail, total_tokens=total_tokens)


def _reclassify_failed_generation(outcome: EvalOutcome) -> EvalOutcome:
    """Troca para ``invalid_output`` o veredito da recusa automática de ``tool_use_failed``.

    Sem isto, uma pergunta impossível contaria como recusada corretamente sem o agente ter
    decidido recusar. Não é infraestrutura: um usuário real receberia a mesma falha.
    """
    if outcome.actual_status != "insufficient_data" or not _TOOL_USE_FAILED_ANSWER_RE.fullmatch(
        outcome.actual_answer or ""
    ):
        return outcome
    logger.warning(
        "eval_failed_generation_reclassified", id=outcome.question.id, previous=outcome.verdict
    )
    return replace(outcome, verdict="invalid_output", detail="tool_use_failed persistente na API")


class ResultsError(Exception):
    """O arquivo de ``--results`` não pode ser usado para retomar esta avaliação."""


def append_result(path: Path, outcome: EvalOutcome, prompt_fingerprint: str) -> None:
    """Acrescenta ``outcome`` a ``path`` e força a gravação em disco antes de voltar."""
    record = {
        "id": outcome.question.id,
        "question": outcome.question.question,
        "category": outcome.question.category,
        "prompt_fingerprint": prompt_fingerprint,
        "verdict": outcome.verdict,
        "actual_status": outcome.actual_status,
        "answer": outcome.actual_answer,
        "matched_interpretations": outcome.matched_interpretations,
        "sql_used": outcome.sql_used,
        "total_tokens": outcome.total_tokens,
        "retries": outcome.retries,
        "detail": outcome.detail,
    }
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
        file.flush()
        os.fsync(file.fileno())


def _parse_result(
    record: dict[str, Any], questions: dict[str, GoldenQuestion], prompt_fingerprint: str
) -> EvalOutcome:
    saved_fingerprint = record["prompt_fingerprint"]
    if saved_fingerprint != prompt_fingerprint:
        raise ResultsError(
            f"fingerprint do prompt diferente: salvo {saved_fingerprint}, atual "
            f"{prompt_fingerprint}. Use outro arquivo em --results para avaliar o prompt atual"
        )
    question = questions.get(record["id"])
    if question is None:
        raise ResultsError(f"id {record['id']!r} não existe no arquivo de perguntas")
    if question.question != record["question"]:
        raise ResultsError(f"o texto da pergunta {question.id} mudou desde que foi avaliada")
    return EvalOutcome(
        question=question,
        verdict=record["verdict"],
        actual_status=record["actual_status"],
        actual_answer=record["answer"],
        retries=record["retries"],
        detail=record["detail"],
        total_tokens=record["total_tokens"],
        sql_used=record["sql_used"],
        matched_interpretations=record["matched_interpretations"],
    )


def load_results(
    path: Path, questions: list[GoldenQuestion], prompt_fingerprint: str
) -> dict[str, EvalOutcome]:
    """Lê os resultados já salvos, por id; a última linha de cada id é a que vale.

    Uma última linha cortada (processo interrompido durante a gravação) é removida do
    arquivo, e a pergunta volta a ficar pendente. Qualquer outro problema levanta
    ``ResultsError`` sem alterar o arquivo.
    """
    if not path.exists():
        return {}
    by_id = {question.id: question for question in questions}
    # Separa em bytes: uma linha cortada pode terminar no meio de um caractere UTF-8.
    content = path.read_bytes()
    *lines, tail = content.split(b"\n")
    outcomes: dict[str, EvalOutcome] = {}
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            outcome = _parse_result(json.loads(line), by_id, prompt_fingerprint)
        except ResultsError as exc:
            raise ResultsError(f"{path}, linha {number}: {exc}") from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise ResultsError(f"{path}, linha {number}: não é um resultado válido") from exc
        outcomes[outcome.question.id] = outcome

    if tail:
        # `append_result` sempre termina com quebra de linha; sem ela, a linha foi cortada.
        record_start = b'{"id"'
        if not (tail.startswith(record_start) or record_start.startswith(tail)):
            raise ResultsError(f"{path}: a última linha não é um resultado válido")
        logger.warning("eval_truncated_result_discarded", path=str(path))
        with path.open("r+b") as file:
            file.truncate(len(content) - len(tail))
    return outcomes


@dataclass
class Metrics:
    total: int
    infra_errors: int
    evaluated: int
    traps_total: int
    answerable_total: int
    correct: int
    hallucinations: int
    unwarranted_refusals: int
    other_mismatch: int
    invalid_output: int
    unexpected_error: int
    total_tokens: int
    retried: list[EvalOutcome] = field(default_factory=list)

    @property
    def hit_rate(self) -> float:
        return self.correct / self.evaluated if self.evaluated else 0.0

    @property
    def hallucination_rate(self) -> float:
        return self.hallucinations / self.traps_total if self.traps_total else 0.0

    @property
    def unwarranted_refusal_rate(self) -> float:
        return self.unwarranted_refusals / self.answerable_total if self.answerable_total else 0.0


def compute_metrics(outcomes: list[EvalOutcome]) -> Metrics:
    evaluated = [o for o in outcomes if o.verdict != "infra_error"]
    traps = [o for o in evaluated if o.question.expected_status != "answered"]
    answerable = [o for o in evaluated if o.question.expected_status == "answered"]

    def count(items: list[EvalOutcome], verdict: Verdict) -> int:
        return sum(1 for o in items if o.verdict == verdict)

    return Metrics(
        total=len(outcomes),
        infra_errors=len(outcomes) - len(evaluated),
        evaluated=len(evaluated),
        traps_total=len(traps),
        answerable_total=len(answerable),
        correct=count(evaluated, "correct"),
        hallucinations=count(traps, "hallucination"),
        unwarranted_refusals=count(answerable, "unwarranted_refusal"),
        other_mismatch=count(evaluated, "other_mismatch"),
        invalid_output=count(evaluated, "invalid_output"),
        unexpected_error=count(evaluated, "unexpected_error"),
        total_tokens=sum(o.total_tokens for o in outcomes if o.total_tokens is not None),
        retried=[o for o in outcomes if o.retries > 0],
    )


@dataclass(frozen=True)
class ReportContext:
    """De onde vieram as perguntas e, com ``--results``, o que ainda falta avaliar."""

    questions_path: Path = DEFAULT_QUESTIONS_PATH
    results_path: Path | None = None
    # Perguntas do arquivo sem resultado, ou cuja última tentativa foi falha de infraestrutura.
    pending: tuple[GoldenQuestion, ...] = ()


_AMBIGUOUS_NOTE = (
    "**Atenção:** nas perguntas ambíguas, o acerto é conferido só pelo número. Falta a "
    "revisão manual para confirmar se o texto da resposta corresponde à interpretação."
)


def _render_progress(context: ReportContext, evaluated: int) -> list[str]:
    if context.results_path is None:
        return []
    source = f"Resultados lidos de `{context.results_path.as_posix()}`. "
    if not context.pending:
        return [f"{source}Todas as {evaluated} perguntas foram avaliadas.", ""]
    ids = ", ".join(question.id for question in context.pending)
    return [
        f"{source}**Relatório parcial:** {evaluated} de {evaluated + len(context.pending)} "
        f"perguntas avaliadas. Faltam: {ids}. Repita o mesmo comando para retomar.",
        "",
    ]


def _render_categories(outcomes: list[EvalOutcome], pending: list[GoldenQuestion]) -> list[str]:
    """Tabela por ``category``; vazia se nenhuma pergunta tiver categoria."""
    evaluated = [o for o in outcomes if o.verdict != "infra_error"]
    questions = [o.question for o in evaluated] + pending
    if not any(question.category for question in questions):
        return []
    lines = [
        "## Resultado por categoria",
        "",
        "| Categoria | Acertou | Errou | Recusou corretamente | Não avaliada | Total |",
        "|---|---|---|---|---|---|",
    ]
    for category in dict.fromkeys(q.category for q in sorted(questions, key=lambda q: q.id)):
        verdicts = [
            (o.question.expected_status == "answered", o.verdict == "correct")
            for o in evaluated
            if o.question.category == category
        ]
        hits = verdicts.count((True, True))
        refusals = verdicts.count((False, True))
        missing = sum(1 for question in pending if question.category == category)
        lines.append(
            f"| {category or '(sem categoria)'} | {hits} | {len(verdicts) - hits - refusals} | "
            f"{refusals} | {missing} | {len(verdicts) + missing} |"
        )
    lines += [
        "",
        '"Errou" inclui valor errado, recusa indevida, recusa na categoria errada, resposta a '
        'uma pergunta impossível, saída inválida e erro inesperado. "Não avaliada" é falha de '
        "infraestrutura ou pergunta ainda não executada.",
        "",
    ]
    return lines


def _render_ambiguous(outcomes: list[EvalOutcome]) -> list[str]:
    """Resposta completa de cada ambígua avaliada, para revisão manual."""
    ambiguous = [
        o
        for o in outcomes
        if o.question.category == AMBIGUOUS_CATEGORY and o.verdict != "infra_error"
    ]
    if not ambiguous:
        return []
    lines = ["## Perguntas ambíguas para revisão manual", "", _AMBIGUOUS_NOTE, ""]
    for outcome in ambiguous:
        question = outcome.question
        answer = outcome.actual_answer or outcome.detail or "(vazio)"
        lines += [
            f"### {question.id} — {question.question}",
            "",
            f"- **Veredito automático (só pelo número)**: {outcome.verdict}",
            f"- **Status obtido**: `{outcome.actual_status or '(sem resposta)'}`",
            "- **Interpretações cujo valor aparece na resposta**: "
            + ("; ".join(outcome.matched_interpretations) or "nenhuma"),
            f"- **Valores aceitos** (tolerância {question.tolerance}):",
            *(f"  - {a.interpretation}: {a.value}" for a in question.accepted_values),
            "- **`sql_used`**:" + ("" if outcome.sql_used else " (vazio)"),
            *(f"  - `{sql}`" for sql in outcome.sql_used),
            "- **Revisão manual da interpretação**: pendente",
            "- **Resposta completa**:",
            "",
            *(f"> {line}".rstrip() for line in answer.splitlines()),
            "",
        ]
    return lines


def render_report(
    metrics: Metrics,
    outcomes: list[EvalOutcome],
    *,
    base_url: str,
    prompt_fingerprint: str,
    context: ReportContext | None = None,
) -> str:
    context = context or ReportContext()
    has_results = context.results_path is not None
    infra_questions = [o.question for o in outcomes if o.verdict == "infra_error"]
    pending = list(context.pending) if has_results else infra_questions
    has_ambiguous = any(o.question.category == AMBIGUOUS_CATEGORY for o in outcomes)
    tokens_scope = "no total, somando as execuções retomadas" if has_results else "nesta execução"
    invalid_output_extra = (
        " Inclui a recusa automática da API após `tool_use_failed` persistente."
        if has_results
        else ""
    )
    lines: list[str] = [
        "# Relatório de avaliação do agente",
        "",
        f"Gerado por `scripts/run_eval.py` contra `{base_url}`, usando "
        f"`{context.questions_path.as_posix()}` ({metrics.total} perguntas).",
        "",
        *_render_progress(context, metrics.evaluated),
        f"`SYSTEM_PROMPT` (fingerprint sha256[:12]): `{prompt_fingerprint}` — ver "
        "`src/data_agent/prompts.py`. Um fingerprint diferente do de uma execução "
        "anterior é a evidência de que o prompt mudou entre as duas.",
        "",
        f"Tokens consumidos {tokens_scope} (soma de `X-Total-Tokens` por chamada, "
        f"quando disponível): **{metrics.total_tokens}**.",
        "",
        "## Métricas principais",
        "",
        "As três métricas abaixo excluem itens marcados como falha de "
        f"infraestrutura ({metrics.infra_errors} de {metrics.total} — ver seção "
        "correspondente): rate limit, timeout ou erro 5xx da Groq não é "
        "atribuível ao raciocínio do agente.",
        "",
        "| Métrica | Valor | Base |",
        "|---|---|---|",
        f"| Taxa de acerto | {metrics.hit_rate:.1%} | {metrics.correct}/{metrics.evaluated} |",
        (
            f"| Taxa de alucinação | {metrics.hallucination_rate:.1%} | "
            f"{metrics.hallucinations}/{metrics.traps_total} (perguntas-armadilha) |"
        ),
        (
            f"| Taxa de recusa indevida | {metrics.unwarranted_refusal_rate:.1%} | "
            f"{metrics.unwarranted_refusals}/{metrics.answerable_total} (perguntas respondíveis) |"
        ),
        "",
        *([_AMBIGUOUS_NOTE, ""] if has_ambiguous else []),
        *_render_categories(outcomes, pending),
        "## Outras categorias (fora das três métricas principais)",
        "",
        "| Categoria | Contagem | O que significa |",
        "|---|---|---|",
        (
            f"| Falha de infraestrutura | {metrics.infra_errors} | Rate limit/timeout/erro "
            "5xx da Groq — excluída das métricas acima, listada abaixo. |"
        ),
        (
            f"| Saída não estruturada | {metrics.invalid_output} | O `parser_model` não "
            "devolveu um JSON válido (ver ADR-0004/ADR-0006); a Groq respondeu, mas fora do "
            "schema — não é rate limit nem hallucination/recusa indevida por definição, mas "
            f"conta contra a taxa de acerto.{invalid_output_extra} |"
        ),
        (
            f"| Erro inesperado | {metrics.unexpected_error} | Exceção não tratada no agente "
            "ou numa tool — bug real, investigar. |"
        ),
        (
            f"| Recusa/resposta na categoria errada | {metrics.other_mismatch} | Ex.: recusou "
            "com `out_of_scope` quando o gabarito era `insufficient_data` (ou vice-versa), ou "
            "respondeu com um número que não bate com o gabarito. Conta contra a taxa de "
            "acerto, mas não é hallucination nem recusa indevida pela definição estrita "
            "usada aqui. |"
        ),
        "",
        "## Itens que precisaram de retry",
        "",
    ]

    if metrics.retried:
        lines.append("| ID | Pergunta | Tentativas extras |")
        lines.append("|---|---|---|")
        for outcome in metrics.retried:
            lines.append(
                f"| {outcome.question.id} | {outcome.question.question} | {outcome.retries} |"
            )
    else:
        lines.append("Nenhum item precisou de retry nesta execução.")
    lines.append("")

    lines.append("## Detalhe por pergunta")
    lines.append("")
    lines.append(
        "| ID | Status esperado | Status obtido | Veredito | Retries | Tokens | Pergunta |"
    )
    lines.append("|---|---|---|---|---|---|---|")
    for outcome in outcomes:
        tokens = outcome.total_tokens if outcome.total_tokens is not None else "-"
        lines.append(
            f"| {outcome.question.id} | {outcome.question.expected_status} | "
            f"{outcome.actual_status or outcome.detail} | {outcome.verdict} | "
            f"{outcome.retries} | {tokens} | {outcome.question.question} |"
        )
    lines.append("")

    lines += _render_ambiguous(outcomes)

    # Só para vereditos que não bateram o esperado (correct/infra_error ficam
    # de fora — infra_error nem chegou a produzir uma AgentAnswer real) — o
    # texto completo de `answer`/`sql_used` é o que falta pra diagnosticar um
    # other_mismatch/hallucination/unwarranted_refusal sem rodar de novo
    # contra a API (ver achado de q01 em docs/adrs/0009-...md).
    mismatches = [o for o in outcomes if o.verdict not in ("correct", "infra_error")]
    lines.append("## Diagnóstico de mismatches")
    lines.append("")
    if mismatches:
        for outcome in mismatches:
            lines.append(f"### {outcome.question.id} — {outcome.verdict}")
            lines.append("")
            lines.append(f"- **Pergunta**: {outcome.question.question}")
            lines.append(
                f"- **Esperado**: `{outcome.question.expected_status}`"
                + (
                    f" (valor {outcome.question.expected_value}, tolerância "
                    f"{outcome.question.tolerance})"
                    if outcome.question.expected_value is not None
                    else ""
                )
            )
            lines.append(f"- **Status obtido**: `{outcome.actual_status or '(sem resposta)'}`")
            answer = outcome.actual_answer or outcome.detail or "(vazio)"
            lines.append(f"- **Resposta completa (`answer`)**: {answer}")
            if outcome.sql_used:
                lines.append("- **`sql_used`**:")
                for sql in outcome.sql_used:
                    lines.append(f"  - `{sql}`")
            else:
                lines.append("- **`sql_used`**: (vazio)")
            lines.append("")
    else:
        lines.append("Nenhum mismatch nesta execução.")
        lines.append("")

    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS_PATH)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=f"Relatório. Padrão: {DEFAULT_REPORT_PATH}, ou o caminho de --results com .md.",
    )
    parser.add_argument(
        "--results",
        type=Path,
        default=None,
        help="Arquivo .jsonl onde cada resultado é salvo; repetir o comando retoma a avaliação.",
    )
    parser.add_argument(
        "--ids",
        default=None,
        help="Lista de ids separados por vírgula (ex.: q11,q22) para rodar só um subconjunto.",
    )
    parser.add_argument("--throttle-seconds", type=float, default=DEFAULT_THROTTLE_SECONDS)
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES)
    parser.add_argument("--backoff-base-seconds", type=float, default=DEFAULT_BACKOFF_BASE_SECONDS)
    parser.add_argument("--backoff-factor", type=float, default=DEFAULT_BACKOFF_FACTOR)
    parser.add_argument("--backoff-max-seconds", type=float, default=DEFAULT_BACKOFF_MAX_SECONDS)
    parser.add_argument("--http-timeout-seconds", type=float, default=DEFAULT_HTTP_TIMEOUT_SECONDS)
    return parser.parse_args(argv)


def _run_questions(
    questions: list[GoldenQuestion],
    args: argparse.Namespace,
    *,
    saved: dict[str, EvalOutcome],
    prompt_fingerprint: str,
) -> bool:
    """Avalia ``questions``, guardando cada resultado em ``saved`` (e em ``--results``).

    Devolve ``False`` se parou antes do fim por falhas de infraestrutura seguidas.
    """
    results_path: Path | None = args.results
    retry_config = RetryConfig(
        max_retries=args.max_retries,
        backoff_base=args.backoff_base_seconds,
        backoff_factor=args.backoff_factor,
        backoff_max=args.backoff_max_seconds,
        rate_limit_is_infra=results_path is not None,
    )
    consecutive_infra_errors = 0
    with httpx.Client(timeout=args.http_timeout_seconds) as client:
        for question in questions:
            outcome = evaluate_question(
                client,
                args.base_url,
                question,
                throttle_seconds=args.throttle_seconds,
                retry_config=retry_config,
            )
            if results_path is not None:
                outcome = _reclassify_failed_generation(outcome)
                append_result(results_path, outcome, prompt_fingerprint)
            saved[question.id] = outcome

            is_infra = outcome.verdict == "infra_error"
            consecutive_infra_errors = consecutive_infra_errors + 1 if is_infra else 0
            if (
                results_path is not None
                and consecutive_infra_errors >= MAX_CONSECUTIVE_INFRA_ERRORS
            ):
                logger.error("eval_run_stopped", consecutive_infra_errors=consecutive_infra_errors)
                return False
    return True


def _resolve_output(args: argparse.Namespace) -> Path:
    results_path: Path | None = args.results
    output: Path | None = args.output
    if output is None:
        output = results_path.with_suffix(".md") if results_path else DEFAULT_REPORT_PATH
    if results_path is not None and output.resolve() == results_path.resolve():
        raise ResultsError("--results e o relatório não podem ser o mesmo arquivo")
    return output


def _print_summary(metrics: Metrics, prompt_fingerprint: str, *, has_results: bool) -> None:
    print(f"SYSTEM_PROMPT fingerprint: {prompt_fingerprint}")
    print(f"Taxa de acerto: {metrics.hit_rate:.1%} ({metrics.correct}/{metrics.evaluated})")
    print(
        f"Taxa de alucinação: {metrics.hallucination_rate:.1%} "
        f"({metrics.hallucinations}/{metrics.traps_total})"
    )
    print(
        f"Taxa de recusa indevida: {metrics.unwarranted_refusal_rate:.1%} "
        f"({metrics.unwarranted_refusals}/{metrics.answerable_total})"
    )
    print(f"Falhas de infraestrutura (excluídas): {metrics.infra_errors}/{metrics.total}")
    scope = "no total" if has_results else "nesta execução"
    print(f"Tokens consumidos {scope}: {metrics.total_tokens}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    prompt_fingerprint = _prompt_fingerprint()
    logger.info(
        "eval_run_started",
        prompt_fingerprint=prompt_fingerprint,
        base_url=args.base_url,
        questions_file=str(args.questions),
        ids_filter=args.ids,
    )

    questions = load_questions(args.questions)
    saved: dict[str, EvalOutcome] = {}
    try:
        output = _resolve_output(args)
        if args.results:
            saved = load_results(args.results, questions, prompt_fingerprint)
            args.results.parent.mkdir(parents=True, exist_ok=True)
    except ResultsError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1

    def is_pending(question: GoldenQuestion) -> bool:
        return question.id not in saved or saved[question.id].verdict == "infra_error"

    wanted = set(args.ids.split(",")) if args.ids else {question.id for question in questions}
    to_run = [q for q in questions if q.id in wanted and is_pending(q)]
    completed = _run_questions(to_run, args, saved=saved, prompt_fingerprint=prompt_fingerprint)

    outcomes = [saved[question.id] for question in questions if question.id in saved]
    pending = tuple(q for q in questions if is_pending(q)) if args.results else ()
    metrics = compute_metrics(outcomes)
    report = render_report(
        metrics,
        outcomes,
        base_url=args.base_url,
        prompt_fingerprint=prompt_fingerprint,
        context=ReportContext(args.questions, args.results, pending),
    )
    output.write_text(report, encoding="utf-8")

    _print_summary(metrics, prompt_fingerprint, has_results=args.results is not None)
    print(f"Relatório escrito em {output}")
    if not completed:
        print(
            f"AVISO: execução interrompida após {MAX_CONSECUTIVE_INFRA_ERRORS} perguntas seguidas "
            "com falha de infraestrutura."
        )
    if pending:
        print(f"Faltam {len(pending)} perguntas. Repita o mesmo comando para retomar.")
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
