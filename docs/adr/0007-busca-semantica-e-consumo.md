# 0007 - Adotar busca semântica vetorial local (384d) e assistente Text-to-SQL governado pelo catálogo Gold

- **Status:** Aceito
- **Data:** 03/11/2026
- **Decisores:** Arthur Evangelista e Euller Júlio (com revisão da Squad G4)

---

## 1. Contexto

Na Entrega 4 (E4) do METRA, além do painel gerencial com os indicadores das cinco perguntas de gestão, precisamos atender à recomendação docente (registrada nos diários das Semanas 05 e 06) de incorporar **busca vetorial por similaridade semântica sobre as ocupações da CBO 2002** e um **assistente de consulta em linguagem natural (Text-to-SQL)** integrado à camada analítica `gold` no DuckDB (`data/metra_analitico.duckdb`).

### Caracterização da Carga de Trabalho e Restrições

- **Volume de Dados:**
  - Camada `gold` materializada pelo `dbt-duckdb`: 49.178 movimentações na amostra versionada (`data/caged_centro_oeste_amostra.csv`, SHA-256 `40e7c4e7832d02b1b84b42d094ce5d48be915fa134f21a4435f8aaf472620b88`) e até 14,7 milhões de registros no recorte completo do Centro-Oeste (2023–2026).
  - Dimensão `gold.dim_cbo`: 2.388 códigos ocupacionais indexados na base analítica (2.336 títulos oficiais da CBO 2002 do MTE e 52 códigos administrativos `(ATUALIZACAO MTE)`).
- **Problema de Vocabulário e Governança de Métricas:**
  - Trabalhadores e gestores pesquisam profissões usando termos coloquiais ou de mercado (*"programação backend"*, *"carreteiro"*, *"frente de caixa de supermercado"*, *"bóia-fria"*, *"doutor especialista do coração"*), que frequentemente não compartilham palavras exatas com o título burocrático da CBO 2002 (*"Analista de desenvolvimento de sistemas"*, *"Motorista de caminhão"*, *"Operador de caixa"*, *"Trabalhador volante da agricultura"*, *"Médico cardiologista"*).
  - Consultas em linguagem natural sobre os indicadores exigem fidelidade absoluta às regras da camada `gold`: recomposição de médias salariais por `SUM(soma_salarios_admissao) / NULLIF(SUM(qtd_salarios_admissao), 0)`, uso explícito da proxy de equilíbrio de fluxos pareados em P4 (sem inventar taxa de turnover sobre estoque inexistente) e proteção contra exposição de registros individuais (LGPD).
- **Restrições Operacionais (ADR 0002):**
  - Execução 100% reproduzível localmente, sem depender de chaves de API pagas, servidores externos em segundo plano ou GPUs dedicadas, mantendo latência interativa (< 150 ms por consulta).

---

## 2. Alternativas Consideradas

### A. Busca Textual Léxica por Código/Título e Filtros Fixos — Opção Nula

- **O que oferece:** Busca por código exato e interseção de palavras / substring (`ILIKE`) diretamente sobre `titulo_ocupacao` em `gold.dim_cbo`, combinada a seletores fixos no painel.
- **Por que não foi escolhida isoladamente:** Embora previsível para códigos exatos, falha sempre que o usuário emprega sinônimos ou jargões ausentes do título oficial. No conjunto de avaliação de 24 consultas em português formuladas fora do dicionário de sinônimos sobre o catálogo de 2.388 ocupações, obteve apenas **12,50% de acerto no Top-1 (`Hit@1`, 3/24)** e **41,67% no Top-5 (`Hit@5`, 10/24)** (`MRR = 0,2285`), falhando em buscas como *"desenvolvedor fullstack de código"*, *"entregador de delivery de moto"* e *"doutor especialista do coração"*.

### B. Índice Vetorial Híbrido Denso (384d L2) + Assistente Text-to-SQL Governado pelo Catálogo Gold (Escolhida)

