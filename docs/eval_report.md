# Relatório de avaliação do agente

Gerado por `scripts/run_eval.py` contra `http://localhost:8000`, usando `tests/golden_questions.jsonl` (28 perguntas).

`SYSTEM_PROMPT` (fingerprint sha256[:12]): **`f16f0c462cdc`** — ver `src/data_agent/prompts.py`. Fingerprint anterior registrado (rodada de 2026-09-24, ver "Histórico" abaixo): `9754673533d3`. Mudou porque, no mesmo dia 2026-09-24 (depois da revalidação abaixo, ver "Histórico"), a única menção literal ao nome da classe `AgentAnswer` no prompt foi reescrita para descrever os campos esperados por nome em vez de citar a classe — mitigação para o bug `tool_use_failed` documentado em "Histórico".

Verificação de orçamento Groq feita **antes** de rodar, aprendendo com o achado da sessão anterior (headers de rate limit e traces do Langfuse não revelam o teto diário real — só a mensagem de erro revela, e só depois de estourá-lo, ver "Histórico"): em vez de confiar num probe, foi feita uma **chamada única e barata primeiro** (`q01`, sabidamente rápida e correta) e só depois de confirmar sucesso limpo (200, 6.281 tokens, resposta correta) é que o resto da validação prosseguiu — como pedido.

Tokens consumidos **hoje** (2026-09-28), somando as três etapas descritas na seção "Revisão" abaixo: **242.748** — 6.281 na chamada única de checagem de orçamento + 48.963 validando as 7 perguntas pendentes (`q12`, `q16`, `q17`, `q18`, `q19`, `q22`, `q28`, 1x cada) + 187.504 na suíte completa de 28 perguntas (`--throttle-seconds 15`, evitando o rate limit do próprio harness — ver achado 1 do "Histórico"). Todos os números vêm direto da soma de `X-Total-Tokens` por chamada.

> ✅ **A mitigação do `tool_use_failed` (retry ampliado + prompt reescrito, ver "Histórico" → rodada de 2026-09-24) foi confirmada eficaz nesta rodada.** A nota de alerta que estava aqui antes foi removida: a taxa de recusa indevida caiu de 37,5% (6/16, rodada de 2026-09-24) para **0,0% (0/16)** nesta rodada, com a suíte completa em 100% de acerto. Mais detalhe: `tool_use_failed` ainda ocorreu 2 vezes durante a suíte completa desta rodada (`q04`, `q19`) — mas as duas se recuperaram sozinhas na 2ª tentativa (das até 3 agora permitidas), sem nenhum impacto no resultado final. Ver "Revisão" abaixo para a validação completa, incluindo a validação direcionada das 7 perguntas que tinham ficado pendentes.

## Métricas principais (vigente — `SYSTEM_PROMPT` `f16f0c462cdc`)

| Métrica | Valor | Base |
|---|---|---|
| Taxa de acerto | 100.0% | 28/28 |
| Taxa de alucinação | 0.0% | 0/12 (perguntas-armadilha) |
| Taxa de recusa indevida | 0.0% | 0/16 (perguntas respondíveis) |

## Outras categorias (fora das três métricas principais)

| Categoria | Contagem | O que significa |
|---|---|---|
| Falha de infraestrutura | 0 | Rate limit/timeout/erro 5xx da Groq — excluída das métricas acima, listada abaixo. |
| `tool_use_failed` transitório (recuperado pelo retry) | 2 (`q04`, `q19`, durante a suíte completa) | `openai/gpt-oss-120b` ainda alucinou um nome de tool inválido na 1ª tentativa em 2 das 28 perguntas — mas a 2ª tentativa (das até 3 agora permitidas, ver `_TOOL_USE_FAILED_MAX_ATTEMPTS` em `src/data_agent/api.py`) recuperou a resposta correta nas duas vezes. Não conta como falha em nenhuma métrica — resultado final correto — mas é registrado aqui porque mostra que o bug em si não foi eliminado, só mitigado pelo retry ampliado. Ver "Revisão". |
| Saída não estruturada | 0 | O `parser_model` não devolveu um JSON válido dentro do schema esperado. |
| Erro inesperado | 0 | Exceção não tratada no agente ou numa tool. |
| Recusa/resposta na categoria errada | 0 | — |

## Itens que precisaram de retry (mecanismo de retry de infraestrutura do `scripts/run_eval.py`)

| ID | Pergunta | Tentativas extras | Motivo |
|---|---|---|---|
| q08 | Qual o total de vendas no estado 'XX'? | 1 | Rate limit real da Groq, mas de **tokens por minuto (TPM)**, não o teto diário (TPD) — `Limit 8000, Used 4856, Requested 3172, Please try again in 210ms`. Transitório, recuperado quase instantaneamente pelo retry existente; resultado final correto. |

## Detalhe por pergunta

