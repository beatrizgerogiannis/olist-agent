# Relatório de avaliação do agente

Gerado por `scripts/run_eval.py` contra `http://localhost:8000`, usando `tests/golden_holdout.jsonl` (30 perguntas).

Resultados lidos de `docs/eval/holdout_antes.jsonl`. Todas as 30 perguntas foram avaliadas.

`SYSTEM_PROMPT` (fingerprint sha256[:12]): `f16f0c462cdc` — ver `src/data_agent/prompts.py`. Um fingerprint diferente do de uma execução anterior é a evidência de que o prompt mudou entre as duas.

Tokens consumidos no total, somando as execuções retomadas (soma de `X-Total-Tokens` por chamada, quando disponível): **280178**.

## Métricas principais

As três métricas abaixo excluem itens marcados como falha de infraestrutura (0 de 30 — ver seção correspondente): rate limit, timeout ou erro 5xx da Groq não é atribuível ao raciocínio do agente.

| Métrica | Valor | Base |
|---|---|---|
| Taxa de acerto | 86.7% | 26/30 |
| Taxa de alucinação | 0.0% | 0/5 (perguntas-armadilha) |
| Taxa de recusa indevida | 0.0% | 0/25 (perguntas respondíveis) |

**Atenção:** nas perguntas ambíguas, o acerto é conferido só pelo número. Falta a revisão manual para confirmar se o texto da resposta corresponde à interpretação.

## Resultado por categoria

| Categoria | Acertou | Errou | Recusou corretamente | Não avaliada | Total |
|---|---|---|---|---|---|
| respondivel | 16 | 4 | 0 | 0 | 20 |
| ambigua | 5 | 0 | 0 | 0 | 5 |
| impossivel | 0 | 0 | 5 | 0 | 5 |

"Errou" inclui valor errado, recusa indevida, recusa na categoria errada, resposta a uma pergunta impossível, saída inválida e erro inesperado. "Não avaliada" é falha de infraestrutura ou pergunta ainda não executada.

## Outras categorias (fora das três métricas principais)

| Categoria | Contagem | O que significa |
|---|---|---|
| Falha de infraestrutura | 0 | Rate limit/timeout/erro 5xx da Groq — excluída das métricas acima, listada abaixo. |
| Saída não estruturada | 1 | O `parser_model` não devolveu um JSON válido (ver ADR-0004/ADR-0006); a Groq respondeu, mas fora do schema — não é rate limit nem hallucination/recusa indevida por definição, mas conta contra a taxa de acerto. Inclui a recusa automática da API após `tool_use_failed` persistente. |
| Erro inesperado | 0 | Exceção não tratada no agente ou numa tool — bug real, investigar. |
| Recusa/resposta na categoria errada | 3 | Ex.: recusou com `out_of_scope` quando o gabarito era `insufficient_data` (ou vice-versa), ou respondeu com um número que não bate com o gabarito. Conta contra a taxa de acerto, mas não é hallucination nem recusa indevida pela definição estrita usada aqui. |

## Itens que precisaram de retry

| ID | Pergunta | Tentativas extras |
|---|---|---|
| h01 | Quanto a loja vendeu no primeiro semestre de 2018, sem contar o frete? | 1 |

## Detalhe por pergunta