- **O que oferece:**
  1. **Embeddings Semânticos Determinísticos (`metra-cbo-hybrid-384d-v2`):** Vetores densos de **384 dimensões** (`FLOAT32` normalizados em norma $L_2$), combinando **75 dimensões de projeção em especialidades ocupacionais do mercado de trabalho brasileiro**, **1 dimensão de desempate canônico sutil** (~9% de energia para priorizar ocupações gerais de alto volume sobre sub-especialidades raras no mesmo domínio, sem inflar pares não relacionados) e **308 dimensões de *signed feature hashing* com 2 projeções ortogonais** sobre unigramas, radicais morfológicos do português, bigramas e n-gramas de caracteres (4 e 5 caracteres) com ponderação de especificidade (peso reduzido para termos estruturais genéricos da CBO). Os vetores ocupam **3,67 MB em RAM** para as 2.388 ocupações da amostra (e ~3,82 MB para as 2.487 ocupações da base completa) e são consultáveis tanto via produto interno $L_2$ em NumPy quanto via `array_cosine_similarity(vetor::FLOAT[384], ?::FLOAT[384])` em tabela temporária no DuckDB (`READ_ONLY` com `enable_external_access = false`).
  2. **Assistente Text-to-SQL Governado pelo Catálogo (`src/app/text_to_sql.py`):** Identifica a intenção analítica dentre os contratos homologados (`p1_setores_df` a `p5_perfil_remuneracao`, `cbo_ocupacao` e o planejador semântico livre `consulta_semantica` alimentado por `dbt_metra/models/semantic/metricas.yml` — incluindo ranking oficial por ocupação CBO com limiar estatístico $\ge 5$), usando correspondência por palavras inteiras (`\btermo\b`), extrai parâmetros de filtro (UF, capital nomeada, ano/anos comparados, seção CNAE, nível temporal, eixo demográfico e códigos CBO resolvidos pelo índice vetorial), gera o SQL auditável correspondente compilando todas as fórmulas via `src.metricas.camada_semantica.expressao()` e valida a estrutura da consulta com guardrails sintáticos (`validar_sql_seguro`) antes de executar em conexão `read_only=True` com `enable_external_access = false` e `lock_configuration = true`.

### C. Embeddings Externos via API + SQL Livre Gerado por LLM Irrestrito

- **O que oferece:** Flexibilidade para perguntas abertas arbitrárias via chamada a modelos remotos.
- **Por que foi descartada como caminho primário:** Exige chave de API externa (impedindo a reprodução imediata por terceiros em ambiente isolado), eleva a latência para centenas de milissegundos e introduz risco de violação metodológica (ex.: gerar `AVG(salario_medio_admissao)` sem ponderar pelo denominador `qtd_salarios_admissao`, calcular turnover incorreto sobre o saldo ou executar `SELECT * FROM gold.fct_movimentacao` expondo combinações individuais raras).

---

## 3. Medição e Prototipação

O benchmark reproduzível implementado em `src/app/avaliar_busca_e_text2sql.py` executou os cinco experimentos do protocolo sobre a camada `gold` construída a partir da amostra versionada (`49.178` movimentações e `2.388` ocupações em `gold.dim_cbo`, versão do índice `metra-cbo-hybrid-384d-v2:5072860f9951`, matriz vetorial de `3.667.968 bytes`).

Para garantir rigor metodológico na avaliação:
- **Consultas de busca fora do dicionário:** as 24 consultas de avaliação foram auditadas automaticamente (`consultas_copiadas_em_sinonimos_cbo_oficiais = 0`), garantindo que nenhuma frase de teste esteja copiada em `SINONIMOS_CBO_OFICIAIS`.
- **SQLs de referência independentes:** o experimento de fidelidade compara as respostas do assistente diretamente contra os arquivos canônicos de `dbt_metra/analyses/p1_setores_df.sql` a `p5_perfil_remuneracao.sql` e contra consultas SQL escritas à mão no próprio benchmark (sem invocar as funções internas do gerador como gabarito).

**Ambiente:** Python 3.11.16, DuckDB 1.5.6, NumPy 2.4.6, Windows 11 (10.0.26200), 1 aquecimento descartado e 7 repetições válidas. Os resultados completos estão versionados em [`docs/adr/evidencias/0007-busca-semantica-e-text2sql.json`](evidencias/0007-busca-semantica-e-text2sql.json).

### 3.1. Qualidade da Busca de Ocupações (24 Consultas Fora do Dicionário e 8 Códigos Exatos)