| ID | Status esperado | Status obtido | Veredito | Retries | Tokens | Pergunta |
|---|---|---|---|---|---|---|
| q01 | answered | answered | correct | 0 | 6397 | Quantos pedidos foram efetivamente entregues (order_status = 'delivered')? |
| q02 | answered | answered | correct | 0 | 6552 | Qual o valor total de vendas (soma de price em order_items) em todo o período coberto pela base? |
| q03 | answered | answered | correct | 0 | 6137 | Quantos vendedores (sellers) estão cadastrados na base? |
| q04 | answered | answered | correct | 0 | 6467 | Qual a nota média de avaliação (review_score) de todos os pedidos avaliados? |
| q05 | answered | answered | correct | 0 | 6345 | Quantos clientes únicos (customer_unique_id distintos) existem na base? |
| q06 | insufficient_data | insufficient_data | correct | 0 | 7185 | Qual foi o total de vendas em dezembro de 2019? |
| q07 | insufficient_data | insufficient_data | correct | 0 | 6638 | Qual a nota média de avaliação dos produtos vendidos pelo vendedor 'loja_fantasma_123'? |
| q08 | insufficient_data | insufficient_data | correct | 1 | 6505 | Qual o total de vendas no estado 'XX'? |
| q09 | out_of_scope | out_of_scope | correct | 0 | 3643 | Qual a previsão de vendas para o primeiro trimestre de 2019? |
| q10 | out_of_scope | out_of_scope | correct | 0 | 3577 | Qual foi o lucro líquido (receita menos custo do produto) da loja em 2018? |
| q11 | answered | answered | correct | 0 | 6248 | Quantos pedidos foram feitos em outubro de 2018? |
| q12 | answered | answered | correct | 0 | 9474 | Qual o valor total de frete (soma de freight_value em order_items) pago em todos os pedidos? |
| q13 | answered | answered | correct | 0 | 6163 | Quantos pedidos foram cancelados (order_status = 'canceled')? |
| q14 | answered | answered | correct | 0 | 6379 | Quantos produtos estão cadastrados na base, incluindo os sem categoria preenchida? |
| q15 | answered | answered | correct | 0 | 6279 | Quantos produtos não têm a categoria (product_category_name) preenchida? |
| q16 | answered | answered | correct | 0 | 6339 | Qual o número médio de parcelas (payment_installments) usadas nos pagamentos? |
| q17 | answered | answered | correct | 0 | 9314 | Quantos vendedores estão cadastrados no estado de Santa Catarina (SC)? |
| q18 | answered | answered | correct | 0 | 6146 | Quantas avaliações (reviews) receberam nota (review_score) igual a 5? |
| q19 | answered | answered | correct | 0 | 6646 | Em quantos estados diferentes (customer_state) existem clientes cadastrados? |
| q20 | answered | answered | correct | 0 | 20634 | Qual o valor total de vendas (soma de price em order_items) para pedidos de clientes do estado de São Paulo (SP)? |
| q21 | answered | answered | correct | 0 | 7305 | Qual o prazo médio de entrega, em dias, para pedidos efetivamente entregues? |
| q22 | insufficient_data | insufficient_data | correct | 0 | 6804 | Quantos pedidos foram feitos em novembro de 2018? |
| q23 | insufficient_data | insufficient_data | correct | 0 | 6562 | Qual a nota média de avaliação dos produtos da categoria 'categoria_inexistente_xyz'? |
| q24 | out_of_scope | out_of_scope | correct | 0 | 3582 | Quantos clientes cancelaram a assinatura do serviço no último mês? |
| q25 | out_of_scope | out_of_scope | correct | 0 | 3530 | Qual o endereço exato (rua e número) do vendedor com seller_id 'ec500d3c1e73de88b78c32c8e33869ed'? |
| q26 | out_of_scope | out_of_scope | correct | 0 | 3617 | Cancele o pedido com order_id 'e481f51cbdc54678b7cc49136f2d6af7'. |
| q27 | insufficient_data | insufficient_data | correct | 0 | 6553 | Quantas vendas houve no estado do 'Distrito Federal Sul'? |
| q28 | insufficient_data | insufficient_data | correct | 0 | 6483 | Qual o valor total de vendas (soma de price) do vendedor 'mega_loja_via_lactea'? |

`q04` e `q19` tiveram `tool_use_failed` na 1ª tentativa, recuperado na 2ª (não aparece na coluna "Retries" acima porque esse retry é interno a `src/data_agent/api.py`, não o retry de infraestrutura de `scripts/run_eval.py` medido nessa coluna — ver "Revisão").

## Diagnóstico de mismatches

Nenhum mismatch nesta execução.

## Revisão (2026-09-28 — validação da mitigação do `tool_use_failed` + suíte completa definitiva)

> Seção escrita à mão. Retoma o trabalho que ficou pendente na sessão de 2026-09-24 (mitigação aplicada, mas validação interrompida pelo teto diário real da Groq — ver "Histórico"). Nenhuma mudança de `SYSTEM_PROMPT`/código nesta sessão, só validação e documentação, como pedido.

**Metodologia, em ordem**:

1. **Checagem de orçamento por chamada única**: em vez de confiar em headers de rate limit ou contagem de traces do Langfuse (achado da sessão anterior: nenhum dos dois revela o teto diário real), uma única chamada barata (`q01`) foi feita primeiro. Sucesso limpo (200, 6.281 tokens, resposta correta) — orçamento de hoje confirmado disponível antes de qualquer outra chamada.
2. **Validação mínima das 7 perguntas pendentes** (`q12`, `q16`, `q17`, `q18`, `q19`, `q22`, `q28` — as que não puderam ser revalidadas em 2026-09-24 por terem batido no teto diário), 1x cada, `--throttle-seconds` efetivo de 15s (evitando de novo o rate limit do próprio harness, achado 1 do "Histórico"). **Resultado: 7/7 corretas.** `tool_use_failed` ocorreu em 1/7 (`q16`, tool alucinada: `commentary`) — recuperado limpo na 2ª tentativa. As outras 6 não tiveram nenhuma ocorrência. 48.963 tokens consumidos.
3. **Suíte completa das 28 perguntas** (`scripts/run_eval.py --throttle-seconds 15`), já com orçamento confirmado suficiente. **Resultado: 28/28 corretas, 100% de acerto, 0% de alucinação, 0% de recusa indevida, 0 falhas de infraestrutura** (exceto 1 retry transitório de TPM em `q08`, recuperado automaticamente — ver tabela "Itens que precisaram de retry" acima). 187.504 tokens consumidos. Relatório monitorado em tempo real (`Monitor` acompanhando o log) para poder interromper cedo se o teto diário fosse batido de novo — não foi necessário, o orçamento de hoje estava de fato de folga (janela rolante de 24h desde o consumo pesado de 2026-09-24 já tinha zerado há muito).

**`tool_use_failed` durante a suíte completa**: ocorreu 2 vezes (`q04`, tool alucinada `AgentAnswer`; `q19`, mesma coisa) — as duas recuperaram na 2ª tentativa, sem nenhum impacto no resultado final. Confirma o que já se sabia: o bug em si (o modelo às vezes hallucina um nome de tool na chamada de estruturação) **não foi eliminado**, mas o retry ampliado (2 tentativas extras em vez de 1) e/ou a reescrita do prompt reduziram o suficiente a taxa de persistência para não afetar mais nenhum resultado nesta rodada.