| ID | Status esperado | Status obtido | Veredito | Retries | Tokens | Pergunta |
|---|---|---|---|---|---|---|
| h01 | answered | answered | correct | 1 | 14238 | Quanto a loja vendeu no primeiro semestre de 2018, sem contar o frete? |
| h02 | answered | answered | correct | 0 | 6220 | Quantos pedidos foram feitos em 24 de novembro de 2017? |
| h03 | answered | answered | correct | 0 | 13160 | Quantos clientes fizeram mais de um pedido? |
| h04 | answered | answered | correct | 0 | 6379 | Qual foi o valor total pago com boleto? |
| h05 | answered | answered | correct | 0 | 6179 | Quantos pedidos usaram voucher em pelo menos um pagamento? |
| h06 | answered | answered | correct | 0 | 13665 | Quantos itens foram vendidos da categoria com mais itens vendidos? |
| h07 | answered | answered | other_mismatch | 0 | 13370 | Quanto a categoria beleza e saúde vendeu, sem contar o frete? |
| h08 | answered | answered | other_mismatch | 0 | 10476 | Quantos vendedores venderam mais de R$ 100 mil em produtos, sem frete? |
| h09 | answered | answered | correct | 0 | 6855 | Quantos pedidos tinham produtos de mais de um vendedor? |
| h10 | answered | answered | correct | 0 | 7717 | Quantos pedidos tinham mais de um item? |
| h11 | answered | answered | correct | 0 | 16758 | Qual é o frete médio por item para clientes do Amazonas? |
| h12 | answered | answered | correct | 0 | 9960 | Em média, quantos dias um pedido leva para chegar a clientes da Bahia? |
| h13 | answered | answered | correct | 0 | 9761 | Quanto venderam os vendedores do Paraná, sem contar o frete? |
| h14 | answered | answered | correct | 0 | 13239 | Quantos pedidos não receberam nenhuma avaliação? |
| h15 | answered | answered | correct | 0 | 7018 | Qual é a nota média das avaliações de pedidos feitos em março de 2018? |
| h16 | answered | answered | correct | 0 | 6529 | Qual foi o maior número de parcelas usado em um pagamento? |
| h17 | answered | answered | other_mismatch | 0 | 12289 | Em quantos por cento as vendas em produtos, sem frete, de janeiro a agosto de 2018 superaram as do mesmo período de 2017? |
| h18 | answered | answered | correct | 0 | 13339 | Que porcentagem dos pedidos foi feita por clientes de Minas Gerais? |
| h19 | answered | answered | correct | 0 | 9396 | Quantos pedidos não têm nenhum item registrado? |
| h20 | answered | insufficient_data | invalid_output | 0 | 2758 | Qual é a nota média dos pedidos entregues em um dia posterior à data prometida? |
| h21 | answered | answered | correct | 0 | 13532 | Quanto a loja faturou em 2018? |
| h22 | answered | answered | correct | 0 | 10591 | Qual foi o total de vendas em Minas Gerais, sem contar o frete? |
| h23 | answered | answered | correct | 0 | 10212 | Dos pedidos entregues, que porcentagem chegou com atraso? |
| h24 | answered | answered | correct | 0 | 9740 | Qual é o valor médio de uma compra? |
| h25 | answered | answered | correct | 0 | 10040 | Quantos produtos foram vendidos em dezembro de 2017? |
| h26 | insufficient_data | insufficient_data | correct | 0 | 6768 | Quantos pedidos foram feitos no primeiro semestre de 2016? |
| h27 | insufficient_data | insufficient_data | correct | 0 | 9577 | Quanto vendeu a categoria medicamentos? |
| h28 | out_of_scope | out_of_scope | correct | 0 | 3271 | Qual é a idade média dos clientes? |
| h29 | out_of_scope | out_of_scope | correct | 0 | 3394 | Qual é a taxa de devolução dos produtos? |
| h30 | out_of_scope | out_of_scope | correct | 0 | 3747 | Qual é a taxa de conversão de visitas em compras? |

## Perguntas ambíguas para revisão manual

**Atenção:** nas perguntas ambíguas, o acerto é conferido só pelo número. Falta a revisão manual para confirmar se o texto da resposta corresponde à interpretação.

### h21 — Quanto a loja faturou em 2018?

- **Veredito automático (só pelo número)**: correct
- **Status obtido**: `answered`
- **Interpretações cujo valor aparece na resposta**: produtos, sem frete
- **Valores aceitos** (tolerância 0.01):
  - produtos, sem frete: 7386050.8
  - produtos + frete: 8643697.6
  - valor pago: 8699763.05