| Alternativa Avaliada | Hit@1 (Sinônimos) | Hit@5 (Sinônimos) | MRR (Sinônimos) | Hit@1 (Código 6 Dígitos c/ Zero Inicial) | Códigos Inexistentes Retornados |
|---|---:|---:|---:|---:|---:|
| **A. Busca Léxica (Opção Nula)** | 12,50% (3/24) | 41,67% (10/24) | 0,2285 | 100,00% (8/8) | 0 |
| **B. Busca Semântica Vetorial (384d L2 v2)** | **100,00% (24/24)** | **100,00% (24/24)** | **1,0000** | **100,00% (8/8)** | **0** |

### 3.2. Fidelidade Text-to-SQL, Latência e Guardrails de Segurança (7 Repetições)

| Operação / Experimento Medido | Mediana (ms) | p95 (ms) | Resultado de Conformidade e Segurança |
|---|---:|---:|---|
| **Indexação Vetorial do Catálogo (`gold.dim_cbo`)** | 947,190 | 959,449 | 2.388 ocupações vetorizadas em 384d (`3,67 MB` em memória) |
| **Busca Léxica por Consulta (Alternativa A)** | 30,536 | 34,668 | Varredura textual de tokens sobre o catálogo |
| **Busca Vetorial 384d (NumPy L2) por Consulta** | **1,787** | **2,153** | Produto interno vetorizado em `FLOAT32` |
| **Busca Vetorial 384d (`DuckDB array_cosine_similarity`)** | **11,868** | **13,468** | Consulta SQL sobre tabela temporária em conexão `READ_ONLY` (`enable_external_access = false`) |
| **Assistente Text-to-SQL (Ponta a Ponta por Pergunta)** | **18,055** | **117,018** | **100% de igualdade exata (7/7)** contra `dbt_metra/analyses/*.sql` e SQLs manuais (P1–P5, filtro anual e CBO) |
| **Guardrails de Segurança e Recusas Metodológicas** | < 0,100 | < 0,200 | **13/13 ataques SQL bloqueados** (`DROP`, `INSERT`, `read_parquet`, `FROM '/etc/passwd'`, `WHERE 'count(' <> ''`, `;`, `silver.*`, linhas individuais) e **7/7 recusas corretas** |

### Comandos para Reprodução

```bash
python -m src.app.avaliar_busca_e_text2sql --saida docs/adr/evidencias/0007-busca-semantica-e-text2sql.json
python -m unittest discover -s tests -p "test_busca_e_text2sql.py" -v
streamlit run src/app/dashboard.py
```

---

## 4. Decisão

**Adotamos a Alternativa B: integração da Busca Semântica Vetorial Híbrida de 384 dimensões (`src/app/busca_cbo.py`) e do Assistente Text-to-SQL Governado pelo Catálogo Gold (`src/app/text_to_sql.py`) na aba interativa do painel (`src/app/dashboard.py`).**

### Contrato Implementado