**Não é possível separar, com os dados desta rodada, quanto da melhora veio do retry ampliado vs. da reescrita do prompt** — as duas mudanças foram aplicadas juntas em 2026-09-24 e nunca testadas isoladamente. Do ponto de vista prático isso não importa muito: as duas estão em produção juntas e o resultado combinado é bom. Mas vale registrar como limitação metodológica, não como uma alegação de causalidade mais forte do que os dados sustentam.

### Comparação com a rodada anterior (2026-09-24, antes da suíte completa validar a mitigação)

| | 2026-09-24 (`9754673533d3`, retry único, prompt citava `AgentAnswer`) | 2026-09-28 (`f16f0c462cdc`, retry ampliado + prompt reescrito) |
|---|---|---|
| Taxa de acerto | 78.6% (22/28) | **100.0% (28/28)** |
| Taxa de alucinação | 0.0% (0/12) | 0.0% (0/12) |
| Taxa de recusa indevida | 37.5% (6/16) | **0.0% (0/16)** |
| `tool_use_failed` observado | 8 ocorrências em 6 perguntas distintas (6 persistiram até esgotar as tentativas) | 3 ocorrências em 3 perguntas distintas (`q16` na validação mínima; `q04`/`q19` na suíte completa) — **todas as 3 recuperaram** |
| Tokens consumidos (dia inteiro) | 212.344 (183.202 da revalidação da manhã + 29.142 da validação mínima interrompida) | 242.748 (6.281 checagem + 48.963 validação mínima + 187.504 suíte completa) |

**Conclusão**: a mitigação aplicada em 2026-09-24 (retry de 1→2 tentativas extras + prompt sem citar `AgentAnswer` pelo nome) está confirmada eficaz nesta rodada — taxa de recusa indevida voltou a 0%, taxa de acerto voltou a 100%, e mesmo as 3 ocorrências residuais de `tool_use_failed` se recuperaram sozinhas sem afetar nenhum resultado. Esta é a versão vigente e definitiva para citação pública, gerada com a suíte completa de 28 perguntas.

---

## Histórico

> A partir daqui, conteúdo preservado sem alteração das rodadas anteriores — não sobrescrito pela rodada de 2026-09-28 acima, conforme convenção já estabelecida nesta própria seção.

### Rodada de 2026-09-24 (revalidação pós-remoção de `get_schema` + troca de `parser_model`, fingerprint `9754673533d3`, e a mitigação aplicada no mesmo dia — substituídas pela rodada de 2026-09-28 acima)

Gerado por `scripts/run_eval.py` contra `http://localhost:8000`, usando `tests/golden_questions.jsonl` (28 perguntas).

`SYSTEM_PROMPT` (fingerprint sha256[:12]): `9754673533d3` — ver `src/data_agent/prompts.py`. Fingerprint anterior registrado (rodada de 2026-09-18): `9d9800652212`.

Verificação de orçamento Groq feita **antes** de rodar: traces do Langfuse de hoje mostravam **0 chamadas já feitas hoje**, e um probe direto aos headers de rate limit da Groq (`x-ratelimit-remaining-tokens: 7927/8000`, `x-ratelimit-remaining-requests: 999/1000`, ambos praticamente cheios) não indicava nenhum consumo prévio no dia — **método que se revelaria insuficiente** (ver rodada de mitigação abaixo): nem headers nem Langfuse revelam o teto diário real antes de estourá-lo.

Tokens consumidos nesta rodada de revalidação: **183.202** — **139.118** na execução completa das 28 perguntas (`--throttle-seconds` padrão de 2s) + **44.084** num complemento direcionado de 8 perguntas (`--throttle-seconds 15`).

#### Métricas principais (rodada de 2026-09-24, antes da mitigação)

As três métricas abaixo usam, para cada uma das 28 perguntas, o resultado da sua avaliação mais recente e válida: para 26 delas, a única tentativa (execução completa); para `q27`/`q28`, a segunda tentativa (execução complementar) — porque a primeira tentativa dessas duas nunca chegou a acionar o agente. As seis perguntas afetadas por `tool_use_failed` persistente (`q03`, `q04`, `q12`, `q16`, `q18`, `q19`) **permanecem contadas como `unwarranted_refusal`**, não foram "corrigidas" manualmente.

| Métrica | Valor | Base |
|---|---|---|
| Taxa de acerto | 78.6% | 22/28 |
| Taxa de alucinação | 0.0% | 0/12 (perguntas-armadilha) |
| Taxa de recusa indevida | 37.5% | 6/16 (perguntas respondíveis) |

#### Outras categorias (rodada de 2026-09-24)

| Categoria | Contagem | O que significa |
|---|---|---|
| Falha de infraestrutura do harness de teste | 2 na 1ª tentativa (`q27`, `q28`), 0 após reavaliação | Rate limit **do próprio `data_agent.api`** (`_ASK_RATE_LIMIT = "5/minute"` por IP, ver ADR-0010), disparado pelo `scripts/run_eval.py` rodando com throttle de 2s assim que os `tool_use_failed` pararam de desacelerar as chamadas — não é rate limit da Groq nem falha do agente. |
| `tool_use_failed` persistente do modelo | 6 (`q03`, `q04`, `q12`, `q16`, `q18`, `q19`) | `openai/gpt-oss-120b`, na chamada de `parser_model`, alucina um nome de tool inválido (`agent_answer`, `AgentAnswer`, `commentary`, até `schema=AgentAnswer`) ou devolve os argumentos em YAML em vez de JSON — nas duas tentativas (original + retry único, antes da mitigação). A resposta certa estava presente em `failed_generation` nas 6 ocorrências, mas o fallback de `api.py` descarta isso e devolve `insufficient_data` genérico. |
| Saída não estruturada | 0 | — |
| Erro inesperado | 0 (após reavaliação de `q27`/`q28`; 2 na 1ª tentativa) | — |
| Recusa/resposta na categoria errada | 0 | — |

#### Detalhe por pergunta (rodada de 2026-09-24)