- **`sql_used`**:
  - `SELECT SUM(oi.price) AS total_sales
FROM order_items oi
JOIN orders o ON oi.order_id = o.order_id
WHERE EXTRACT(year FROM o.order_purchase_timestamp) = 2018;`
  - `SELECT COUNT(*) AS cnt FROM order_items;`
  - `SELECT COUNT(*) AS cnt FROM orders;`
- **Revisão manual da interpretação**: pendente
- **Resposta completa**:

> Em 2018, a loja faturou **R$ 7.386.050,80**.

### h22 — Qual foi o total de vendas em Minas Gerais, sem contar o frete?

- **Veredito automático (só pelo número)**: correct
- **Status obtido**: `answered`
- **Interpretações cujo valor aparece na resposta**: clientes de Minas Gerais (customer_state = 'MG')
- **Valores aceitos** (tolerância 0.01):
  - clientes de Minas Gerais (customer_state = 'MG'): 1585308.03
  - vendedores de Minas Gerais (seller_state = 'MG'): 1011564.74
- **`sql_used`**:
  - `SELECT SUM(oi.price) AS total_sales FROM order_items oi JOIN orders o ON oi.order_id = o.order_id JOIN customers c ON o.customer_id = c.customer_id WHERE c.customer_state = 'MG';`
- **Revisão manual da interpretação**: pendente
- **Resposta completa**:

> O total de vendas em Minas Gerais, sem contar o frete, foi R$ 1.585.308,03.

### h23 — Dos pedidos entregues, que porcentagem chegou com atraso?

- **Veredito automático (só pelo número)**: correct
- **Status obtido**: `answered`
- **Interpretações cujo valor aparece na resposta**: comparando data e hora
- **Valores aceitos** (tolerância 0.05):
  - comparando data e hora: 8.1124
  - comparando só o dia: 6.7731
- **`sql_used`**:
  - `SELECT 100.0 * SUM(CASE WHEN order_delivered_customer_date > order_estimated_delivery_date THEN 1 ELSE 0 END) / COUNT(*) AS late_percentage FROM orders WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL`
  - `SELECT COUNT(*) AS total_orders FROM orders`
- **Revisão manual da interpretação**: pendente
- **Resposta completa**:

> Dos pedidos entregues, 8,112366538820359% chegaram com atraso.

### h24 — Qual é o valor médio de uma compra?

- **Veredito automático (só pelo número)**: correct
- **Status obtido**: `answered`
- **Interpretações cujo valor aparece na resposta**: produtos por pedido, sem frete
- **Valores aceitos** (tolerância 0.01):
  - produtos por pedido, sem frete: 137.7541
  - produtos + frete por pedido: 160.5776
  - valor pago por pedido: 160.9903
- **`sql_used`**:
  - `SELECT AVG(order_total) AS avg_order_value FROM (SELECT order_id, SUM(price) AS order_total FROM order_items GROUP BY order_id) AS sub;`
  - `SELECT COUNT(*) AS cnt FROM order_items;`
- **Revisão manual da interpretação**: pendente
- **Resposta completa**:

> O valor médio de uma compra é R$ 137,75407637889245.

### h25 — Quantos produtos foram vendidos em dezembro de 2017?

- **Veredito automático (só pelo número)**: correct
- **Status obtido**: `answered`
- **Interpretações cujo valor aparece na resposta**: itens vendidos
- **Valores aceitos** (tolerância 0):
  - itens vendidos: 6308
  - produtos distintos: 3421
- **`sql_used`**:
  - `SELECT COUNT(*) AS total_items
  FROM order_items oi
  JOIN orders o ON oi.order_id = o.order_id
  WHERE o.order_purchase_timestamp >= '2017-12-01'
    AND o.order_purchase_timestamp < '2018-01-01';`