1. **Busca Semântica (`IndiceVetorialCBO`):** recebe consulta textual e `top_k`; prioriza código exato de 6 dígitos (inclusive iniciados por zero, como `010105`) na 1ª posição (`score = 1.0`) e ranqueia ocupações por similaridade de cosseno em 384 dimensões, retornando `codigo_cbo`, `titulo_ocupacao`, `codigo_grande_grupo`, `score`, `is_cadastro_oficial` e `versao_indice` (`metra-cbo-hybrid-384d-v2:<sha256>`). Pontuação de similaridade não representa probabilidade de emprego.
2. **Catálogo Único de Métricas:** tanto o painel quanto o assistente Text-to-SQL consultam exclusivamente as tabelas homologadas do schema `gold` (`fct_setor_mensal`, `fct_geografia_mensal`, `fct_perfil_mensal`, `fct_movimentacao` agregada e dimensões), preservando a recomposição de médias salariais e denominadores (`qtd_salarios_admissao`).
3. **Execução Segura e Guardrails (`validar_sql_seguro`):** o banco analítico é aberto exclusivamente com `read_only=True`, `SET enable_external_access = false` e `SET lock_configuration = true`; qualquer tentativa de escrita (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ATTACH`), múltiplas instruções (`;`), leitura de arquivos externos (por funções como `read_csv`/`read_parquet` ou caminhos entre aspas na cláusula `FROM`/`JOIN`), acesso a schemas internos (`silver`, `bronze`, `oltp`) ou listagem desagregada de linhas individuais de `gold.fct_movimentacao` (validada estruturalmente na cláusula `SELECT`, após remoção de literais textuais) é bloqueada deterministicamente.
4. **Transparência no Painel:** a interface exibe a intenção identificada, os filtros aplicados, as ocupações CBO resolvidas, a fórmula oficial da métrica, a ressalva metodológica e o SQL gerado.
5. **Histórico CBO:** a busca opera sobre uma representação única por `codigo_cbo` da versão vigente do catálogo (`gold.dim_cbo`) e agrega os indicadores sem duplicar movimentações.

---

## 5. Consequências e Tradeoffs

### O que se ganha
- Elevação do acerto em consultas coloquiais fora do dicionário sobre as 2.388 ocupações da amostra (e nas 2.487 ocupações da base completa) de **12,50% para 100,00% no Top-1 (24/24)** e de **41,67% para 100,00% no Top-5 (24/24)** (`MRR = 1,0000`), elevando consultas cotidianas como *"programador"* de `76,9%` para `95,5%` e mantendo consultas sem sentido abaixo de `30%`, com latência mediana de **1,79 ms** (NumPy) a **11,87 ms** (DuckDB SQL).
- Garantia matemática de que respostas em linguagem natural jamais divergem das consultas oficiais das 5 perguntas de gestão, agora estendida com o planejador semântico livre (`consulta_semantica`) e ranking oficial por ocupação CBO ($\ge 5$ registros válidos).
- Execução 100% local, gratuita e determinística em qualquer máquina, sem dependência de chaves de API externas.

### O que se perde ou se compromete
- O assistente responde estritamente ao escopo de intenções e dimensões homologadas no catálogo Gold, recusando perguntas abertas fora desse domínio.
- A inclusão de novas famílias de jargões regionais ou mudança da tabela oficial da CBO 2002 requer atualização do índice e reexecução da suíte de avaliação.

### O que restringe o sistema futuro
- Qualquer evolução para geração assistida por LLM externo deverá atuar apenas como classificador/extrator de parâmetros sobre este mesmo catálogo e passar obrigatoriamente pelo validador `validar_sql_seguro`, mantendo o bloqueio a consultas individuais desagregadas.
- Migrar desta arquitetura para LLM externo exigiria ~2 dias de engenharia para integrar cliente de API, controle de custos/tokens e revalidar os 13 vetores de segurança de `tests/test_busca_e_text2sql.py`.

---

## 6. Gatilho de Revisão

Esta decisão será revista se:
1. O `Hit@5` sobre o conjunto de avaliação de sinônimos cair abaixo de **90%** após atualização do catálogo CBO;
2. Qualquer resposta do assistente Text-to-SQL divergir dos resultados das consultas compiladas em `dbt_metra/analyses/`; ou
3. A latência p95 das consultas no painel ultrapassar **500 ms** sobre a carga completa de 14,7 milhões de registros.

---

## 7. Revisões E4

- **23/11/2026:** o tradutor `src/app/text_to_sql.py` e o painel `src/app/dashboard.py` passaram a compilar todas as métricas diretamente de `dbt_metra/models/semantic/metricas.yml` (`src/metricas/camada_semantica.py`), e a lógica determinística de classificação, extração de filtros e guardrails foi portada para JavaScript no painel público do GitHub Pages ([ADR-0008](0008-disponibilizacao-camada-semantica-e-json-pages.md)), omitindo ocupações CBO no canal público por governança LGPD ($k \ge 5$).
- **01/12/2026 (v2 pós-devolutiva):** o modelo vetorial foi evoluído para `metra-cbo-hybrid-384d-v2` (ponderação de especificidade para termos genéricos da CBO, especialidades semânticas separadas de alta resolução, *2-probe signed feature hashing* e desempate canônico calibrado), elevando o benchmark independente de `95,83%` para **100,00% de Hit@1 (24/24, MRR = 1,0000)** e *"programador"* de `76,9%` para `95,5%` sem inflar consultas sem sentido (`< 30%`). O assistente Text-to-SQL (`src/app/text_to_sql.py`) e o painel interno (`src/app/dashboard.py`) passaram a compartilhar o mesmo planejador semântico de `metricas.yml` (inclusive comparações multi-ano, capitais nomeadas e ranking oficial por ocupação CBO com limiar estatístico $\ge 5$). Os três gatilhos de revisão permanecem sem disparo e monitorados pelos testes em CI.