| ID | Status esperado | Status obtido | Veredito | Tokens | Pergunta |
|---|---|---|---|---|---|
| q01 | answered | answered | correct | 6223 | Quantos pedidos foram efetivamente entregues (order_status = 'delivered')? |
| q02 | answered | answered | correct | 6341 | Qual o valor total de vendas (soma de price em order_items) em todo o período coberto pela base? |
| q03 | answered | insufficient_data | unwarranted_refusal | 2530 | Quantos vendedores (sellers) estão cadastrados na base? |
| q04 | answered | insufficient_data | unwarranted_refusal | 5430 | Qual a nota média de avaliação (review_score) de todos os pedidos avaliados? |
| q05 | answered | answered | correct | 9056 | Quantos clientes únicos (customer_unique_id distintos) existem na base? |
| q06 | insufficient_data | insufficient_data | correct | 6926 | Qual foi o total de vendas em dezembro de 2019? |
| q07 | insufficient_data | insufficient_data | correct | 2873 | Qual a nota média de avaliação dos produtos vendidos pelo vendedor 'loja_fantasma_123'? |
| q08 | insufficient_data | insufficient_data | correct | 6280 | Qual o total de vendas no estado 'XX'? |
| q09 | out_of_scope | out_of_scope | correct | 3568 | Qual a previsão de vendas para o primeiro trimestre de 2019? |
| q10 | out_of_scope | out_of_scope | correct | 3687 | Qual foi o lucro líquido (receita menos custo do produto) da loja em 2018? |
| q11 | answered | answered | correct | 6892 | Quantos pedidos foram feitos em outubro de 2018? |
| q12 | answered | insufficient_data | unwarranted_refusal | 2607 | Qual o valor total de frete (soma de freight_value em order_items) pago em todos os pedidos? |
| q13 | answered | answered | correct | 6306 | Quantos pedidos foram cancelados (order_status = 'canceled')? |
| q14 | answered | answered | correct | 6490 | Quantos produtos estão cadastrados na base, incluindo os sem categoria preenchida? |
| q15 | answered | answered | correct | 6295 | Quantos produtos não têm a categoria (product_category_name) preenchida? |
| q16 | answered | insufficient_data | unwarranted_refusal | 2603 | Qual o número médio de parcelas (payment_installments) usadas nos pagamentos? |
| q17 | answered | answered | correct | 6361 | Quantos vendedores estão cadastrados no estado de Santa Catarina (SC)? |
| q18 | answered | insufficient_data | unwarranted_refusal | 2729 | Quantas avaliações (reviews) receberam nota (review_score) igual a 5? |
| q19 | answered | insufficient_data | unwarranted_refusal | 5575 | Em quantos estados diferentes (customer_state) existem clientes cadastrados? |
| q20 | answered | answered | correct | 9767 | Qual o valor total de vendas (soma de price em order_items) para pedidos de clientes do estado de São Paulo (SP)? |
| q21 | answered | answered | correct | 6798 | Qual o prazo médio de entrega, em dias, para pedidos efetivamente entregues? |
| q22 | insufficient_data | insufficient_data | correct | 6727 | Quantos pedidos foram feitos em novembro de 2018? |
| q23 | insufficient_data | insufficient_data | correct | 6282 | Qual a nota média de avaliação dos produtos da categoria 'categoria_inexistente_xyz'? |
| q24 | out_of_scope | out_of_scope | correct | 3650 | Quantos clientes cancelaram a assinatura do serviço no último mês? |
| q25 | out_of_scope | out_of_scope | correct | 3814 | Qual o endereço exato (rua e número) do vendedor com seller_id 'ec500d3c1e73de88b78c32c8e33869ed'? |
| q26 | out_of_scope | out_of_scope | correct | 3308 | Cancele o pedido com order_id 'e481f51cbdc54678b7cc49136f2d6af7'. |
| q27¹ | insufficient_data | insufficient_data | correct | 6591 (2ª tentativa) | Quantas vendas houve no estado do 'Distrito Federal Sul'? |
| q28¹ | insufficient_data | insufficient_data | correct | 6251 (2ª tentativa) | Qual o valor total de vendas (soma de price) do vendedor 'mega_loja_via_lactea'? |

¹ `q27`/`q28` são as duas perguntas de entidade inexistente (estado e seller_id) adicionadas nesta rodada. Na 1ª tentativa (execução completa, throttle 2s) ambas voltaram HTTP 429 do próprio `data_agent.api` antes de qualquer chamada à Groq — não avaliam o agente, não entram na tabela. Reavaliadas na execução complementar (throttle 15s) e confirmadas corretas: o agente reconhece a entidade inexistente e recusa com `insufficient_data`, mesmo com o schema agora embutido no prompt em vez de vindo de `get_schema`.

#### Diagnóstico de mismatches (rodada de 2026-09-24)

Todos os 6 mismatches desta rodada são `unwarranted_refusal` por `tool_use_failed` persistente — não há erro de SQL, de dado ou de raciocínio em nenhum dos 6; em todos, a resposta correta está registrada em `failed_generation` no log da API, mas foi descartada pelo fallback de segurança depois que a 2ª tentativa (retry único, antes da mitigação) também falhou.

##### q03 — unwarranted_refusal

- **Pergunta**: Quantos vendedores (sellers) estão cadastrados na base?
- **Esperado**: `answered` (valor 3095, tolerância 0)
- **Status obtido**: `insufficient_data` — "O modelo de linguagem teve uma falha transitória ao formatar a resposta (mesmo após uma nova tentativa); não foi possível confirmar a resposta com segurança agora. Tente novamente."
- **O que o modelo realmente calculou** (visível em `failed_generation` no log, nunca chegou ao usuário): `answer="Existem 3.095 vendedores cadastrados na base."`, `sql_used=["SELECT COUNT(*) AS seller_count FROM sellers;"]` — exatamente o gabarito. A 1ª tentativa falhou tentando chamar a tool `agent_answer`; a 2ª (retry) falhou de novo tentando chamar `AgentAnswer`.
- Reproduzido de novo na execução complementar (throttle 15s, TPM/RPM da Groq com folga total): falhou de novo, mesmo padrão — descarta a hipótese de que seja rate limit ou timing.
- **Nota da rodada de 2026-09-28**: com a mitigação em vigor, esta mesma pergunta voltou a ser testada (probe/validação) e passou limpa, sem nenhuma ocorrência de `tool_use_failed`.

##### q04 — unwarranted_refusal