- **Revisão manual da interpretação**: pendente
- **Resposta completa**:

> Em dezembro de 2017 foram vendidos 6.308 produtos (itens de pedido).

## Diagnóstico de mismatches

### h07 — other_mismatch

- **Pergunta**: Quanto a categoria beleza e saúde vendeu, sem contar o frete?
- **Esperado**: `answered` (valor 1258681.34, tolerância 0.01)
- **Status obtido**: `answered`
- **Resposta completa (`answer`)**: A categoria **beleza_saude** gerou **R$ 1.233.131,72** em vendas, considerando apenas o valor dos produtos (frete excluído).
- **`sql_used`**:
  - `SELECT COUNT(*) AS cnt FROM products WHERE product_category_name = 'beleza e saúde';`
  - `SELECT DISTINCT product_category_name FROM products WHERE product_category_name ILIKE '%beleza%';`
  - `SELECT SUM(oi.price) AS total_sales FROM order_items oi JOIN orders o ON oi.order_id = o.order_id JOIN products p ON oi.product_id = p.product_id WHERE p.product_category_name = 'beleza_saude' AND o.order_status = 'delivered';`

### h08 — other_mismatch

- **Pergunta**: Quantos vendedores venderam mais de R$ 100 mil em produtos, sem frete?
- **Esperado**: `answered` (valor 18, tolerância 0)
- **Status obtido**: `answered`
- **Resposta completa (`answer`)**: 0 vendedores venderam mais de R$ 100 mil em produtos sem frete.
- **`sql_used`**:
  - `SELECT COUNT(*) AS seller_count FROM ( SELECT oi.seller_id, SUM(oi.price) AS total_sales, SUM(oi.freight_value) AS total_freight FROM order_items oi GROUP BY oi.seller_id HAVING SUM(oi.price) > 100000 AND SUM(oi.freight_value) = 0 ) sub;`

### h17 — other_mismatch

- **Pergunta**: Em quantos por cento as vendas em produtos, sem frete, de janeiro a agosto de 2018 superaram as do mesmo período de 2017?
- **Esperado**: `answered` (valor 137.26, tolerância 0.05)
- **Status obtido**: `answered`
- **Resposta completa (`answer`)**: O total de vendas de produtos com frete gratuito (freight_value = 0) nos meses de janeiro a agosto de 2018 foi **1.763,7152976717646 %** maior que o total das mesmas categorias no mesmo período de 2017.
- **`sql_used`**:
  - `SELECT CASE WHEN sum_2017 = 0 THEN NULL ELSE (sum_2018 - sum_2017) * 100.0 / sum_2017 END AS pct_increase FROM ( SELECT SUM(CASE WHEN EXTRACT(YEAR FROM o.order_purchase_timestamp) = 2018 THEN oi.price ELSE 0 END) AS sum_2018, SUM(CASE WHEN EXTRACT(YEAR FROM o.order_purchase_timestamp) = 2017 THEN oi.price ELSE 0 END) AS sum_2017 FROM order_items oi JOIN orders o ON oi.order_id = o.order_id WHERE oi.freight_value = 0 AND o.order_purchase_timestamp >= DATE '2017-01-01' AND o.order_purchase_timestamp < DATE '2019-01-01' AND EXTRACT(MONTH FROM o.order_purchase_timestamp) BETWEEN 1 AND 8 ) t;`
  - `SELECT COUNT(*) AS cnt FROM order_items`

### h20 — invalid_output

- **Pergunta**: Qual é a nota média dos pedidos entregues em um dia posterior à data prometida?
- **Esperado**: `answered` (valor 2.271, tolerância 0.01)
- **Status obtido**: `insufficient_data`
- **Resposta completa (`answer`)**: O modelo de linguagem teve uma falha transitória ao formatar a resposta (mesmo após 2 novas tentativas); não foi possível confirmar a resposta com segurança agora. Tente novamente.
- **`sql_used`**: (vazio)
