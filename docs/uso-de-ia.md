# Política e Registro de Uso de IA no projeto

O uso de assistentes e agentes de IA nesta disciplina é **esperado, não apenas tolerado**. O princípio norteador é a **transparência e o entendimento real do raciocínio**, conforme estabelecido na [Política de Uso de IA](https://unb-bd2.github.io/PlanoEnsino/uso-de-ia/) oficial de Banco de Dados 2 (FCTE-UnB).

**Duas regras de forma:** Escreva **no momento do uso**, não na véspera da Entrega: registro reconstruído de memória sai impreciso, e imprecisão aqui é o que a política pune. E versione junto com o código: uma entrada por commit relevante é melhor que um resumo mensal.

**Não precisa registrar** autocompletar de editor, correção ortográfica ou tradução. Registre o que produziu artefato ou mudou uma decisão.

> *"Não há penalidade por usar. Há penalidade por não declarar e por não entender."*

---

## Onde é Utilizado e Declarado

- **Arquitetura e Decisões:** Apoio na exploração de tradeoffs técnicos, confronto de alternativas formais (CRUD vs. Insert-Only, 3FN vs. Flat) e levantamento de restrições de infraestrutura para os ADRs.
- **Implementação:** Construção de esquemas SQL versionados, scripts de automação, pipelines de ingestão e testes de integridade referencial.
- **Documentação:** Estruturação de páginas técnicas, diagramas conceituais (Mermaid) e relatórios no MkDocs.

---

## Registro de Entradas

Abaixo constam os registros de todas as atividades:

### 15/09/2026 - Planejamento de Arquitetura, Estruturação da Documentação e Planilha Técnica
- **Ferramenta:** Antigravity (Google DeepMind)
- **Onde:** `AI-USAGE.md`, `README.md`, `docs/diario/` e documentação MkDocs.
- **O que foi pedido:** Guia na seleção da stack técnica adequada para o Novo CAGED, estruturação do repositório.
- **O que foi aproveitado:** A escolha da arquitetura leve baseada em PostgreSQL (OLTP), MinIO/Parquet (Lakehouse), DuckDB/dbt (OLAP) e Metabase (Consumo); as justificativas técnicas e de mitigação de riscos para a planilha; a configuração do site de documentação com MkDocs Material.
- **Como foi verificado:** Confrontação com os requisitos do [Plano de Ensino](https://unb-bd2.github.io/PlanoEnsino/) e regras das Entregas (E1 a E4), checagem das diretrizes de vocabulário do [CONTEXT.md](https://github.com/UnB-BD2/PlanoEnsino/blob/main/CONTEXT.md) e viabilidade de execução reproduzível via Docker em máquina comum.
- **Quem revisou:** Arthur Evangelista

### 16/09/2026 - Camada bronze: carga dos CSVs brutos do Novo CAGED no PostgreSQL
- **Ferramenta:** Claude Code (Anthropic, Claude Opus 5)
- **Onde:** `src/db/`, `src/ingestao/carga_bronze.py`, `docker/ingestao/Dockerfile`, `docker-compose.yml`, `requirements-pipeline.txt`, `.dockerignore`, `.env.example`, `docs/camada-bronze.md`, `docs/diario/semana-04.md`.
- **O que foi pedido:** Atuar como engenheiro de dados para consumir os CSVs de `data/` e montar a camada bronze (dados brutos) seguindo a arquitetura do METRA.
- **O que foi aproveitado:** Perfil dos CSVs feito com DuckDB; schema `bronze` com todas as colunas como `TEXT` e linhagem por arquivo e linha; migração versionada com um executor simples; carga via `COPY` idempotente (SHA-256) e atômica por arquivo; serviços `postgres` e `ingestao-bronze` no Compose; página de documentação com as medições e os achados para a próxima camada.
- **Como foi verificado:** Carga executada em PostgreSQL 16.2 local com os 14.753.112 registros (54 s). Contagens por arquivo e por ano, nulos, zeros à esquerda e CBOs de 5 dígitos conferidos contra o perfil do DuckDB. Reexecução confirmou a idempotência, inclusive com arquivo renomeado. Um arquivo com linha malformada confirmou o rollback sem carga parcial. O caminho via Docker Compose não foi executado na máquina de desenvolvimento, que não tem Docker.
- **Quem revisou:** Lucas Alves

### 27/09/2026 - Camada Bronze Multi-Fontes (IBGE e CBO), Modelo 3FN Insert-Only e Reprodutibilidade E1
- **Ferramenta:** Antigravity (Google DeepMind)
- **Onde:** `src/db/migracoes/0002_camada_bronze_referencias.sql`, `src/db/migracoes/0003_modelo_transacional_oltp.sql`, `src/ingestao/carga_ibge.py`, `src/ingestao/carga_cbo.py`, `src/ingestao/carga_oltp.py`, `src/ingestao/executar_pipeline.py`, `data/caged_centro_oeste_amostra.csv`, `docker-compose.yml`, `docs/adr/0001-modelagem-sistema-origem.md`, `docs/camada-bronze.md`, `docs/arquitetura.md`, `README.md`.
- **O que foi pedido:** Integrar fontes de dados secundárias oficiais (IBGE Localidades, IBGE CNAE 2.0 e CBO 2002) para cumprir o critério de múltiplas fontes na E1, estruturar suas tabelas brutas na camada Bronze com idempotência e linhagem, implementar a normalização completa do modelo relacional transacional em 3FN com padrão estritamente *insert-only* e integridade referencial estrita para o Centro-Oeste (2023-2026), criar amostra representativa versionada de 2,8 MB para garantir reprodutibilidade sem passos manuais por terceiros, e documentar formalmente os três carimbos de tempo e a decisão no ADR 0001.
- **O que foi aproveitado:** Migração de tabelas bronze de referência; enriquecimento das tabelas de domínio do schema `oltp` (`municipio`, `cbo_2002`, `cnae_secao`, `cnae_subclasse`); rotina de transformação e carga idempotente Bronze -> OLTP 3FN com tratamento de outliers e reconciliação de chaves administrativas; unificação do orquestrador de pipeline no contêiner de ingestão; garantia de fallback automático para a amostra representativa de 49 mil linhas se os arquivos pesados de 828 MB não estiverem presentes; revisão ortográfica completa em português culto acentuado.
- **Como foi verificado:** Execução real em contêiner PostgreSQL 16 local no Docker, medição de tempo de carga (IBGE municípios 0,33s, CNAE 0,19s, CBO 0,25s), verificação de integridade referencial com junções SQL relacionais, teste de recuperação de linhagem de movimentações para o arquivo CSV físico de origem, teste de build do portal MkDocs e confirmação de idempotência.
- **Quem revisou:** Arthur Evangelista

### 05/10/2026 - Registro dos Diários de Bordo (Semanas 05 e 06), Feedback da E1 e Ajustes de Arquitetura
- **Ferramenta:** Antigravity (Google DeepMind)
- **Onde:** `docs/diario/semana-05.md`, `docs/diario/semana-06.md`, `mkdocs.yml`, `README.md`, `AI-USAGE.md`, `docs/uso-de-ia.md`.
- **O que foi pedido:** Estruturar e documentar de forma técnica e profissional as atividades das Semanas 05 e 06 nos diários de bordo, registrando os preparativos para a demonstração, o feedback da professora quanto ao excesso de complexidade acidental e sobrecarga de infraestrutura, a entrega e validação positiva da E1, a recomendação do Dagster em substituição ao Airflow, a avaliação de banco de dados vetorial e o aprimoramento do MER com o CAGED como entidade principal centralizando as chaves estrangeiras de IBGE e CBO.
- **O que foi aproveitado:** Redação dos diários de bordo seguindo estritamente as seções canônicas ("O que foi medido e analisado", "O que surpreendeu" e "O que foi decidido") sem inclusão de tabelas ou gráficos conforme instruído; síntese das diretrizes pedagógicas recebidas; atualização do menu de navegação do MkDocs Material e árvore do repositório no README; sincronização dos registros de transparência no uso de IA.
- **Como foi verificado:** Revisão do conteúdo técnico frente às orientações da disciplina e aos apontamentos da professora; verificação de links, coerência cronológica e observância à exigência de não inserção de tabelas ou gráficos nos diários.
- **Quem revisou:** Arthur Evangelista e Yan Matheus

### 05/10/2026 - Correção de código e criação de diagramas Mermaid
- **Ferramenta:** Antigravity (Google DeepMind)
- **Onde:** `docs/relacionamentos.md` e arquivos de código-fonte.
- **O que foi pedido:** Correção de bugs na implementação atual e auxílio na sintaxe para a criação de diagramas Mermaid.
- **O que foi aproveitado:** O código corrigido e a estrutura gerada para a visualização gráfica dos relacionamentos no diagrama.
- **Como foi verificado:** Validação do funcionamento do código corrigido e verificação da renderização do diagrama na documentação.
- **Quem revisou:** Euller Júlio

### 05/10/2026 - Documentação dos relacionamentos entre as bases
- **Ferramenta:** Codex (OpenAI).
- **Onde:** `docs/relacionamentos.md`, `docs/camada-bronze.md`, `docs/dominio.md`, `mkdocs.yml`, `AI-USAGE.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Esclarecer no GitHub Pages os pares de tabelas e os códigos que relacionam CAGED, IBGE, CBO e CNAE na branch `fix/git-pages-docs`.
- **O que foi aproveitado:** Página com correspondências entre fontes Bronze, FKs e cardinalidades do OLTP, diagrama Mermaid, regras de padronização implementadas, limitações e exemplo SQL; inclusão na navegação e links nas páginas existentes.
- **Como foi verificado:** Conferência com as migrações 0002 e 0003 e com `src/ingestao/carga_oltp.py`; geração do site com `mkdocs build --strict`. A consulta foi conferida contra o schema, mas não executada em PostgreSQL. A renderização visual do Mermaid no navegador não foi verificada.
- **Quem revisou:** Euller Júlio

### 05/10/2026 - Atualização da documentação da arquitetura da plataforma
- **Ferramenta:** ChatGPT (OpenAI).
- **Onde:** `README.md`
- **O que foi pedido:** Atualizar a documentação para refletir a nova arquitetura pragmática adotada pelo projeto, substituindo a proposta anterior baseada em PostgreSQL + MinIO + CDC + DuckDB + dbt + Metabase + ETL reverso, por uma arquitetura simplificada centrada em PostgreSQL como fonte transacional OLTP e DuckDB como motor analítico principal.
- **O que foi aproveitado:** Revisão do diagrama arquitetural; manutenção do PostgreSQL 16 na E1 como fonte transacional em 3FN; remoção do MinIO como componente obrigatório; simplificação da E2 para extração analítica via DuckDB e/ou Parquet; manutenção do dbt-duckdb e Star Schema na E3; e reformulação da E4 para consumo direto de dados e métricas a partir do DuckDB ou Parquet, sem dependência obrigatória de Metabase ou ETL reverso.
- **Como foi verificado:** A atualização foi comparada com a decisão arquitetural registrada no ADR de simplificação da plataforma, garantindo consistência entre o diagrama, a descrição das entregas e a separação de responsabilidades entre PostgreSQL e DuckDB.
- **Quem revisou:** Davi Camilo

### 10/10/2026 - Implementação mínima da ADR 0002 com DuckDB

- **Ferramenta:** Codex (OpenAI).
- **Onde:** `src/analise.py`, `requirements-pipeline.txt`, `README.md`, `AI-USAGE.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Implementar o plano mínimo PostgreSQL → DuckDB local → tabelas no terminal, com um único módulo de código, preservando a E1 e evitando componentes adicionais.
- **O que foi aproveitado:** Carga transacional em modo somente leitura da origem, substituição integral e atômica da tabela DuckDB, indicadores anuais e consolidados de saldo e salário médio nominal de admissão, diferenças capital − interior, denominadores salariais e competências disponíveis; configuração via variáveis libpq e instruções no README.
- **Como foi verificado:** Migrações e cargas Bronze/OLTP da amostra de 49.178 registros em PostgreSQL 16.15 descartável, com cadastros de teste; conciliação de contagens, códigos, tipos e indicadores com SQL PostgreSQL; reexecução sem duplicação; tentativa de escrita na origem recusada; casos controlados de salários nulos/zero, desligamentos, médias por evento, municípios sentinela, grupos ausentes e arredondamento final; rollback em falha SQL e carga vazia; falha de conexão com saída 1, sem apresentação de resultados antigos. Usados DuckDB 1.5.6 e arquivos temporários, sem testes permanentes; documentação validada com `python3 -m mkdocs build --strict`. A ingestão completa das APIs IBGE/CBO e os benchmarks da ADR não foram reproduzidos.
- **Quem revisou:** Tiago Antunes

### 13/10/2026 - Extração para Parquet e tabela Delta (E2, tarefa 2)

- **Ferramenta:** Claude Code (Anthropic, Claude Opus 5.5)
- **Onde:** `src/extracao/exportar_parquet.py`, `src/extracao/materializar_delta.py`, `src/extracao/validar_lake.py`, `requirements-pipeline.txt`, `docs/camada-parquet.md`, `mkdocs.yml`, `README.md`, `AI-USAGE.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Analisar como implementar as tarefas 2 e 5 da E2 (Parquet, Delta/Iceberg e compressão) seguindo os padrões do projeto, dividir o trabalho entre dois integrantes e implementar a parte de extração para Parquet e materialização da tabela Delta, deixando a comparação de compressão e o ADR para o outro integrante.
- **O que foi aproveitado:** Extração 1:1 das cinco tabelas do schema `oltp` via DuckDB em modo somente leitura, com `movimentacao` particionada por ano, conciliação de contagens e substituição atômica; materialização da tabela Delta com `deltalake` (delta-rs) lida por `delta_scan`; parâmetro `--compressao` com padrão provisório `snappy`; validação que compara a consulta da pergunta central entre PostgreSQL, Parquet e Delta; a escolha de Delta em vez de Iceberg por dispensar catálogo; página de documentação e instruções no README.
- **Como foi verificado:** Pipeline E1 executado com a amostra de 49.178 registros em PostgreSQL 16 via Docker Compose; extração, materialização e validação executadas com DuckDB 1.5.6 e deltalake 1.6.6 em Python 3.14, com indicadores idênticos nas três fontes e iguais aos de `python3 -m src.analise`; conferência de tipos e de zeros à esquerda nos códigos; reexecução sem acúmulo de registros; senha incorreta com saída 1 e extração anterior preservada; materialização sem Parquet com saída 1; teste direto de que a extensão `delta` do DuckDB 1.5.6 não cria tabelas; documentação validada com `mkdocs build --strict`. Não foi testado com a base completa de 14,7 milhões de registros nem em Python 3.12; nenhuma comparação de compressão foi medida.
- **Quem revisou:** Lucas Alves

### 15/10/2026 - Comparação de compressão Parquet (E2, tarefa 2)

- **Ferramenta:** Codex (OpenAI).
- **Onde:** `src/extracao/comparar_compressao.py`.
- **O que foi pedido:** Implementar somente o benchmark de compressão, ADR 0003, adoção do vencedor, diário e declaração de IA, com commits atômicos.
- **O que foi aproveitado:** Benchmark de uncompressed, Snappy e Zstd, cópia única da fonte, particionamento por ano, aquecimento, sete repetições, varredura de todas as colunas, comparação exata dos dados e relatório JSON. Opção local de CSV tipado para reproduzir com a amostra versionada.
- **Como foi verificado:** Execução com DuckDB 1.5.6 e Python 3.12 sobre as 49.178 linhas da amostra. Os três codecs preservaram schema e multiconjunto de linhas em todas as rodadas. PostgreSQL e Docker indisponíveis neste ambiente: o modo PostgreSQL não foi executado. Os campos de linhagem no modo amostral são reconstruídos e declarados; não se trata de uma exportação do banco populado.
- **Quem revisou:** Euller Júlio.

#### Continuação — ADR e evidências

- **Onde:** `docs/adr/0003-compressao-parquet.md`, relatório JSON em `docs/adr/evidencias/` e navegação em `mkdocs.yml`.
- **O que foi aproveitado:** ADR no template de seis passos, números reais da execução e critério de seleção definido no benchmark. Snappy venceu; a limitação do recorte amostral está explícita.
- **Como foi verificado:** Tabela confrontada com as medianas e tamanhos do JSON; preservação das sete medições por codec e das condições de reprodução.

#### Continuação — padrão de compressão

- **Onde:** `src/extracao/exportar_parquet.py` e `docs/camada-parquet.md`.
- **O que foi aproveitado:** Manutenção de `COMPRESSAO_PADRAO = "snappy"`, vencedor medido, com remoção da indicação de escolha provisória e referência à ADR 0003.
- **Como foi verificado:** O padrão permaneceu Snappy e o benchmark validou seus arquivos. A escrita Delta e o acesso PostgreSQL não foram executados.

#### Continuação - diário e validação final

- **Onde:** `docs/diario/semana-08.md`, `mkdocs.yml` e este registro.
- **O que foi aproveitado:** Registro do que foi medido, do resultado inesperado e da decisão, sem atribuir ao integrante uma revisão ainda não realizada.
- **Como foi verificado:** Benchmark principal completo; casos locais adicionais com valores vazios, salário negativo, códigos com zeros e linhas de entrada repetidas; caminho com apóstrofo; rejeição de origem vazia/ausente, menos de três repetições e zero threads; compilação dos módulos Python, `git diff --check` e geração da documentação com `python -m mkdocs build --strict`. Os testes auxiliares usam dados controlados e não compõem os números da ADR.

### 17/10/2026 - Implementação de CDC por decodificação lógica do WAL (E2, tarefa 1)

- **Ferramenta:** ChatGPT (OpenAI).
- **Onde:** `docker-compose.yml`, `src/cdc/01_preparar.sh`, `src/cdc/02_consumir.sh`, `src/cdc/03_testar.sh`.
- **O que foi pedido:** Analisar como implementar o CDC (Change Data Capture) no PostgreSQL existente, seguindo a arquitetura do projeto e os requisitos da E2. Foram avaliadas alternativas com Debezium e Kafka, optando-se pela decodificação lógica nativa do PostgreSQL utilizando `pg_recvlogical` e o plugin `test_decoding`, sem necessidade de serviços adicionais, considerando o nível de complexidade do projeto. Também foi solicitada a criação de scripts para configurar o CDC, capturar alterações e comprovar a propagação dos eventos para um arquivo.
- **O que foi aproveitado:** Configuração do PostgreSQL 16 com `wal_level=logical`, `max_replication_slots` e `max_wal_senders`; criação do slot lógico `metra_cdc_slot`; utilização do `pg_recvlogical` para consumir alterações do WAL; armazenamento dos eventos em `data/cdc/eventos.log`; criação da tabela auxiliar `oltp.cdc_probe` para testar operações sem modificar os dados reais do Novo CAGED; scripts automatizados para preparação, consumo e teste de `INSERT` e `UPDATE`.
- **Como foi verificado:** Execução dos scripts de CDC no ambiente Docker Compose e conferência do arquivo `data/cdc/eventos.log`. Foi comprovada a captura de um `INSERT` na tabela `oltp.cdc_probe`, registrado na transação 769, e de um `UPDATE` no mesmo registro, registrado na transação 770. Ambos apresentaram os respectivos comandos `BEGIN` e `COMMIT`, demonstrando que as alterações confirmadas no PostgreSQL foram capturadas e propagadas para o arquivo. Verificou-se que a regra `*.log` do `.gitignore` impede o versionamento de novos arquivos de log. Os testes comprovaram a captura e propagação de eventos, mas não validaram o reprocessamento com deduplicação nem a integração com a camada analítica.
- **Quem revisou:** Davi Camilo

#### Continuação - Atualização da documentação no README

- **Onde:** `README.md`.
- **O que foi pedido:** Auxílio na atualização e padronização do README do projeto, incluindo a descrição da implementação de CDC e reprocessamento idempotente da E2.
- **O que foi aproveitado:** Inclusão de instruções para executar os scripts de CDC e replay, com explicações sobre a captura de alterações via `pg_recvlogical`, armazenamento dos eventos e deduplicação com SQLite.
- **Como foi verificado:** Os textos e comandos foram revisados quanto à clareza, coerência técnica e padronização com as demais seções do README.

#### Continuação - Documentação do CDC e Reprocessamento Idempotente (E2, tarefa 1)

- **Onde:** `docs/cdc.md`.
- **O que foi pedido:** Auxílio na elaboração e organização da documentação técnica da implementação de CDC e reprocessamento idempotente, seguindo a ideia adotado nas documentações da Camada Bronze e da extração para Parquet e Delta.
- **O que foi aproveitado:** Estruturação da documentação com visão geral, arquitetura e diagrama Mermaid, descrição dos scripts, regras de captura e deduplicação, instruções de execução, testes de validação e evidências de funcionamento. Foram detalhados o uso de `pg_recvlogical` com `test_decoding`, a propagação dos eventos para `eventos.log` e o reprocessamento com deduplicação em SQLite, incluindo as limitações da solução.
- **Como foi verificado:** O conteúdo foi revisado quanto à coerência com a implementação existente e à padronização com as demais páginas do projeto. Foram consideradas as evidências reais de captura de `INSERT` e `UPDATE`, além dos resultados dos testes automatizados de replay.

### 17/10/2026 - Apoio à ADR 0004 e esclarecimentos sobre PostgreSQL e CDC

- **Ferramenta:** ChatGPT (OpenAI).
- **Onde:** `docs/adr/0004-cdc-decodificacao-logica.md`; orientações de terminal fornecidas no chat.
- **O que foi pedido:** Auxílio para resolver o conflito da porta 5432 no Docker Compose, conectar ao PostgreSQL no container e esclarecer a presença de WAL no projeto; elaboração da estrutura inicial da ADR 0004; e revisão da tabela.
- **O que foi aproveitado:** Instruções para usar `POSTGRES_PORT=5433`, acessar o banco com `psql` e verificar a biblioteca `test_decoding.so`, o utilitário `pg_recvlogical`, `wal_level` e o carregamento do plugin com um slot temporário. Estruturação da ADR com contexto, alternativas, decisão, consequências e gatilhos de revisão, distinguindo conectores, clientes e plugins. Consulta às documentações oficiais do PostgreSQL, Debezium e wal2json.
- **Como foi verificado:** Leitura da configuração do Compose, das ADRs e das evidências da ADR 0003;. Não foram executados conexão ao banco, teste do plugin ou benchmark de CDC. As alterações de documentação solicitadas para a ADR ficaram restritas a ela.
- **Quem revisou:** Tiago Antunes.

### 18/10/2026 - Revisão de conformidade da E2, correção de bug SQLite no Windows, tratamento de dado atrasado e Diários 07 a 09

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `src/cdc/04_reprocessar.py`, `tests/test_cdc_replay.py`, `docs/camada-parquet.md`, `docs/cdc.md`, `docs/adr/0004-cdc-decodificacao-logica.md`, `docs/diario/semana-07.md`, `docs/diario/semana-08.md`, `docs/diario/semana-09.md`, `mkdocs.yml`, `README.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Auditar todo o repositório frente aos requisitos da Entrega E2, corrigir o bloqueio de arquivo nos testes em ambiente Windows, explicitar e testar o tratamento de dados atrasados e reprocessamento de janela, e auxiliar na documentação dos diários de bordo das Semanas 07, 08 e 09.
- **O que foi aproveitado:** Fechamento explícito da conexão SQLite com `contextlib.closing` em `04_reprocessar.py`; adição do teste unitário `test_dado_atrasado_e_reprocessamento_janela`; documentação das regras de roteamento por tempo do evento (`ano`) e reprocessamento de janela em `docs/camada-parquet.md` e `docs/cdc.md`; alinhamento cronológico dos diários das Semanas 07 (apresentação E1 e ADR 0002), 08 (Parquet, Delta Lake e ADR 0003) e 09 (CDC lógico, replay idempotente e ADR 0004); atualização do `README.md` e `ADR 0004`.
- **Como foi verificado:** Leitura e análise de todos os arquivos modificados pela IA, execução da suíte de testes unitários no Windows (`python -m unittest discover -s tests -p "test_cdc_replay.py" -v` com 3 testes aprovados em 0,21s) e validação do build estrito da documentação (`python -m mkdocs build --strict`).
- **Quem revisou:** Arthur Evangelista.

### 28/10/2026 - Projeto dbt-duckdb e camada Silver (E3, Marco 1)

- **Ferramenta:** Claude Code (Anthropic, Claude Opus 5.5).
- **Onde:** `dbt_metra/` (`dbt_project.yml`, `profiles.yml`, `macros/generate_schema_name.sql`, `models/staging/`), `requirements-pipeline.txt`, `.gitignore`, `README.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Planejar e implementar a inicialização do projeto `dbt_metra/` com dbt-duckdb lendo o Parquet de `data/lake/parquet/` e os modelos `stg_movimentacao`, `stg_municipio`, `stg_cbo` e `stg_cnae` da camada Silver, sem invadir as tarefas de Gold, testes e orquestração dos demais integrantes.
- **O que foi aproveitado:** Fontes Parquet por tabela via `external_location` com `hive_partitioning = false`; Silver materializada como tabela no schema `silver` de um arquivo DuckDB próprio (`data/metra_analitico.duckdb`); macro de schema sem prefixo; modelos 1:1 com nomes padronizados, `competencia`, `tipo_evento`, `salario_valido`, guarda de unicidade por `id_movimentacao` e marcações de sentinelas e cadastros não oficiais; códigos demográficos mantidos sem decodificação para a Gold; pasta `marts/` reservada; caminhos configuráveis por `METRA_LAKE_PARQUET` e `METRA_DUCKDB`.
- **Como foi verificado:** A partir de banco vazio, pipeline E1 com a amostra de 49.178 registros, extração para Parquet e `dbt build` executados dentro da imagem de ingestão (Python 3.12.15, dbt-core 1.12.6, dbt-duckdb 1.11.1, DuckDB 1.5.6), com os 4 modelos criados e `target/manifest.json` gerado por `dbt parse`; o mesmo `dbt build` na venv local (Python 3.14), reexecutado sem erro e com `METRA_LAKE_PARQUET` absoluto; diretório inexistente falhando com erro claro; contagens de cada modelo iguais às do Parquet de origem; tipos conferidos (`ano` INTEGER, códigos texto, salários DECIMAL); pergunta central recalculada sobre `silver.stg_movimentacao` e `silver.stg_municipio` idêntica à consulta de `src/analise.py` sobre o Parquet. Não foram escritos testes dbt (tarefa de outro integrante) nem testado com a base completa de 14,7 milhões de registros.
- **Quem revisou:** Lucas Alves.

### 29/10/2026 - Antecipação das tarefas de qualidade, modelagem e governança de Euller

- **Ferramenta:** Codex (OpenAI).
- **Onde:** `dbt_metra/models/staging/`, `dbt_metra/tests/generic/qualidade.sql`, `tests/test_dbt_quality.py`, `src/qualidade/avaliar_granularidade.py`, ADRs 0005/0007 e evidências, `docs/camada-analitica-dbt.md`, `docs/consumo-e-governanca.md`, `README.md`, `mkdocs.yml` e este registro.
- **O que foi pedido:** Revisar a linguagem e formatação das ADRs 0003 e 0004.
- **O que foi aproveitado:** 122 testes dbt de schema, integridade, volume, distribuição e regras da Silver/fontes; sete cenários de integração com falhas intencionais; benchmark reproduzível de granularidades; Star Schema e SCD propostos; ADR-0005 com medições; ADR-0007 com contrato e protocolo ainda não implementados; catálogo e governança preliminares.
- **Como foi verificado:** Dez testes Python passaram (sete novos de integração dbt e três existentes de CDC), em 19,386 s. No cenário válido, os quatro modelos e 122 testes dbt passaram sobre Parquet sintético isolado; nos negativos, falhas/avisos esperados foram confirmados. O benchmark usou 49.178 registros reais da amostra com normalização e linhagem sintética, reconciliando métricas entre dois grãos; evidências em `docs/adr/evidencias/0005-granularidade.json`. Build estrito MkDocs e `git diff --check` passaram.
- **Quem revisou:** Euller Júlio

### 30/10/2026 - Camada Gold e regras SQL das cinco perguntas (E3, Marco 1)

- **Ferramenta:** Codex (OpenAI), com a skill ponytail para manter a implementação restrita ao escopo aprovado.
- **Onde:** `dbt_metra/models/marts/`, `dbt_metra/macros/`, `dbt_metra/analyses/`, `dbt_metra/dbt_project.yml`, `tests/test_gold.py`, `README.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Planejar dimensões e fatos Gold sobre a Silver existente, contratos de consumo e SQL reproduzível das cinco perguntas de gestão, sem implementar as tarefas dos outros integrantes.
- **O que foi aproveitado:** Cinco dimensões, fato detalhada e três fatos mensais reconstruídas integralmente; chaves naturais e perfil demográfico por combinação observada; somas e denominadores para médias salariais de admissão; consultas P1–P5 com janela de calendário, distinção entre mês ausente e zero observado, comparação capital/interior e diferenças salariais descritivas.
- **Como foi verificado:** Dez testes de negócio aprovados com Parquet temporário e execução real de `dbt build` e `dbt compile` em DuckDB isolado (Python 3.12.3, dbt-core 1.12.6, dbt-duckdb 1.11.1 e DuckDB 1.5.6). A amostra versionada, com referências sintéticas de teste, conciliou 49.178 eventos, 25.325 admissões, 23.853 desligamentos e saldo 1.472; as cinco análises compiladas foram executadas sobre ela. Os três testes existentes de CDC também passaram.
- **Quem revisou:** Tiago Antunes

### 01/11/2026 - Configuração e validação do ambiente Dagster (E3)

- **Ferramenta:** Codex e ChatGPT (OpenAI).
- **Onde:** `dagster_metra/definitions.py`, `workspace.yaml`, `docker/dagster/Dockerfile`, `docker-compose.yml`, `requirements-pipeline.txt` e `README.md`.
- **O que foi pedido:** Auxílio na configuração e validação do ambiente de orquestração da E3, utilizando `dagster`, `dagster-dbt` e `dagster-webserver`, integrado aos modelos dbt do projeto METRA. Foram solicitadas orientações para executar o ambiente localmente, configurar o `workspace.yaml` e verificar o funcionamento da interface e dos assets.
- **O que foi aproveitado:** Estrutura geral fornecida, configuração do carregamento do módulo `dagster_metra.definitions` pelo `workspace.yaml` e inicialização do servidor com `dagster dev -w workspace.yaml`. Também foram aproveitadas recomendações para verificar a integração com o dbt, a disponibilidade dos arquivos Parquet da E2, o carregamento dos assets e a execução das materializações pela interface do Dagster.
- **Como foi verificado:** O ambiente foi inicializado com sucesso utilizando `dagster dev -w workspace.yaml`, com carregamento das variáveis de ambiente do arquivo `.env` e inicialização dos serviços internos do Dagster. A inicialização confirmou o funcionamento do servidor, mas não comprovou, por si só, a materialização dos assets, a execução completa dos modelos Silver e Gold ou a integração via Docker, os quais já foram validados manualmente (todos OK).
- **Quem revisou:** Davi Camilo

#### Continuação - Transformação das etapas em assets do Dagster (E3)

- **Onde:** `dagster_metra/assets.py`, `dagster_metra/definitions.py`, `docker/dagster/Dockerfile`, `docker-compose.yml` e `README.md`.
- **O que foi pedido:** Auxílio para transformar as etapas de `src/ingestao/executar_pipeline.py` e `src/extracao/exportar_parquet.py` em assets do Dagster, mantendo a execução original dos scripts e organizando a dependência entre ingestão, extração e camada analítica.
- **O que foi aproveitado:** Criação dos assets `executar_pipeline` e `exportar_parquet`, com dependência explícita entre eles; registro dos assets no `Definitions`; inclusão do código `src/` na imagem do Dagster; configuração das variáveis `PG*` e da dependência de saúde do PostgreSQL no Compose; atualização das instruções de uso no README.
- **Como foi verificado:** Compilação dos módulos Python, validação do carregamento das definições com `dagster definitions validate -w workspace.yaml`, confirmação da dependência `executar_pipeline → exportar_parquet`, validação do `docker compose config --quiet` e execução de `git diff --check`.

### 02/11/2026 - Integração da linhagem dos assets dbt no Dagster (E3)

- **Ferramenta:** Codex (OpenAI).
- **Onde:** `dagster_metra/definitions.py` e `README.md`.
- **O que foi pedido:** Conectar os assets do dbt aos assets de ingestão e extração do Dagster para que o grafo de linhagem completo apareça na interface do Dagster.
- **O que foi aproveitado:** Criação de specs virtuais para os cinco sources `lake/*` definidos no manifesto dbt, cada um dependente de `exportar_parquet`; reutilização do `DagsterDbtTranslator` para preservar as chaves e dependências entre sources, Silver e Gold; atualização da documentação com o fluxo completo `executar_pipeline → exportar_parquet → lake/* → Silver → Gold`.
- **Como foi verificado:** O grafo de assets foi construído com as dependências dos cinco sources apontando para `exportar_parquet`, e a definição foi validada com `Definitions.validate_loadable`. Também foram verificadas a compilação dos módulos Python e a ausência de erros de whitespace com `git diff --check`, e a visualização do grafo de linhagem completo na UI do Dagster também foi revisada.
- **Quem revisou:** Davi Camilo

#### Continuação - Correções da revisão do ambiente Dagster (E3)

- **Onde:** `docker/dagster/Dockerfile`, `docker-compose.yml` e `README.md`.
- **O que foi pedido:** Resolver os pontos levantados na revisão: garantir a geração do manifesto dbt em clone limpo, iniciar o `dagster-daemon` junto ao webserver e esclarecer no README que os testes genéricos de qualidade do dbt dependem da entrega específica de qualidade.
- **O que foi aproveitado:** Inclusão de `dbt parse --no-partial-parse` no build da imagem Dagster; criação do serviço `dagster-daemon` com `DAGSTER_HOME` compartilhado com o webserver; atualização do comando de inicialização para subir explicitamente PostgreSQL, webserver e daemon; e correção da documentação para não afirmar que os `data_tests` já existem no manifesto.
- **Como foi verificado:** O `dbt parse` local e o build Docker das imagens `dagster-webserver` e `dagster-daemon` foram concluídos com sucesso. Os 13 testes existentes passaram. O Compose manteve PostgreSQL saudável, webserver e daemon ativos; uma materialização real de `exportar_parquet` executada dentro do container terminou com `ASSET_MATERIALIZATION`, `STEP_SUCCESS` e `RUN_SUCCESS`.

#### Continuação - Correção de concorrência na exportação Parquet (E3)

- **Onde:** `src/extracao/exportar_parquet.py` e `requirements-pipeline.txt`.
- **O que foi pedido:** Investigar falhas repetidas de materialização do asset `exportar_parquet`, causadas por `OSError: [Errno 39] Directory not empty` na substituição de `data/lake/parquet.tmp` por `data/lake/parquet`.
- **O que foi aproveitado:** Diagnóstico de que o diretório temporário fixo não era seguro para execuções concorrentes; inclusão de `FileLock` para serializar a exportação; criação de diretório temporário exclusivo por execução; troca com diretório de backup e restauração da extração anterior se a substituição falhar; declaração explícita da dependência `filelock`.
- **Como foi verificado:** Compilação e importação do módulo sem erro, `git diff --check`, execução dos 13 testes existentes com resultado `OK`, reconstrução das imagens Docker e nova materialização de `exportar_parquet` no Compose com `ASSET_MATERIALIZATION`, `STEP_SUCCESS` e `RUN_SUCCESS`.

### 03/11/2026 - Separação da entrega de qualidade e documentação de Euller

- **Ferramenta:** Codex (OpenAI).
- **Onde:** contratos e testes em `dbt_metra/models/staging/` e `dbt_metra/tests/generic/qualidade.sql`, `tests/test_dbt_quality.py`, `src/qualidade/avaliar_granularidade.py`, `docs/adr/0005-modelagem-analitica-dbt.md`, suas evidências, `docs/camada-analitica-dbt.md`, `README.md`, `mkdocs.yml` e este registro.
- **O que foi pedido:** Abrir um PR restrito à parte já implementada de Euller na E3, preservando a branch `feat/qualidade-analitica` para continuar o trabalho compartilhado com Arthur.
- **O que foi aproveitado:** Separação dos 122 testes genéricos de fontes/Silver, sete cenários de integração, benchmark de granularidade e documentação analítica em branch baseada na main atual. O Star Schema foi alinhado aos nomes e relacionamentos da Gold existente. A cobertura genérica da Gold e o SCD continuam explicitamente pendentes. ADR-0007 e consumo/governança não fazem parte desta entrega.
- **Como foi verificado:** Execução dos sete cenários de integração com dbt real e Parquet sintético; build estrito MkDocs; repetição do benchmark sobre as 49.178 linhas da amostra, com reconciliação de métricas e reprodução das contagens/tamanhos. As evidências versionadas da ADR preservam a medição original de 29/10. Comparação do commit e estado local da branch original para garantir sua preservação. A revisão visual do diagrama e a aprovação formal da ADR permanecem pendentes.
- **Quem revisou:** Euller Júlio.

### 03/11/2026 - Busca Semântica de Ocupações CBO, Assistente Text-to-SQL Governado e ADR 0007 (E4)

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `src/app/` (`__init__.py`, `busca_cbo.py`, `text_to_sql.py`, `banco_analitico.py`, `dashboard.py`, `avaliar_busca_e_text2sql.py`), `tests/test_busca_e_text2sql.py`, `docs/adr/0007-busca-semantica-e-consumo.md`, `docs/adr/evidencias/0007-busca-semantica-e-text2sql.json`, `docs/consumo-e-governanca.md`, `mkdocs.yml`, `requirements-pipeline.txt`, `README.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Integrar a busca semântica vetorial de ocupações da CBO 2002 e o assistente Text-to-SQL governado pelo catálogo de métricas da camada `gold` em uma aba do painel Streamlit, concluir os experimentos do protocolo da ADR 0007 na branch `feat/qualidade-analitica` (unificada com a `main`) e documentar as evidências reproduzíveis.
- **O que foi aproveitado:** Índice vetorial híbrido de 384 dimensões normalizado em norma $L_2$ (`IndiceVetorialCBO`) com busca por produto interno em NumPy e `array_cosine_similarity(vetor::FLOAT[384], ?::FLOAT[384])` sobre relação PyArrow registrada no DuckDB; priorização de códigos exatos de 6 dígitos (incluindo zero inicial); assistente `AssistenteTextToSQL` cobrindo as cinco perguntas de gestão (P1–P5) e consultas ocupacionais com recomposição de médias salariais ponderadas; validador sintático `validar_sql_seguro` bloqueando DDL/DML, leitura externa, schemas fora de `gold` e listagem de registros individuais de `gold.fct_movimentacao`; painel Streamlit em duas abas; script de benchmark reproduzível e suíte de 8 testes automatizados.
- **Como foi verificado:** Execução do benchmark `python -m src.app.avaliar_busca_e_text2sql` (7 repetições após aquecimento sobre 49.178 movimentações e 1.272 códigos CBO: `Hit@5 = 100,0%` e `Hit@1 = 95,83%` vs. `58,33%` na busca léxica; 6/6 respostas Text-to-SQL idênticas aos SQLs compilados de referência; 10/10 ataques SQL bloqueados), aprovação das 4 suítes de testes do repositório (`test_cdc_replay.py`, `test_dbt_quality.py`, `test_gold.py` e `test_busca_e_text2sql.py`), validação do build estrito da documentação (`python -m mkdocs build --strict`) e `git diff --check`.
- **Quem revisou:** Arthur Evangelista e Euller Júlio.

### 05/11/2026 - ADR-0006 e documentação da orquestração com Dagster (E3)

- **Ferramenta:** Codex (OpenAI).
- **Onde:** `docs/adr/0006-orquestracao-com-dagster.md`, `docs/orquestracao.md`, `docs/arquitetura.md` e `README.md`.
- **O que foi pedido:** Elaborar a base da ADR-0006 e a documentação operacional da orquestração após a integração dos assets Python e dbt no Dagster.
- **O que foi aproveitado:** Registro da adoção do Dagster para o pipeline; documentação da sequência `executar_pipeline` → `exportar_parquet` → `lake/*` → Silver → Gold; explicação de que os cinco sources Parquet são assets virtuais; instruções para execução local e via Docker Compose, uso do manifesto dbt, materialização na UI e diagnóstico; inclusão do grafo visual existente; correção da descrição arquitetural que ainda tratava Dagster como alternativa em avaliação.
- **Como foi verificado:** `dagster definitions validate -w workspace.yaml` concluído com sucesso; `docker compose config --quiet` concluído com sucesso; `git diff --check` sem erros. Além disso, as informações do texto foram revisadas e algumas poucas, alteradas.
- **Quem revisou:** Davi Camilo

### 09/11/2026 - Fechamento da E3: SCD tipo 2, testes Gold, retry/backfill e EXPLAIN

- **Ferramenta:** Claude Code (Anthropic, Claude Opus 5.5).
- **Onde:** `dbt_metra/snapshots/snp_cbo.yml`, `dbt_metra/models/marts/dim_cbo_historico.sql`, `dbt_metra/models/marts/_gold__models.yml`, `dbt_metra/tests/assert_cbo_uma_versao_vigente.sql`, `dagster_metra/assets.py`, `dagster_metra/definitions.py`, `src/qualidade/comparar_explain.py`, `docs/adr/evidencias/0005-explain-*.json`, `tests/test_scd_cbo.py`, `tests/test_orquestracao.py`, `AI-USAGE.md`, `README.md`, `docs/camada-analitica-dbt.md`, `docs/orquestracao.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Fechar as lacunas da E3 apontadas na revisão da Squad (SCD, retry/backfill, testes da Gold e EXPLAIN antes/depois) e recriar o `AI-USAGE.md` na raiz, em commits separados, deixando o Streamlit no Compose e as docs do painel para outro integrante.
- **O que foi aproveitado:** Snapshot dbt da CBO (estratégia `check`, `hard_deletes: invalidate`) e `gold.dim_cbo_historico` com intervalos `[observado_desde, observado_ate)`, mantendo `dim_cbo` como versão vigente; 54 testes da Gold (`unique`, `not_null`, `relationships`, `accepted_values`, contagem igual à Silver, grão dos agregados e contratos do SCD); `RetryPolicy` em todos os assets, job `pipeline_metra` com schedule mensal e asset `conciliacao_mensal` particionado por competência com `BackfillPolicy.single_run()`; script de EXPLAIN que compara a P1 na fato detalhada, no agregado mensal e na origem PostgreSQL com `EXPLAIN (ANALYZE, BUFFERS)`.
- **Como foi verificado:** Na imagem `docker/dagster/Dockerfile` (Python 3.12.16, Dagster 1.13.28, dbt 1.12.6, DuckDB 1.5.6): suíte com 41 testes aprovados, incluindo o teste que roda o dbt duas vezes e muda um título entre elas; `dbt build` na amostra com PostgreSQL do zero, com 191 nós e nenhuma falha; job `pipeline_metra` executado pelo Dagster; backfill das 46 competências de jan/2023 a out/2026 em uma execução, sem divergência; retry demonstrado com o PostgreSQL parado e religado durante as tentativas (duas falhas e sucesso na terceira). EXPLAIN na amostra (sem ganho, abaixo de 1 ms) e numa Gold completa de 14.753.112 movimentações construída em diretório temporário a partir dos CSVs integrais, com os 176 testes dbt aprovados (33,27 ms antes e 0,84 ms depois, respostas idênticas). Não foram verificados: os schedules disparando pelo daemon (estão desligados por padrão), a associação de cada fato à versão histórica da CBO (não implementada) e a base completa no PostgreSQL.
- **Quem revisou:** Lucas Alves.

### 09/11/2026 - Painel Streamlit no Docker Compose

- **Ferramenta:** Claude Code (Anthropic, Claude Opus 5.5).
- **Onde:** `docker/painel/Dockerfile`, `docker-compose.yml`, `.env.example`, `README.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Colocar o painel Streamlit no `docker-compose.yml`, item que a Squad havia reservado a outro integrante e foi assumido nesta branch.
- **O que foi aproveitado:** Imagem própria do painel com healthcheck; serviço `painel` no perfil `painel`, porta configurável por `PAINEL_PORT` e `data/` montado como somente leitura; passo a passo do README com a geração da Gold pelo job do Dagster (com `--build`) e a subida do painel.
- **Como foi verificado:** Contêiner `healthy` e `/_stcore/health` respondendo 200, isolado e pelo Compose; painel renderizado com `streamlit.testing.v1.AppTest` dentro da imagem, com `data/` somente leitura, mostrando as cinco abas sem exceção; `dbt build` (191 nós) executado com o painel no ar, sem conflito de bloqueio no DuckDB; passo 5 do README executado como documentado, com `RUN_SUCCESS`. A navegação manual no navegador não foi feita.
- **Quem revisou:** Lucas Alves.

### 10/11/2026 - Revisão do PR #15 e ajustes na aba P3

- **Ferramenta:** Claude Code (Anthropic).
- **Onde:** `src/app/dashboard.py` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Revisar a aba "Capitais vs. Interior (P3)" e conferir os números de conciliação registrados na entrada anterior.
- **O que foi aproveitado:** Correção dos salários e denominadores da entrada anterior, que tinham sido obtidos de uma base sem os 10 salários de admissão acima de R$ 100 mil presentes na amostra; com um ano filtrado, a série deixa de repetir a linha anual como `Total` e o título passa a indicar o ano; com uma UF filtrada, o resumo por UF deixa de exibir como "Centro-Oeste" uma linha que contém só a UF filtrada.
- **Como foi verificado:** Série anual e `Total` da P3 conferidos célula a célula contra `src.analise.consultar_indicadores` sobre `gold.fct_movimentacao` de `data/metra_analitico.duckdb` (0 divergências); aba P3 renderizada com `streamlit.testing.v1.AppTest` na imagem do painel, sem exceção, nos recortes padrão, DF, GO, ano 2024 e ocupação "professor"; 41 testes de `tests/` e `mkdocs build --strict`.
- **Quem revisou:** Lucas Alves.

### 10/11/2026 - Série anual da P3 no painel Streamlit, atualização da documentação de consumo e Diários 10 e 11

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `src/app/dashboard.py`, `docs/arquitetura.md`, `docs/consumo-e-governanca.md`, `docs/camada-analitica-dbt.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Ajustar a aba "Capitais vs. Interior (P3)" em `src/app/dashboard.py` para exibir o recorte anual de 2023 a 2026 e o consolidado (`Total`) de saldo e salário médio de admissão (`capital × interior`), as diferenças (`capital − interior`) e os denominadores (`n_capital` e `n_interior`), conciliando com `python3 -m src.analise`; e atualizar as páginas de documentação que ainda tratavam o painel Streamlit, a Gold ou o proxy de turnover como pendentes, preservando como pendentes para a E4 a base legal da LGPD, o controle de acesso além de `read_only` e o ETL reverso.
- **O que foi aproveitado:** Inclusão da tabela anual (2023–2026 e `Total`) e dos gráficos anuais de salário médio e saldo líquido na função `render_p3_capitais_interior`, além da coluna de diferença de saldo no resumo por UF e dos denominadores `n_capital`/`n_interior` nos cartões e na tabela; atualização do diagrama e da seção E4 em `docs/arquitetura.md`, do fluxo em `docs/camada-analitica-dbt.md` e das tabelas de catálogo, correspondência das perguntas (proxy de fluxos pareados da ADR 0007 para P4), linhagem, minimização e checklist em `docs/consumo-e-governanca.md`.
- **Como foi verificado:** Confrontação exata de todas as células da série anual da P3 (2023 a 2026 e `Total`) entre `_gerar_sql_p3` / `dashboard.py` e `src.analise.consultar_indicadores` sobre a mesma base (`data/metra_analitico.duckdb`, 49.178 movimentações: saldos `+128/+280/-152`, `+223/+321/-98`, `+127/+270/-143`, `+50/+73/-23` e `+528/+944/-416`; salários `R$ 1.973,20 / R$ 1.975,08 / R$ -1,89`, `R$ 2.449,45 / R$ 2.079,75 / R$ 369,70`, `R$ 2.300,69 / R$ 2.332,85 / R$ -32,16`, `R$ 2.867,75 / R$ 2.231,13 / R$ 636,62` e `R$ 2.268,97 / R$ 2.138,23 / R$ 130,73`; `n_capital = 10.514` e `n_interior = 14.491`); execução da suíte de 41 testes automatizados do repositório (`tests/`), `python -m mkdocs build --strict` e `git diff --check`.
- **Quem revisou:** Yan Matheus.

### 14/11/2026 - Matriz de rotatividade, disparidades salariais e testes do dashboard (E4)

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `src/app/dashboard.py` e `tests/test_dashboard.py`.
- **O que foi pedido:** Apoio na implementação das visões P4 e P5 na branch `feat/e4-ajustes`, mantendo o escopo das cinco perguntas de gestão, e acrescentar testes de interface para P1, P2 e P3.
- **O que foi aproveitado:** Matriz de índice de fluxos pareados × salário médio com quadrantes definidos pelas medianas, tooltips, destaque da seção CNAE selecionada e classificação na tabela; gráfico de hiato salarial em relação à média ponderada do recorte, diferença salarial em reais e saldo líquido na P5; tratamento de dados ausentes; testes de ranking, sazonalidade, recortes geográficos, quadrantes, médias ponderadas e preservação dos filtros.
- **Como foi verificado:** Os 11 testes de `tests/test_dashboard.py` passaram, incluindo a renderização das cinco visões com `streamlit.testing.v1.AppTest`. Os 14 testes existentes de busca e Text-to-SQL também passaram, incluindo comparação das consultas P1–P5 com as análises oficiais do dbt. `git diff --check` sem erros. A inspeção manual no navegador e a suíte completa não foram executadas nessa etapa.
- **Quem revisou:** Tiago Antunes.

### 16/11/2026 - Correções da revisão do painel executivo (E4)

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `src/app/dashboard.py`, `src/app/text_to_sql.py`, `tests/test_dashboard.py` e este registro.
- **O que foi pedido:** Identificar os erros nos KPIs do topo que ignoravam a ocupação selecionada, registrar o uso de IA que havia esquecido, centralizar a lista de seções CNAE aceitas, adequar a pergunta da P1 à UF ativa e esclarecer a diferença entre o destaque setorial da P4 e o filtro dos KPIs.
- **O que foi aproveitado:** Reutilização dos códigos CBO resolvidos para a P3 e da agregação `_cte_base_setor_mensal` nos KPIs; leitura de `gold.fct_movimentacao` quando há ocupação e manutenção de `gold.fct_setor_mensal` sem esse filtro; inclusão dos CBOs na chave do cache; constante única `SECOES_CNAE_VALIDAS` para A–U; pergunta da P1 refletindo UF e período; aviso na P4 de que os KPIs do topo consideram apenas a seção selecionada; três testes adicionais para a integração do painel e os KPIs com filtros combinados, cache, recorte vazio e ausência de salário válido.
- **Como foi verificado:** Execução de `python -m unittest discover -s tests -p 'test_*.py' -v`, com os 55 testes aprovados, incluindo os 14 do dashboard com DuckDB em memória e `AppTest`, além de builds reais do dbt em bases temporárias. A classificação da pergunta da P1 foi conferida nas quatro UFs, com e sem ano explícito. `git diff --check` sem erros. A inspeção manual no navegador e a conferência na Gold de produção não foram realizadas.
- **Quem revisou:** Tiago Antunes.

### 16/11/2026 - Fluxo completo reproduzível do zero (E4)

- **Ferramenta:** Claude Code (Anthropic).
- **Onde:** `dagster_metra/assets.py`, `dagster_metra/definitions.py`, `src/qualidade/verificar_fluxo.py`, `scripts/metra-do-zero.sh`, `docker-compose.yml`, `tests/test_orquestracao.py`, `tests/test_verificar_fluxo.py`, `README.md` e `docs/orquestracao.md`.
- **O que foi pedido:** Garantir que um único fluxo reproduzível rode tudo do zero (Bronze → OLTP → Parquet/Delta → dbt Silver/Gold → painel), deixando os testes automatizados da Gold para Davi.
- **O que foi aproveitado:** Asset `materializar_delta` no job `pipeline_metra`, que antes só gerava a Delta pela linha de comando; verificador que concilia contagem e saldo das seis camadas e confere as tabelas Gold do painel; serviços `pipeline` e `painel-completo` no perfil `completo`, com o painel dependendo obrigatoriamente do sucesso do pipeline; script que apaga volumes e artefatos gerados antes de executar o fluxo. Na primeira versão, o painel dependia do pipeline com `required: false` e subia mesmo após uma falha; a revisão trocou isso por um serviço separado.
- **Como foi verificado:** Fluxo executado do zero em um projeto Compose isolado (`COMPOSE_PROJECT_NAME=metra_zero`, volumes novos): `PASS=191` no dbt, seis camadas com 49.178 movimentações e saldo +1.472 e painel `healthy` com `/_stcore/health` 200; histórico SCD recriado com uma versão vigente por ocupação; com o PostgreSQL inacessível, o job falhou após três novas tentativas e saiu com código 1; com o pipeline forçado a falhar, o script saiu com erro e o painel não foi iniciado; o perfil `painel` continuou subindo sozinho sobre a Gold existente; 60 testes de `tests/` aprovados. A execução num clone novo, sem imagens em cache, não foi medida.
- **Quem revisou:** Lucas Alves.

### 17/11/2026 - Testes de integração da Gold real e CI do fluxo completo

- **Ferramenta:** Codex (OpenAI).
- **Onde:** `tests/test_gold_integracao.py`, `.github/workflows/testes-integracao.yml`, `README.md` e `docs/camada-analitica-dbt.md`.
- **O que foi pedido:** Implementar os testes sobre `data/metra_analitico.duckdb`, conciliando os três agregados com a fato, a fato com o Postgres por competência e UF, as respostas P1–P5 com as análises dbt e as invariantes de município sentinela, salário médio e continuidade mensal, além de adicionar CI que execute o fluxo do zero antes dos testes e documentar a execução.
- **O que foi aproveitado:** Classe de 12 testes que abre o DuckDB somente para leitura e pula apenas se o arquivo não existir; comparação por todas as dimensões dos agregados; conciliação com o OLTP usando conexão somente para leitura e variáveis `PG*`; respostas do assistente usado pelo painel comparadas aos SQLs canônicos de `analyses/`; recomposição sem `9999999`, médias e calendário conferidos. Workflow em push, pull request e execução manual com `metra-do-zero.sh --sim`, exigência do banco gerado, suíte completa no Dagster, logs de falha e limpeza dos serviços. Documentação dos comandos, pré-requisitos e limites dessas verificações.
- **Como foi verificado:** Os 12 testes de integração passaram sobre os bancos reais existentes; a suíte completa executou 72 testes em 241,641 segundos na imagem Python 3.12 do Dagster, sem falhas. A imagem foi reconstruída porque a versão local anterior não incluía NumPy, necessário ao assistente. O comportamento de pular sem DuckDB foi conferido, assim como a sintaxe YAML do workflow e `git diff --check`. A documentação passou em `mkdocs build --strict` na imagem Docker de docs, com saída temporária no contêiner. A execução local sem `PGHOST` evidenciou a tentativa de conexão por socket, e os comandos documentados usam as variáveis fornecidas pelo Compose.
- **Quem revisou:** Davi Camilo

### 22/11/2026 - Auditoria das entregas contra o plano de ensino e planejamento da E4

- **Ferramenta:** Claude Code (Anthropic).
- **Onde:** `PLANEJAMENTO-E4.md` (não versionado na criação) e mensagem de pendências enviada ao grupo.
- **O que foi pedido:** Ler o plano de ensino publicado (projeto, E1–E4, avaliação, guia de ADR, cronograma, uso de IA, seminários e materiais), comparar com a `main` do METRA, listar o que falta para a nota máxima, incluindo o ponto extra pedido pela professora (JSON versionado, dashboard no GitHub Pages e agente com barra de pesquisa), e montar um planejamento de execução.
- **O que foi aproveitado:** Checklist de E3 e E4 com o estado de cada item, divisão do trabalho em nove frentes com critérios de aceite, dependências e cronograma até 24/11, e o texto da mensagem ao grupo. A auditoria apontou como pendentes, na `main` em `bb7e82e`, a camada semântica versionada, o ETL reverso, o controle de acesso por linha ou coluna, a análise de LGPD, o catálogo e linhagem completos, o ADR de disponibilização, os diários das semanas 12 a 16 e o ponto extra.
- **Como foi verificado:** Cada pendência foi conferida por busca no código e nos documentos da `main` (`git grep`, leitura de `docs/consumo-e-governanca.md`, `dagster_metra/` e `dbt_metra/`). O plano de ensino foi lido tanto na cópia local do repositório do site quanto nas páginas publicadas. Não foi encontrada no plano de ensino uma etapa formal de ponto extra; esse item vem da orientação dada em sala.
- **Quem revisou:** Euller Júlio.

### 22/11/2026 - Camada semântica única de métricas (E4, frente F1)

- **Ferramenta:** Claude Code (Anthropic).
- **Onde:** `dbt_metra/models/semantic/` (`metricas.yml`, `metricflow_time_spine.sql`, `_time_spine.yml`), `dbt_metra/macros/metricas.sql`, `dbt_metra/macros/metricas_movimentacao.sql`, `dbt_metra/analyses/p1`, `p3`, `p4` e `p5`, `src/metricas/camada_semantica.py`, `src/app/dashboard.py`, `src/app/text_to_sql.py`, `src/app/busca_cbo.py`, `src/app/avaliar_busca_e_text2sql.py`, `docker/painel/Dockerfile`, `docker-compose.yml`, `tests/test_camada_semantica.py`, `tests/test_dbt_quality.py`, `tests/test_gold_integracao.py`, `README.md`, `docs/consumo-e-governanca.md`, `docs/camada-analitica-dbt.md` e este registro.
- **O que foi pedido:** Planejar e implementar a camada semântica exigida pela E4, com cada métrica definida uma única vez e consumida por dbt, painel, assistente Text-to-SQL e, depois, pelo ETL reverso e pelo JSON do GitHub Pages, sem mudar nenhum número publicado.
- **O que foi aproveitado:** O plano, o código, os testes e a documentação foram gerados pela IA, a partir da abordagem escolhida pelo usuário entre três opções (especificação de métricas do dbt com compilador Python, MetricFlow completo ou YAML próprio):
  - **Definição:** `semantic_model` sobre `gold.fct_movimentacao` com cinco medidas aditivas e sete métricas (simples, razão e derivada), validadas pelo próprio dbt.
  - **Macro dbt:** `metrica()` lê `graph.semantic_models` e `graph.metrics` e gera o SQL dos marts e das análises.
  - **Compilador Python:** gera o mesmo SQL para o painel, a busca CBO e o assistente, com filtros em lista branca e a função `consultar()` para as frentes F2 e F6.
  - **Testes:** guarda que falha se uma fórmula de métrica for reescrita à mão.
  - **Textos de auditoria:** passaram a ser gerados a partir da definição; o texto anterior da consulta por CBO descrevia o salário médio de forma incorreta.
- **Problemas encontrados na execução e como foram resolvidos:**
  - O validador de segurança do Text-to-SQL leu o `from` de `is not distinct from` como se fosse uma tabela. Em vez de afrouxar o validador, a camada ganhou o parâmetro `janela`, e a P5 manteve a estrutura original com `window`.
  - A consolidação da P5 em DuckDB somava salários em `double` e divergia na 9ª casa decimal. A soma passou a ser feita em `DECIMAL`, e o valor novo foi conferido contra a soma exata da Gold.
  - O carregador das análises usado nos testes resolvia só `ref()` e passou a renderizar o Jinja completo.
- **Como foi verificado:**
  - **Lake sintético com 20 mil eventos, `dbt build` da `main` e da branch:** os três marts deram linhas e tipos idênticos, e as cinco análises deram os mesmos valores e a mesma ordem de colunas.
  - **Geradores antigo e novo do Text-to-SQL:** 132 consultas com resultados iguais, todas aprovadas pelo validador.
  - **Busca CBO, KPIs e consolidação da P5:** 28 comparações equivalentes.
  - **`metra-do-zero.sh` com a amostra real:** seis camadas conciliadas, 49.178 movimentações, saldo +1.472, painel `healthy`. Foi preciso usar `POSTGRES_PORT=55432` porque a porta 5432 da máquina estava ocupada.
  - **Suíte completa na imagem do Dagster, com o comando do CI:** 87 testes aprovados e nenhum pulado. Entram aí a igualdade entre o SQL do macro dbt e o do compilador Python, a mesma métrica com o mesmo valor em eventos e marts na Gold real, e os KPIs do painel conferidos com a camada.
  - **Documentação:** passou em `mkdocs build --strict` na imagem Docker de docs, com saída temporária no contêiner.
  - **Não executados nesta etapa:** inspeção manual do painel no navegador e o workflow do GitHub Actions.
- **Quem revisou:** Euller Júlio.

### 23/11/2026 - Controle de acesso: views de consumo e base isolada (E4)

- **Ferramenta:** Claude Code (Anthropic).
- **Onde:** `dbt_metra/macros/consumo.sql`, `dbt_metra/models/consumo/`, `dbt_metra/tests/assert_consumo_publica_exatamente_os_grupos_liberados.sql`, `dbt_metra/dbt_project.yml`, `src/acesso/`, `dagster_metra/assets.py`, `dagster_metra/definitions.py`, `docker-compose.yml`, `tests/test_controle_acesso.py`, `tests/test_orquestracao.py`, `README.md`, `docs/consumo-e-governanca.md` e `docs/orquestracao.md`.
- **O que foi pedido:** Implementar o controle de acesso além de `read_only`, com views de consumo agregadas, supressão de grupos com menos de 5 e demonstração de acesso permitido e negado ao detalhe, seguindo o contrato das views definido por Tiago no PR #20 (ETL reverso).
- **O que foi aproveitado:** Views `consumo.setor_mensal`, `consumo.geografia_mensal`, `consumo.perfil_mensal` (um eixo demográfico por vez) e `consumo.calendario`, com a macro `publicar_grupos` recompondo as medidas pela camada semântica e aplicando a supressão; contratos dbt de colunas, tipos, limite e supressão salarial e teste singular contra a Gold; base `data/metra_consumo.duckdb` publicada pelo asset `base_consumo`, aberta pelo consumidor somente para leitura, sem acesso externo e com a configuração travada; demonstração com resultado esperado por tentativa, executada ao fim do fluxo completo. Duas correções durante a revisão: a demonstração imprimia um registro individual do analista e passou a usar uma contagem; `metra_not_empty` nas views quebrava as fixtures pequenas e foi removido, pois publicar nada é o resultado correto quando tudo é suprimido.
- **Como foi verificado:** O exportador do PR #20, executado a partir da branch de Tiago, validou as quatro views e gerou o JSON (1.681 setores, 259 geografias, 11.326 perfis e 37 competências); removida a supressão da macro, três testes dbt falharam (739 grupos pequenos em setores e 29.775 em perfis); fluxo do zero em projeto Compose isolado com `PASS=233` no dbt, camadas conciliadas, nove tentativas da demonstração conforme o esperado e painel `healthy`; 96 testes de `tests/` e `mkdocs build --strict`. A análise de ataques por diferença entre recortes e a validação do limiar ficam com a frente de LGPD.
- **Quem revisou:** Lucas Alves.

### 23/11/2026 - ETL reverso para JSON público (E4, frente do Tiago)

- **Ferramenta:** Antigravity.
- **Onde:** `src/consumo/`, assets e jobs do Dagster, Compose, CI, consumidor JavaScript no MkDocs e testes de exportação/consumo.
- **O que foi pedido:** Implementar o plano de ETL reverso com métricas da camada semântica, chave idempotente, retry, publicação manual por PR e uma página mínima que lê o JSON. 
- **O que foi aproveitado:** Exportador que lê somente `consumo.*` em transação de leitura, valida o contrato e recompõe métricas pelo compilador semântico; arquivo determinístico substituído atomicamente sob lock; asset no pipeline mensal e job isolado; metadados com hash e cobertura; montagem do destino público no Compose; página sem backend, chaves ou dependências novas; contrato de integração e procedimento de revisão/publicação.
- **Como foi verificado:** Testes com DuckDB temporário para conciliação, limites de supressão, calendário, chaves, idempotência e correção histórica. Grafo e jobs validados; a suíte Python executou 82 testes sem falhas, com uma classe de integração pulada por ausência do banco real. 

- **Quem revisou:** Tiago Antunes

### 23/11/2026 - Governança LGPD: dados nomeados, base legal, retenção, ataques por diferença e script de descarte (E4)

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `src/lgpd/__init__.py`, `src/lgpd/descarte.py`, `tests/test_lgpd_descarte.py`, `docs/adr/evidencias/0008-lgpd-descarte.json`, `docs/consumo-e-governanca.md`, `README.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Resolver a pendência da frente 4 de LGPD da E4: nomear explicitamente os dados tratados (quase-identificadores e dado pessoal sensível), a base legal na Lei nº 13.709/2018 (LGPD), o prazo de retenção e implementar e executar um script de descarte com verificação pós-descarte e auditoria quantitativa do limiar de pequenos grupos ($k \ge 5$) e dos ataques por diferença entre recortes.
- **O que foi aproveitado:** Inventário estruturado `ENQUADRAMENTO_LGPD` nomeando os 15 quase-identificadores (art. 5º, I) e `raca_cor` como dado pessoal sensível (art. 5º, II), a base legal de estudo por órgão de pesquisa sobre dados públicos oficiais do MTE (art. 7º, IV e § 3º e art. 11, II, alínea "c") com ressalva institucional e o prazo de retenção de até 30 dias após o encerramento oficial do semestre 2026/2 (`31/12/2026`); função `auditar_pequenos_grupos_e_diferenca` que quantifica na Gold real as combinações únicas ($49.091$ de $49.134$ combinações distintas com $k = 1$), os grupos omitidos pelas views `consumo.*` ($739$ em `setor_mensal` e $29.775$ em `perfil_mensal`) e as partições suscetíveis a ataque por diferença quando exatamente 1 grupo é omitido ($1$ de $148$ em `setor_mensal` e $1.864$ em `perfil_mensal`); rotina `executar_descarte` com modos `--simular`, `--executar` e `--demonstrar-descarte`, cálculo de SHA-256 pré-descarte e verificação de zero arquivos residuais de microdados; evidência JSON e suíte de 3 testes unitários.
- **Como foi verificado:** Execução de `python -m src.lgpd.descarte --demonstrar-descarte --saida docs/adr/evidencias/0008-lgpd-descarte.json` sobre `data/metra_analitico.duckdb` (`49.178` movimentações) com remoção física verificada de 5 categorias de artefatos de microdados (7 arquivos, `1.646.297` bytes liberados, `microdados_individuais_residuais = 0` e `verificacao_pos_descarte_ok = true`), preservando a base agregada `metra_consumo.duckdb` ($k \ge 5$, sem schemas `gold` ou `silver`); aprovação dos 3 testes de `tests/test_lgpd_descarte.py` e de `tests/test_camada_semantica.py`; `python -m mkdocs build --strict` e `git diff --check` sem erros.
- **Quem revisou:** Yan Matheus.

### 23/11/2026 - Catálogo de dados (`dbt docs` no GitHub Pages) e linhagem até o painel e o ETL reverso (E4)

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `dbt_metra/models/consumo/_consumo__models.yml`, `dbt_metra/models/consumo/_exposures.yml`, `src/catalogo/__init__.py`, `src/catalogo/gerar_dbt_docs.py`, `.github/workflows/deploy-docs.yml`, `.gitignore`, `docs/assets/dbt-docs/linhagem.json`, `tests/test_catalogo_linhagem.py`, `docs/consumo-e-governanca.md`, `README.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Publicar o `dbt docs` no GitHub Pages e documentar e testar a linhagem completa da fonte até o painel Streamlit e o ETL reverso (frente 5 da E4).
- **O que foi aproveitado:** Preenchimento das descrições de todas as colunas nas quatro views públicas em `_consumo__models.yml`; criação das quatro *exposures* do dbt em `_exposures.yml` (`painel_streamlit`, `assistente_text_to_sql_e_busca_cbo`, `base_consumo_isolada` e `etl_reverso_json_publico`) conectadas aos modelos da Gold, às views `consumo.*` e às métricas da camada semântica; módulo `src/catalogo/gerar_dbt_docs.py` que materializa todos os schemas em DuckDB temporário, executa `dbt docs generate --static` para produzir `docs/assets/dbt-docs/index.html` com tipos físicos reais no `catalog.json` e exporta o manifesto versionado `docs/assets/dbt-docs/linhagem.json`; etapa de geração automática do `dbt docs` no workflow `.github/workflows/deploy-docs.yml` antes do `mkdocs gh-deploy`; diagrama Mermaid de 8 camadas e matriz de linhagem em `docs/consumo-e-governanca.md`; e suíte `tests/test_catalogo_linhagem.py`.
- **Como foi verificado:** Execução de `python -m src.catalogo.gerar_dbt_docs` (5 fontes, 20 modelos/snapshots, 7 métricas semânticas, 5 análises, 4 exposures e 210 testes declarativos dbt compilados em `docs/assets/dbt-docs/index.html` e `linhagem.json`); aprovação dos 3 testes de `tests/test_catalogo_linhagem.py`, garantindo que 100% das colunas de `silver`, `gold` e `consumo` possuem descrição e tipo físico no catálogo e que as exposures conectam a Gold e as views de consumo ao painel e ao ETL reverso; validação de `tests/test_orquestracao.py` (confirmando compatibilidade do manifesto com o Dagster), `python -m mkdocs build --strict` e `git diff --check`.
- **Quem revisou:** Yan Matheus.

### 23/11/2026 - Painel público com agente no GitHub Pages, UI/UX do Streamlit, ADR-0008 e revisão dos ADRs (E4)

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `docs/javascripts/metra-agente.js`, `docs/javascripts/metra-painel.js`, `docs/stylesheets/metra-painel.css`, `docs/consumo-json.md`, `docs/index.md`, `docs/consumo-e-governanca.md`, `mkdocs.yml`, `.github/workflows/testes-integracao.yml`, `tests/test_agente_pages_js.cjs`, `src/app/dashboard.py`, `src/consumo/avaliar_disponibilizacao.py`, `docs/adr/evidencias/0008-disponibilizacao.json`, `docs/adr/0008-disponibilizacao-camada-semantica-e-json-pages.md`, `docs/adr/0001-modelagem-sistema-origem.md` a `docs/adr/0007-busca-semantica-e-consumo.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Implementar o painel público com agente analítico em JavaScript no GitHub Pages sobre o JSON publicado pelo ETL reverso (`docs/assets/dados/metra.json`), melhorar a UI/UX do painel Streamlit removendo padrões visuais genéricos de IA, redigir o ADR-0008 (disponibilização) com medição comparativa e revisar os ADRs 0001 a 0007 pelo checklist oficial (frentes 6 e 7 da E4).
- **O que foi aproveitado:** Motor determinístico em JavaScript (`metra-agente.js`) portando normalização por palavra inteira, *guardrails* de segurança/LGPD (com aviso sobre omissão de CBO no snapshot público e sugestão clicável por seção CNAE), agregação com médias ponderadas por `qtd_salarios_admissao` e cálculo de P1 a P5 com aritmética segura de competências `YYYY-MM`; painel visual editorial com gráficos SVG nativos, filtros reativos, ordenação P1–P5 com enunciados explícitos das perguntas de gestão em cada aba, remoção do limite de 6 linhas nas tabelas do agente, aviso da amostra reproduzível (`49.178` movimentações) no cabeçalho (`metra-painel.js` e `metra-painel.css`), preservação de `#consumo-json` e destaque como aba principal no topo do `mkdocs.yml`; refinamento editorial do `dashboard.py` (remoção de padrão visual genérico, uso de `st.form` na busca CBO e no Text-to-SQL para envio com Enter, grade 2×4 para exemplos/seletores, ordenação P1–P5 com enunciados visíveis e propagação do filtro de seção ao Text-to-SQL); benchmark reproduzível em `avaliar_disponibilizacao.py` comparando CSV agendado, JSON no GitHub Pages e DuckDB/BI (`paridade_p3_identica = true`); redação completa do ADR-0008 e revisão de título, opção nula, comandos de reprodução, critérios de reversão e seção `Revisão E4 (23/11/2026)` nos ADRs 0001 a 0007.
- **Como foi verificado:** Execução de `node --check docs/javascripts/metra-painel.js`, `node --check docs/javascripts/metra-agente.js` e `node --test tests/test_consumo_js.cjs tests/test_agente_pages_js.cjs` (12/12 aprovados); execução no `.venv` Windows das 7 suítes compatíveis (`test_dashboard`, `test_camada_semantica`, `test_lgpd_descarte`, `test_busca_e_text2sql`, `test_catalogo_linhagem`, `test_verificar_fluxo` e `test_controle_acesso`, 58/58 aprovados sem falhas); geração e auditoria de `docs/adr/evidencias/0008-disponibilizacao.json`; `mkdocs build --strict` aprovado localmente; validação em Python do workflow `.github/workflows/testes-integracao.yml` e links relativos dos ADRs e docs alterados; e `git diff --check` sem apontamentos. (`tests.test_exportar_json` — que usa `os.fchmod` POSIX — e `tests.test_orquestracao` — cujo `DbtCliResource` resolve `dbt` sem `.exe` no Windows — ficam validados no CI em Linux.)
- **Quem revisou:** Arthur Evangelista

### 24/11/2026 - Revisão do PR e ajustes no painel público

- **Ferramenta:** Codex (OpenAI).
- **Onde:** Branch `feat/e4-dashboard-pages-adr0008`, painel e agente JavaScript, testes Node e documentação de consumo.
- **O que foi pedido:** Conferir a implementação do PR, corrigir as inconsistências encontradas, ajustar a sobreposição do valor negativo com o rótulo no gráfico e confirmar se a versão anterior de P2 tratava meses sem grupos publicados como zero.
- **O que foi aproveitado:** P1 passou a mostrar os rankings de admissões e desligamentos. P2 preserva zeros observados e deixa sem valor os meses sem grupos publicados. O agente explica o método de cálculo, recusa seção CNAE em P3 e sinaliza localidades reconhecidas fora da cobertura. Em P5, o gráfico com valores negativos ganhou uma coluna à direita para os valores.
- **Como foi verificado:** A execução do commit com o snapshot versionado confirmou que os 12 meses de 2024 no DF para a seção U entravam como zeros em P2, embora o recorte tivesse zero grupos publicados. Após a correção, os valores ficaram nulos e fora da média sazonal. Passaram 14 casos Node, 12 testes Python da camada semântica, `mkdocs build --strict` e `git diff --check`. O SVG de P5 foi conferido com o snapshot em DOM simulado.
- **Quem revisou:** Davi Camilo

#### Continuação - Documentação de freshness e SLA da publicação (E4)

- **Onde:** `docs/freshness-sla.md`, `README.md` e referências nas páginas de orquestração, camada analítica e consumo.
- **O que foi pedido:** Documentar a meta de publicação da E4, como medir o prazo do mesmo lote e como testar o procedimento.
- **O que foi aproveitado:** Meta proposta de até 24 horas corridas entre a extração Parquet bem-sucedida e a validação do JSON no Pages. O procedimento usa o `run_id` para relacionar os eventos do Dagster e o SHA-256 para conferir os bytes servidos. A documentação distingue o prazo de publicação da última competência observada.
- **Como foi verificado:** O build estrito do MkDocs passou. O comando documentado baixou o snapshot do Pages, confirmou o SHA-256 registrado no Git e imprimiu o horário em UTC. Os commits de integração e deploy registraram um intervalo de 18 h 32min 57s.

#### Continuação - Diários das semanas 12 a 14 e retrospectiva do ciclo de vida

- **Onde:** `docs/diario/semana-12.md`, `docs/diario/semana-13.md`, `docs/diario/semana-14.md` e `docs/diario/retrospectiva.md`.
- **O que foi pedido:** Organizar os diários das últimas semanas a partir do histórico do projeto, seguindo o modelo existente, e redigir uma retrospectiva do ciclo de vida percorrido para o diário de bordo.
- **O que foi aproveitado:** Distribuição das atividades dos commits entre as semanas 12 a 14, com seções de medições, surpresas e decisões. A retrospectiva reúne a evolução da pergunta de gestão, ingestão Bronze e OLTP, armazenamento Parquet/Delta, CDC, modelagem Silver/Gold, camada semântica, consumo e governança, além dos aprendizados e das melhorias identificadas no fechamento.
- **Como foi verificado:** Confrontação dos diários com as datas e o conteúdo dos commits e dos resultados citados com a documentação e as evidências já registradas. Conferência da inclusão da retrospectiva na navegação do diário de bordo. O build `mkdocs build --strict` passou na imagem Docker de documentação, e `git diff --check` passou.

### 25/11/2026 - Agente do Pages pela camada semântica, salário válido e metra.json da base completa (E4)

- **Ferramenta:** Claude Code (Anthropic).
- **Onde:** `dbt_metra/models/semantic/metricas.yml`, `dbt_metra/dbt_project.yml`, `dbt_metra/models/staging/`, `dbt_metra/models/consumo/`, `src/metricas/camada_semantica.py`, `src/consumo/`, `src/analise.py`, `src/acesso/`, `src/lgpd/descarte.py`, `src/catalogo/gerar_dbt_docs.py`, `src/qualidade/comparar_explain.py`, `src/app/banco_analitico.py`, `dagster_metra/assets.py`, `docs/javascripts/`, `docs/assets/dados/metra.json`, os testes correspondentes, `README.md`, `docs/consumo-e-governanca.md`, `docs/consumo-json.md` e `docs/adr/0008-disponibilizacao-camada-semantica-e-json-pages.md`.
- **O que foi pedido:** Atender à devolutiva da apresentação: o agente do Pages não respondia perguntas simples como "qual o maior salário?", e a camada semântica foi considerada fraca. Também foi pedido avaliar se o `metra.json` deveria ter os mais de 14 milhões de registros.
- **O que foi aproveitado:** Vocabulário na camada semântica (sinônimos das métricas e catálogo de dimensões de consulta), publicado no `metra.json` e usado por um planejador no agente (métrica + operação + dimensão + filtros), com as perguntas oficiais P1–P5 e os bloqueios mantidos; tabela da consulta semântica no painel; teto de R$ 150.000 para o salário válido, numa variável do dbt lida também pela camada semântica, pela análise da E1 e pelos gabaritos; perfis de consumo anuais (`consumo.perfil_anual`, contrato JSON v2); `metra.json` gerado da base completa pelo pipeline oficial, sem microdados. Três problemas apareceram durante o trabalho e mudaram o plano: a base completa tem uma admissão de R$ 1 trilhão, que levava médias de seções a milhões e motivou o teto; no grão mensal, o JSON da base completa teria ~43 MB, acima do limite do ADR-0008, o que motivou os perfis anuais; e uma expectativa errada no teste do agente (o mês com mais desligamentos), corrigida ao conferir a conta à mão.
- **Como foi verificado:** Pipeline oficial executado sobre a base completa num projeto Compose isolado, com volumes e pasta de dados próprios: seis camadas com 14.753.112 movimentações e saldo +480.816, `PASS=230` no dbt e demonstração de acesso conforme o esperado; `metra.json` com 6,3 MB (0,6 MB em gzip), cobrindo 99,99% das movimentações e dos salários dos perfis e 100% dos de setores e geografia; evidência nova do ADR-0008 com paridade exata da P3. Na amostra, o fluxo do zero, 119 testes de `tests/`, 22 testes Node (incluindo o banco de perguntas livres) e `mkdocs build --strict`. O agente não usa modelo de linguagem: a taxa de acerto em perguntas que não foram usadas para ajustá-lo não foi medida.
- **Quem revisou:** Lucas Alves.

### 01/12/2026 - Revisão do PR #26, evolução v2 da busca vetorial CBO e unificação da camada semântica (Pages + Streamlit)

- **Ferramenta:** Antigravity (Google DeepMind).
- **Onde:** `src/app/busca_cbo.py`, `src/app/text_to_sql.py`, `src/app/dashboard.py`, `dbt_metra/models/semantic/metricas.yml`, `docs/javascripts/metra-agente.js`, `docs/javascripts/metra-painel.js`, `docs/assets/dados/metra.json` (sincronização exclusiva de metadados `metricas`/`dimensoes`), `tests/test_agente_semantico_js.cjs`, `tests/test_busca_e_text2sql.py`, `tests/test_dashboard.py`, `docs/adr/evidencias/0007-busca-semantica-e-text2sql.json`, `docs/adr/0007-busca-semantica-e-consumo.md`, `docs/consumo-e-governanca.md` e `docs/uso-de-ia.md`.
- **O que foi pedido:** Auditar como Engenheiro de Dados/IA Sênior o PR #26 (`feat/e4-agente-semantico`), corrigir os baixos scores de similaridade na busca semântica CBO (ex.: *"programador"* limitado a `76,9%`) e elevar a cobertura e precisão da camada semântica tanto no agente público do GitHub Pages quanto no assistente Text-to-SQL do painel interno Streamlit.
- **O que foi aproveitado:**
  - **Busca Semântica CBO v2 (`metra-cbo-hybrid-384d-v2`):** ponderação de especificidade (redução de peso para termos estruturais genéricos da CBO), separação de especialidades semânticas de alta resolução (eliminando colisões entre *garçom* × *açougueiro*, *motorista de aplicativo* × TI e *engenheiro de software* × construção civil), *2-probe signed feature hashing* em 308 dimensões e desempate canônico calibrado (~9% de energia), preservando vetores `FLOAT32` 384d normalizados em $L_2$ e paridade exata entre NumPy e DuckDB `array_cosine_similarity`.
  - **Camada Semântica e Agente do Pages:** ampliação sem colisões de `metricas.yml` (`média salarial`, `cresce`/`crescimento`, `demitidas`, `conseguir emprego`, `foram criados`, etc.), correção de 12 lacunas no `metra-agente.js` (plurais de raça/cor, desambiguação *"ensino superior"* vs. seção P Educação, mínimo/máximo, comparações multi-ano `2023 vs 2024` e multi-métrica entre UFs, filtro de capitais nomeadas `is_capital=true`, transparência para consultas por município, prioridade de métricas e resumo da P5 sobre categorias declaradas), além da correção do subtítulo hardcoded (`49.178`) e gráfico SVG em `consulta_semantica` no `metra-painel.js`.
  - **Assistente Text-to-SQL e Streamlit:** unificação com o planejador semântico de `metricas.yml` (`planejar_consulta_semantica` + `_gerar_sql_consulta_semantica` usando exclusivamente `_m()` sem fórmulas duplicadas), correção da extração de ocupação (`_extrair_termo_ocupacao` deixando de buscar palavras como *"paga"* ou *"maior"*), suporte a ranking oficial por ocupação CBO (`is_cadastro_oficial = TRUE`, limiar $\ge 5$), renderização dedicada `render_consulta_semantica` e exibição percentual do score CBO no `dashboard.py`.
- **Como foi verificado:** Reexecução do benchmark oficial `python -m src.app.avaliar_busca_e_text2sql` (sobre `2.388` ocupações da amostra e auditado em `2.487` ocupações da base completa): **Hit@1 = 100,0% (24/24)**, **Hit@5 = 100,0% (24/24)**, **MRR = 1,0000**, `0` consultas copiadas em `SINONIMOS_CBO_OFICIAIS`, `programador = 95,5%`, `motorista de uber = 92,5%`, `garçom = 96,7%`, consultas sem sentido (`xyzqwerty123`, `astronauta espacial`) `< 30%`, `0,000000` de diferença NumPy ↔ DuckDB, `7/7` fidelidade SQL exata e `13/13` guardrails bloqueados. Validação no snapshot de 14,7M registros (`metra.json`) e no DuckDB completo (`data/metra_analitico.duckdb`), `23/23` testes Node (`test_consumo_js`, `test_agente_pages_js`, `test_agente_semantico_js`), `72/72` testes Python nas 9 suítes compatíveis com Windows (`test_dashboard`, `test_camada_semantica`, `test_lgpd_descarte`, `test_busca_e_text2sql`, `test_catalogo_linhagem`, `test_verificar_fluxo`, `test_controle_acesso`, `test_salario_valido`, `test_cdc_replay`), `mkdocs build --strict` e `git diff --check` sem apontamentos. (`test_exportar_json` e `test_orquestracao` seguem validados no CI em Linux.)
- **Quem revisou:** Arthur Evangelista.

### 01/12/2026 - Revisão dos extremos salariais do chat interno (E4)

- **Ferramenta:** Claude Code (Anthropic).
- **Onde:** `src/app/text_to_sql.py`, `src/app/dashboard.py`, `tests/test_busca_e_text2sql.py` e este registro.
- **O que foi pedido:** Revisar os commits de Arthur na branch do PR #26 antes do merge.
- **O que foi aproveitado:** A consulta de extremos e quantis salariais sem agrupamento, e a mediana e o máximo por ocupação no ranking por CBO, não exigiam o mínimo de 5 salários que as consultas agrupadas já exigiam; num recorte com uma só admissão (uma ocupação, UF e ano), MIN, MAX e mediana revelavam o salário daquela pessoa. As duas consultas passam a exigir 5 salários válidos, e as mensagens de resultado vazio explicam a supressão.
- **Como foi verificado:** Na amostra, "qual o maior salário registrado para o CBO 141505 no DF em 2025?" devolvia R$ 3.000,00 de uma única admissão e passou a não devolver linhas; teste novo com um recorte de uma admissão; 127 testes de `tests/`, 23 testes Node e `mkdocs build --strict`. Também conferido que o vocabulário publicado no `metra.json` é idêntico ao de `metricas.yml` e que os dados do arquivo não mudaram. Na revisão do PR contra o plano de ensino, a reprodutibilidade do `metra.json` publicado dependia dos CSVs completos sem a consulta de origem documentada; a consulta foi reconstruída a partir dos próprios arquivos (UFs, período e colunas conferidos) e registrada em `docs/consumo-e-governanca.md`, sem reexecução no BigQuery.
- **Quem revisou:** Lucas Alves.