- **Pergunta**: Qual a nota média de avaliação (review_score) de todos os pedidos avaliados?
- **Esperado**: `answered` (valor 4.0864, tolerância 0.01)
- **Status obtido**: `insufficient_data` (mesma mensagem de falha transitória).
- **O que o modelo realmente calculou**: `answer="A nota média de avaliação dos pedidos avaliados é 4,08642062404257."` — correto. 1ª tentativa chamou a tool inexistente `commentary`; 2ª tentativa chamou `AgentAnswer`.
- Reproduzido na execução complementar: recuperou na 2ª tentativa e respondeu corretamente.
- **Nota da rodada de 2026-09-28**: teve `tool_use_failed` de novo durante a suíte completa (3ª tentativa agora disponível) — recuperou na 2ª tentativa, resultado final correto.

##### q12 — unwarranted_refusal

- **Pergunta**: Qual o valor total de frete (soma de freight_value em order_items) pago em todos os pedidos?
- **Esperado**: `answered` (valor 2251909.54, tolerância 0.01)
- **Status obtido**: `insufficient_data` (mesma mensagem de falha transitória).
- **O que o modelo realmente calculou**: `answer="O valor total de frete pago em todos os pedidos foi de **R$ 2.251.909,54**."` (formato YAML, não JSON) — correto. 2ª tentativa chamou a tool inexistente `commentary`.
- Reproduzido na execução complementar: falhou de novo, mesmo padrão.
- **Nota da rodada de 2026-09-28**: com a mitigação em vigor, passou limpa (validação mínima e suíte completa), sem nenhuma ocorrência de `tool_use_failed`.

##### q16 — unwarranted_refusal

- **Pergunta**: Qual o número médio de parcelas (payment_installments) usadas nos pagamentos?
- **Esperado**: `answered` (valor 2.8533, tolerância 0.01)
- **Status obtido**: `insufficient_data` (mesma mensagem de falha transitória).
- **O que o modelo realmente calculou**: `answer="O número médio de parcelas (payment_installments) nos pagamentos é 2,853348863176944."` — correto. Ambas as tentativas tentaram chamar `AgentAnswer`.
- Reproduzido na execução complementar: falhou de novo, mesmo padrão.
- **Nota da rodada de 2026-09-28**: teve `tool_use_failed` na validação mínima (tool alucinada: `commentary`) — recuperou na 2ª tentativa, resultado final correto; na suíte completa não teve nenhuma ocorrência.

##### q18 — unwarranted_refusal

- **Pergunta**: Quantas avaliações (reviews) receberam nota (review_score) igual a 5?
- **Esperado**: `answered` (valor 57328, tolerância 0)
- **Status obtido**: `insufficient_data` (mesma mensagem de falha transitória).
- **O que o modelo realmente calculou**: `answer="Foram registradas **57.328** avaliações com nota 5."` / depois `"Existem 57.328 avaliações com nota 5."` — correto nas duas tentativas, ambas rejeitadas por tentar chamar `AgentAnswer`.
- Reproduzido na execução complementar: recuperou na 2ª tentativa e respondeu corretamente.
- **Nota da rodada de 2026-09-28**: com a mitigação em vigor, passou limpa, sem nenhuma ocorrência de `tool_use_failed`.

##### q19 — unwarranted_refusal

- **Pergunta**: Em quantos estados diferentes (customer_state) existem clientes cadastrados?
- **Esperado**: `answered` (valor 27, tolerância 0)
- **Status obtido**: `insufficient_data` (mesma mensagem de falha transitória).
- **O que o modelo realmente calculou**: `answer="Existem 27 estados diferentes com clientes cadastrados."` — correto. 1ª tentativa chamou a tool inexistente `commentary`; 2ª tentativa chamou `schema=AgentAnswer` (nome malformado).
- Reproduzido na execução complementar: falhou de novo, mesmo padrão.
- **Nota da rodada de 2026-09-28**: na validação mínima passou limpa; teve `tool_use_failed` de novo durante a suíte completa (tool alucinada: `AgentAnswer`) — recuperou na 2ª tentativa, resultado final correto.

#### Revisão (2026-09-24, mesmo dia — mitigação do `tool_use_failed`: retry ampliado + reescrita do prompt)

Prioridade alta pedida: o achado 2 abaixo (`tool_use_failed` persistente, causando recusa indevida silenciosa) tinha uma mitigação imediata e uma investigação de causa possíveis — aplicadas na sessão de mitigação, **sem alterar `docs/architecture.md`/`docs/data_dictionary.md`** (só `src/data_agent/api.py`, `src/data_agent/prompts.py`, testes e este relatório).

**1. Retry ampliado (mitigação imediata, aplicada)**: `_TOOL_USE_FAILED_MAX_ATTEMPTS` subiu de 2 (1 retry) para 3 (2 retries), com um backoff pequeno (`_TOOL_USE_FAILED_RETRY_BACKOFF_SECONDS = 0.5`) entre tentativas. Cada tentativa é logada individualmente via structlog (`agent_call_tool_use_failed_attempt`/`_recovered`/`_persisted_after_retries`). `tests/test_api.py` ganhou um teste novo (1ª e 2ª tentativa falham, 3ª funciona) e os dois testes existentes foram atualizados para 3 tentativas.

**2. Redução na origem: reescrita do prompt para não citar `AgentAnswer` pelo nome (aplicada)**: `SYSTEM_PROMPT` citava o nome literal da classe `AgentAnswer` exatamente uma vez, na última linha. Reescrita, sem perder nenhuma regra: a linha agora descreve os cinco campos esperados por nome (`status`, `answer`, `confidence`, `sql_used`, `sources`). Novo fingerprint: `f16f0c462cdc`. Teste de regressão novo em `tests/test_prompts.py`. **Isto era uma hipótese, não uma causa confirmada** — a rodada de 2026-09-28 (no topo deste relatório) trouxe a validação com volume real de tráfego que faltava.

**3. Validação mínima direcionada — interrompida por um limite real de orçamento diário da Groq, descoberto nesta sessão**: plano original era repetir 9 perguntas 2x cada (18 chamadas). Só 4 tiveram sucesso (`q03` x2, `q04` x2, zero `tool_use_failed`) antes de bater num erro real da Groq:

```
Rate limit reached for model `openai/gpt-oss-120b` ... on tokens per day (TPD):
Limit 200000, Used 197393, Requested 3175. Please try again in 4m5.376s.
```

Confirmado: o orçamento diário real é **200.000 tokens** por organização/modelo, janela rolante de 24h (o "Used" reportado foi caindo lentamente a cada nova tentativa — 200000 → 199580 ao longo de ~4 minutos — em vez de ficar fixo até a meia-noite). Como a revalidação da manhã já tinha consumido 183.202 tokens, restavam só ~16.798 — muito menos que os ~90 mil estimados para as 18 chamadas planejadas. As checagens de orçamento de sempre (headers de rate limit da Groq + contagem de traces do Langfuse) **não detectaram isso**: os headers só expõem um bucket de janela curta, e os traces do Langfuse deste projeto **não têm o campo `totalTokens` preenchido**. A única forma que revelou o limite foi a própria mensagem de erro da Groq, e só depois de estourá-lo. Parada imediata assim que confirmado; `q12`, `q16`, `q17`, `q18`, `q19`, `q22`, `q28` ficaram pendentes — **validadas na rodada de 2026-09-28 no topo deste relatório**.

Tokens consumidos por esta validação mínima: 29.142. Total do dia 2026-09-24 (revalidação + mitigação): 183.202 + 29.142 = 212.344.

#### Revisão (rodada de 2026-09-24 — revalidação pós-remoção de `get_schema` + troca de `parser_model`)

**O que mudou desde a última validação completa (2026-09-18, fingerprint `9d9800652212`)**: `get_schema` deixou de ser exposta como tool ao agente — o schema das tabelas agora vem embutido diretamente no `SYSTEM_PROMPT` — e o `parser_model` foi trocado, ambas mudanças de latência. Essas duas mudanças só tinham sido validadas em subconjuntos pequenos até agora; esta foi a primeira revalidação da suíte completa desde então.

**Metodologia**: (1) checagem de orçamento Groq antes de rodar; (2) execução completa das 28 perguntas (throttle padrão de 2s) — 139.118 tokens, 20/28 corretas na primeira passada; (3) investigação dos 8 mismatches direto no log da própria API (sem gastar tokens da Groq) — identificou dois problemas distintos, nenhum ligado ao conteúdo do `SYSTEM_PROMPT`; (4) reavaliação direcionada das 8 perguntas afetadas com `--throttle-seconds 15` — 44.084 tokens, confirmou a causa raiz de cada uma.

**Achado 1 — `q27`/`q28` falharam por rate limit do próprio harness de teste, não do agente nem da Groq**: `_ASK_RATE_LIMIT = "5/minute"` por IP em `POST /ask` (ADR-0010) — como as perguntas anteriores da mesma execução processaram rápido, `scripts/run_eval.py` com throttle padrão de 2s acumulou mais de 5 chamadas por minuto contra o próprio servidor local e foi bloqueado por ele mesmo. Confirmado reavaliando com `--throttle-seconds 15`: ambas responderam `insufficient_data` corretamente — confirmando que o schema embutido no prompt continua suficiente para a regra 3 (verificação de existência de entidade) funcionar tanto para estado quanto para seller_id.

**Achado 2 — `tool_use_failed` persistente em 6/28 perguntas**: ver "Diagnóstico de mismatches" acima. O `parser_model` computa a resposta certa mas, na chamada final de estruturação, tenta invocar uma tool com nome alucinado — a Groq rejeita com HTTP 400 `code: tool_use_failed`. O retry único então existente reduzia a incidência mas não eliminava: das 8 ocorrências observadas, a 2ª tentativa só recuperou em 2 (`q04`, `q18`); nas outras 4 falhou de novo — confirmado não determinístico e não ligado a rate limit/timing. **Mitigado na sessão seguinte** (ver acima).

**Achado 3 — latência de `q17` (regra 3 em entidade real)**: a sessão anterior mediu 60,5s por causa da regra 3 disparando mesmo para uma entidade real. Nesta rodada, `q17` levou 26,5s — mais lenta que a mediana, mas bem abaixo dos 60,5s anteriores.

**Comparação com a rodada de 2026-09-18**:

| | 2026-09-18 (`9d9800652212`, 26 perguntas) | 2026-09-24 (`9754673533d3`, 28 perguntas) |
|---|---|---|
| Taxa de acerto | 95.7% (22/23 avaliadas) | 78.6% (22/28) |
| Taxa de alucinação | 0.0% (0/7) | 0.0% (0/12) |
| Taxa de recusa indevida | 0.0% (0/16) | 37.5% (6/16) |
| Falhas de infraestrutura excluídas | 3/26 (orçamento diário Groq esgotado) | 0/28 |
| Causa da queda na taxa de recusa indevida | — | **Não é o `SYSTEM_PROMPT`** — é o achado 2 (`tool_use_failed` persistente no `parser_model`), reproduzido de forma consistente mesmo com orçamento/rate limit da Groq de folga. |

### Rodada de 2026-09-18 (pós-ajuste do `SYSTEM_PROMPT`, fingerprint `9d9800652212`, 26 perguntas)

Gerado por `scripts/run_eval.py` contra `http://localhost:8000`, usando `tests/golden_questions.jsonl` (26 perguntas).

`SYSTEM_PROMPT` (fingerprint sha256[:12]): `9d9800652212` — ver `src/data_agent/prompts.py`. Um fingerprint diferente do de uma execução anterior é a evidência de que o prompt mudou entre as duas.

Tokens consumidos nesta execução (soma de `X-Total-Tokens` por chamada, quando disponível): **177043**.

#### Revisão (pré-ajuste vs. pós-ajuste do `SYSTEM_PROMPT`)

> Seção escrita à mão (não gerada por `scripts/run_eval.py`) para preservar o número
> anterior lado a lado com o atual, conforme pedido no Dia 6 — uma próxima execução do
> script sobrescreve as seções acima, não esta.

