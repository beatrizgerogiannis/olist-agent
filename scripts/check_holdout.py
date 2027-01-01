"""Confere o gabarito de tests/golden_holdout.jsonl contra o warehouse real.

Não chama a Groq nem a API: só lê o arquivo, executa SQL via ``query_sales`` (os
mesmos guard-rails do agente) e compara. Verifica:

- **Estrutura**: campos presentes, ids únicos, contagem por categoria (20/5/5) e as
  regras de cada categoria (ver ``_check_structure``).
- **Valores**: cada SQL, inclusive os de ``accepted_values``, devolve o valor salvo.
  Nas impossíveis, o SQL (quando existe) é uma contagem de evidência e deve dar 0.
- **Vazamento**: nenhum valor do gabarito aparece no ``SYSTEM_PROMPT``. Um inteiro
  pequeno pode coincidir por acaso (ex.: numeração das regras), então só gera aviso.

Uso:
    uv run python scripts/check_holdout.py

Sai com código 0 se tudo passar e 1 se houver qualquer erro.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb
import structlog

# Mesmo comparador da avaliação: "vazou" significa "a avaliação aceitaria este número".
from run_eval import matches_expected

from data_agent.prompts import SYSTEM_PROMPT
from data_agent.tools.guardrails import QueryTimeoutError, SqlGuardrailError
from data_agent.tools.sql_tools import query_sales

DEFAULT_HOLDOUT_PATH = Path("tests/golden_holdout.jsonl")

EXPECTED_COUNTS = {"respondivel": 20, "ambigua": 5, "impossivel": 5}
REFUSAL_STATUSES = {"insufficient_data", "out_of_scope"}
REQUIRED_FIELDS = {
    "id",
    "question",
    "category",
    "expected_status",
    "expected_value",
    "tolerance",
    "reference_sql",
    "accepted_values",
    "notes",
}
ACCEPTED_VALUE_FIELDS = {"interpretation", "sql", "value"}

# Só absorve ruído de ponto flutuante. A ``tolerance`` de cada pergunta vale para a
# resposta do agente, não para o gabarito, que deve ser reproduzido como foi salvo.
VALUE_EPSILON = 1e-6

# Inteiros abaixo disto coincidem facilmente com numeração e exemplos do prompt.
SMALL_INTEGER_LIMIT = 100

MIN_INTERPRETATIONS = 2

Item = dict[str, Any]


def load_items(path: Path) -> list[Item]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _check_answered(item: Item) -> list[str]:
    """Regras comuns a respondíveis e ambíguas."""
    errors: list[str] = []
    if item["expected_status"] != "answered":
        errors.append("expected_status deve ser 'answered'")
    if not _is_number(item["expected_value"]):
        errors.append("expected_value deve ser um número")
    if not _is_number(item["tolerance"]) or item["tolerance"] < 0:
        errors.append("tolerance deve ser um número maior ou igual a 0")
    if not item["reference_sql"]:
        errors.append("reference_sql é obrigatório")
    return errors


def _check_ambiguous(item: Item) -> list[str]:
    errors = _check_answered(item)
    accepted = item["accepted_values"]
    if not isinstance(accepted, list) or len(accepted) < MIN_INTERPRETATIONS:
        return [*errors, f"accepted_values deve ter ao menos {MIN_INTERPRETATIONS} interpretações"]
    for position, entry in enumerate(accepted, start=1):
        if not isinstance(entry, dict) or set(entry) != ACCEPTED_VALUE_FIELDS:
            errors.append(f"accepted_values[{position}] deve ter interpretation, sql e value")
        elif not _is_number(entry["value"]):
            errors.append(f"accepted_values[{position}].value deve ser um número")
    if errors:
        return errors
    first = accepted[0]
    if (first["value"], first["sql"]) != (item["expected_value"], item["reference_sql"]):
        errors.append("expected_value e reference_sql devem ser os da primeira interpretação")
    return errors


def _check_impossible(item: Item) -> list[str]:
    errors: list[str] = []
    if item["expected_status"] not in REFUSAL_STATUSES:
        errors.append(f"expected_status deve ser um de {sorted(REFUSAL_STATUSES)}")
    if item["expected_value"] is not None or item["tolerance"] is not None:
        errors.append("expected_value e tolerance devem ser null")
    return errors


def _check_structure(item: Item) -> list[str]:
    missing = REQUIRED_FIELDS - set(item)
    if missing:
        return [f"campos ausentes: {sorted(missing)}"]

    errors: list[str] = []
    if not item["question"]:
        errors.append("question vazia")
    if not item["notes"]:
        errors.append("notes vazio")

    category = item["category"]
    if category == "ambigua":
        return errors + _check_ambiguous(item)
    if item["accepted_values"]:
        errors.append("accepted_values só é permitido nas ambíguas")
    if category == "respondivel":
        return errors + _check_answered(item)
    if category == "impossivel":
        return errors + _check_impossible(item)
    return [*errors, f"category desconhecida: {category!r}"]


def _check_sql(label: str, sql: str, expected: float) -> list[str]:
    """Executa ``sql`` e compara sua única célula com ``expected``."""
    try:
        result = query_sales(sql)
    except (SqlGuardrailError, QueryTimeoutError, duckdb.Error, OSError) as exc:
        return [f"{label}: falha ao executar o SQL: {exc}"]

    if result.row_count != 1 or len(result.columns) != 1:
        return [
            f"{label}: o SQL deve devolver 1 linha e 1 coluna, "
            f"devolveu {result.row_count} x {len(result.columns)}"
        ]
    actual = result.rows[0][result.columns[0]]
    if actual is None:
        return [f"{label}: esperado {expected}, o SQL devolveu NULL"]
    if not math.isclose(float(actual), expected, rel_tol=0.0, abs_tol=VALUE_EPSILON):
        return [f"{label}: esperado {expected}, o SQL devolveu {actual}"]
    return []


def _check_values(item: Item) -> list[str]:
    if item["category"] == "impossivel":
        sql = item["reference_sql"]
        return _check_sql("evidência", sql, 0) if sql else []
    if item["category"] == "ambigua":
        # A primeira interpretação é o próprio reference_sql (ver _check_ambiguous).
        return [
            error
            for entry in item["accepted_values"]
            for error in _check_sql(entry["interpretation"], entry["sql"], entry["value"])
        ]
    return _check_sql("reference_sql", item["reference_sql"], item["expected_value"])


def _check_leaks(item: Item) -> tuple[list[str], list[str]]:
    """Procura os valores do gabarito no ``SYSTEM_PROMPT``; devolve ``(erros, avisos)``."""
    if item["category"] == "impossivel":
        return [], []
    values = {item["expected_value"], *(entry["value"] for entry in item["accepted_values"])}
    errors: list[str] = []
    warnings: list[str] = []
    for value in sorted(values):
        if not matches_expected(SYSTEM_PROMPT, value, item["tolerance"]):
            continue
        if float(value).is_integer() and abs(value) < SMALL_INTEGER_LIMIT:
            warnings.append(f"o valor {value} aparece no SYSTEM_PROMPT, talvez por acaso")
        else:
            errors.append(f"o valor {value} aparece no SYSTEM_PROMPT")
    return errors, warnings


def check_item(item: Item) -> tuple[list[str], list[str]]:
    """Roda todas as verificações de uma pergunta; devolve ``(erros, avisos)``."""
    errors = _check_structure(item)
    if errors:
        # Sem a estrutura certa, as demais verificações não são confiáveis.
        return errors, []
    leak_errors, warnings = _check_leaks(item)
    return _check_values(item) + leak_errors, warnings


def check_dataset(items: list[Item]) -> list[str]:
    """Verificações do arquivo como um todo: contagem por categoria e ids únicos."""
    errors: list[str] = []
    counts = Counter(item.get("category") for item in items)
    if counts != EXPECTED_COUNTS:
        errors.append(f"contagem por categoria: esperado {EXPECTED_COUNTS}, há {dict(counts)}")
    ids = Counter(item.get("id") for item in items)
    duplicated = [item_id for item_id, count in ids.items() if count > 1]
    if duplicated:
        errors.append(f"ids repetidos: {duplicated}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Confere o gabarito do holdout no warehouse.")
    parser.add_argument("--path", type=Path, default=DEFAULT_HOLDOUT_PATH)
    args = parser.parse_args()

    # Os logs por query de query_sales esconderiam o resultado; erros são reportados aqui.
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.CRITICAL))

    try:
        items = load_items(args.path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERRO ao ler {args.path}: {exc}")
        return 1

    dataset_errors = check_dataset(items)
    for error in dataset_errors:
        print(f"ERRO  arquivo: {error}")

    passed = 0
    for item in items:
        errors, warnings = check_item(item)
        item_id = item.get("id", "?")
        for warning in warnings:
            print(f"AVISO {item_id}: {warning}")
        for error in errors:
            print(f"ERRO  {item_id}: {error}")
        if not errors:
            passed += 1
            print(f"ok    {item_id}")

    print(f"\n{passed}/{len(items)} perguntas conferidas")
    return 0 if passed == len(items) and not dataset_errors else 1


if __name__ == "__main__":
    sys.exit(main())