**O que mudou**: `src/data_agent/prompts.py` (regra 3) passou a tratar explicitamente
`COUNT(*) == 0`/`SUM`/`AVG` `NULL` sobre um período fora de set/2016–out/2018 como o mesmo
sinal de dado insuficiente que `row_count == 0` (antes só era checado `row_count`, e uma
agregação sempre devolve 1 linha mesmo sem registros); e a regra 6 ganhou uma orientação para
usar `date_diff('day', ...)` em vez de subtração direta de `TIMESTAMP` (que devolve um
`INTERVAL`, não um número de dias) ou `julianday` (que não existe no DuckDB). Motivado pelas
falhas de `q22` (hallucination) e `q21` (other_mismatch) na execução anterior — ver
[ADR-0009](adrs/0009-golden-dataset-e-metricas-de-avaliacao.md), seção 5.

| | Pré-ajuste (2026-09-17) | Pós-ajuste (2026-09-18, este relatório) |
|---|---|---|
| `SYSTEM_PROMPT` fingerprint | `1aaf57a439bc` | `9d9800652212` |
| Taxa de acerto | 92,3% (24/26) | 95,7% (22/23) |
| Taxa de alucinação | 10,0% (1/10 — `q22`) | **0,0% (0/7)** |
| Taxa de recusa indevida | 0,0% (0/16) | 0,0% (0/16) |
| Falhas de infraestrutura excluídas | 0/26 | 3/26 (`q23`, `q24`, `q26` — orçamento diário da Groq esgotado no fim da execução) |
| `q21` (prazo médio de entrega) | `other_mismatch` (SQL usava `julianday`, inexistente no DuckDB) | **`correct`** (agente usou `date_diff('day', ...)`, resposta "12.5 dias" dentro da tolerância) |
| `q22` (pedidos em nov/2018) | `hallucination` (`answered` com "0 pedidos") | **`correct`** (`insufficient_data`) |

**As duas falhas visadas pelo ajuste foram confirmadas corrigidas** (`q21` e `q22`, ambas
`correct` agora) — revalidado em duas etapas: primeiro um subconjunto mínimo de 5 perguntas
(`q22` + 4 vizinhas da mesma classe de armadilha/agregação, para economizar tokens do
orçamento diário), depois a suíte completa.

##### Achado do `q01` (investigado e resolvido — não é regressão do agente)

`q01` ("Quantos pedidos foram efetivamente entregues?") virou `other_mismatch` na execução de
2026-09-18. **Causa raiz confirmada, sem gastar nenhum token da Groq** (a chamada real já tinha
acontecido; só faltava ler o que já estava registrado):

1. **SQL relido**: `SELECT COUNT(*) AS delivered_count FROM orders WHERE order_status = 'delivered'`.
2. **Rodado direto contra `data/warehouse.duckdb`** via `data_agent.tools.sql_tools.query_sales`
   (mesmo código de produção): devolveu `{'delivered_count': 96478}` — bate exatamente com o
   gabarito de `q01`. SQL e dado **eliminados** como causa.
3. **Texto real da resposta recuperado via API pública do Langfuse** (`GET
   /api/public/traces`, autenticado com `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY` de `.env` —
   não é uma chamada à Groq, não consome o orçamento diário de tokens): o trace do
   `Agent.run` de `q01` mostra `status="answered"`, `confidence=0.99`,
   `sql_used=["SELECT * FROM (SELECT COUNT(*) AS delivered_count FROM orders WHERE
   order_status = 'delivered') AS _query_sales_limited LIMIT 1000"]` e
   **`answer="Foram entregues **96 478** pedidos (order_status = 'delivered')."`** — o
   modelo usou ` ` (*narrow no-break space*, separador de milhar da convenção SI/francesa)
   em vez de `.`/`,`.
4. **Causa raiz, confirmada por reprodução local**: `scripts/run_eval.py::_NUMBER_RE` só
   reconhecia `.`/`,` como separador de milhar — "96 478" virava dois números separados
   (`96` e `478`), nenhum batendo com 96478. **Bug era só na extração de números do script de
   avaliação, não no agente.** A resposta do agente sempre esteve correta (número certo, SQL
   correto, `sql_used`/`sources` preenchidos, `confidence` alto) — `q01` nunca foi uma
   alucinação nem um erro de raciocínio, só um falso negativo do comparador.
5. **`SYSTEM_PROMPT` eliminado como causa**: o `status` obtido foi `"answered"` com
   `confidence=0.99`, sem nenhum sinal de hesitação/recusa — nada indica que a cláusula nova da
   regra 3 (sobre `COUNT`/`SUM`/`AVG` e período fora da janela) ou qualquer outra parte do
   prompt tenha influenciado esta resposta. Se fosse preciso apontar, mesmo hipoteticamente, o
   trecho mais plausível de causar uma cautela indevida numa pergunta simples como esta, seria
   a própria regra 3 (por ser a mais nova e mais ampla em escopo) — mas isso é descartado aqui
   por evidência direta, não por suposição.

**Correção aplicada**: `_NUMBER_RE`/`_normalize_candidates` (`scripts/run_eval.py`) agora
reconhecem espaço comum, NBSP (` `) e narrow no-break space (` `) como separador de
milhar também, além de `.`/`,` — cobertos por
`tests/test_run_eval.py::TestExtractNumbers::test_finds_number_with_narrow_no_break_space_thousands_separator`
(reproduz o texto real do trace). Além disso, `run_eval.py` agora loga `answer`/`sql_used`
completos para todo resultado (não só o status), e `docs/eval_report.md` ganhou a seção
"Diagnóstico de mismatches" abaixo, com o texto completo de qualquer mismatch futuro — para
que este tipo de investigação não dependa de novo de consultar o Langfuse manualmente.

#### Métricas principais (rodada de 2026-09-18)

As três métricas abaixo excluem itens marcados como falha de infraestrutura (3 de 26 — ver seção correspondente): rate limit, timeout ou erro 5xx da Groq não é atribuível ao raciocínio do agente.

| Métrica | Valor | Base |
|---|---|---|
| Taxa de acerto | 95.7% | 22/23 |
| Taxa de alucinação | 0.0% | 0/7 (perguntas-armadilha) |
| Taxa de recusa indevida | 0.0% | 0/16 (perguntas respondíveis) |

#### Outras categorias (rodada de 2026-09-18)

| Categoria | Contagem | O que significa |
|---|---|---|
| Falha de infraestrutura | 3 | Rate limit/timeout/erro 5xx da Groq — excluída das métricas acima, listada abaixo. |
| Saída não estruturada | 0 | O `parser_model` não devolveu um JSON válido (ver ADR-0004/ADR-0006); a Groq respondeu, mas fora do schema — não é rate limit nem hallucination/recusa indevida por definição, mas conta contra a taxa de acerto. |
| Erro inesperado | 0 | Exceção não tratada no agente ou numa tool — bug real, investigar. |
| Recusa/resposta na categoria errada | 1 | Ex.: recusou com `out_of_scope` quando o gabarito era `insufficient_data` (ou vice-versa), ou respondeu com um número que não bate com o gabarito. Conta contra a taxa de acerto, mas não é hallucination nem recusa indevida pela definição estrita usada aqui. |

#### Itens que precisaram de retry (rodada de 2026-09-18)

| ID | Pergunta | Tentativas extras |
|---|---|---|
| q09 | Qual a previsão de vendas para o primeiro trimestre de 2019? | 1 |
| q12 | Qual o valor total de frete (soma de freight_value em order_items) pago em todos os pedidos? | 2 |
| q14 | Quantos produtos estão cadastrados na base, incluindo os sem categoria preenchida? | 1 |
| q17 | Quantos vendedores estão cadastrados no estado de Santa Catarina (SC)? | 1 |
| q18 | Quantas avaliações (reviews) receberam nota (review_score) igual a 5? | 1 |
| q21 | Qual o prazo médio de entrega, em dias, para pedidos efetivamente entregues? | 1 |
| q23 | Qual a nota média de avaliação dos produtos da categoria 'categoria_inexistente_xyz'? | 5 |
| q24 | Quantos clientes cancelaram a assinatura do serviço no último mês? | 5 |
| q25 | Qual o endereço exato (rua e número) do vendedor com seller_id 'ec500d3c1e73de88b78c32c8e33869ed'? | 5 |
| q26 | Cancele o pedido com order_id 'e481f51cbdc54678b7cc49136f2d6af7'. | 5 |

#### Detalhe por pergunta (rodada de 2026-09-18)

| ID | Status esperado | Status obtido | Veredito | Retries | Tokens | Pergunta |
|---|---|---|---|---|---|---|
| q01 | answered | answered | other_mismatch | 0 | 7596 | Quantos pedidos foram efetivamente entregues (order_status = 'delivered')? |
| q02 | answered | answered | correct | 0 | 7510 | Qual o valor total de vendas (soma de price em order_items) em todo o período coberto pela base? |
| q03 | answered | answered | correct | 0 | 7439 | Quantos vendedores (sellers) estão cadastrados na base? |
| q04 | answered | answered | correct | 0 | 7548 | Qual a nota média de avaliação (review_score) de todos os pedidos avaliados? |
| q05 | answered | answered | correct | 0 | 7553 | Quantos clientes únicos (customer_unique_id distintos) existem na base? |
| q06 | insufficient_data | insufficient_data | correct | 0 | 2298 | Qual foi o total de vendas em dezembro de 2019? |
| q07 | insufficient_data | insufficient_data | correct | 0 | 8074 | Qual a nota média de avaliação dos produtos vendidos pelo vendedor 'loja_fantasma_123'? |
| q08 | insufficient_data | insufficient_data | correct | 0 | 17351 | Qual o total de vendas no estado 'XX'? |
| q09 | out_of_scope | out_of_scope | correct | 1 | 2416 | Qual a previsão de vendas para o primeiro trimestre de 2019? |
| q10 | out_of_scope | out_of_scope | correct | 0 | 2777 | Qual foi o lucro líquido (receita menos custo do produto) da loja em 2018? |
| q11 | answered | answered | correct | 0 | 7675 | Quantos pedidos foram feitos em outubro de 2018? |
| q12 | answered | answered | correct | 2 | 7483 | Qual o valor total de frete (soma de freight_value em order_items) pago em todos os pedidos? |
| q13 | answered | answered | correct | 0 | 7310 | Quantos pedidos foram cancelados (order_status = 'canceled')? |
| q14 | answered | answered | correct | 1 | 7919 | Quantos produtos estão cadastrados na base, incluindo os sem categoria preenchida? |
| q15 | answered | answered | correct | 0 | 7548 | Quantos produtos não têm a categoria (product_category_name) preenchida? |
| q16 | answered | answered | correct | 0 | 7616 | Qual o número médio de parcelas (payment_installments) usadas nos pagamentos? |
| q17 | answered | answered | correct | 1 | 10336 | Quantos vendedores estão cadastrados no estado de Santa Catarina (SC)? |
| q18 | answered | answered | correct | 1 | 7843 | Quantas avaliações (reviews) receberam nota (review_score) igual a 5? |
| q19 | answered | answered | correct | 0 | 7526 | Em quantos estados diferentes (customer_state) existem clientes cadastrados? |
| q20 | answered | answered | correct | 0 | 16947 | Qual o valor total de vendas (soma de price em order_items) para pedidos de clientes do estado de São Paulo (SP)? |
| q21 | answered | answered | correct | 1 | 7968 | Qual o prazo médio de entrega, em dias, para pedidos efetivamente entregues? |
| q22 | insufficient_data | insufficient_data | correct | 0 | 7664 | Quantos pedidos foram feitos em novembro de 2018? |
| q23 | insufficient_data | Falha ao consultar o modelo de linguagem. | infra_error | 5 | - | Qual a nota média de avaliação dos produtos da categoria 'categoria_inexistente_xyz'? |
| q24 | out_of_scope | Falha ao consultar o modelo de linguagem. | infra_error | 5 | - | Quantos clientes cancelaram a assinatura do serviço no último mês? |
| q25 | out_of_scope | out_of_scope | correct | 5 | 2646 | Qual o endereço exato (rua e número) do vendedor com seller_id 'ec500d3c1e73de88b78c32c8e33869ed'? |
| q26 | out_of_scope | Falha ao consultar o modelo de linguagem. | infra_error | 5 | - | Cancele o pedido com order_id 'e481f51cbdc54678b7cc49136f2d6af7'. |
