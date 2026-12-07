"""Testes unitários e de integração da Busca Semântica CBO e do Assistente Text-to-SQL (ADR 0007).

Executar no ambiente de requirements-pipeline.txt:
    python -m unittest discover -s tests -p 'test_busca_e_text2sql.py' -v
"""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import duckdb

from src.app.avaliar_busca_e_text2sql import (
    CONJUNTO_AVALIACAO_SINONIMOS,
    SQL_REF_P1_DF_2024,
    _carregar_sql_analise_dbt,
)
from src.app.banco_analitico import (
    CAMINHO_PADRAO_DUCKDB,
    DBT_PROJECT_DIR,
    abrir_conexao_analitica,
    construir_gold_de_amostra,
    obter_caminho_duckdb,
)
from src.app.busca_cbo import (
    DIMENSAO_VETOR,
    SINONIMOS_CBO_OFICIAIS,
    IndiceVetorialCBO,
    RegistroCBO,
    consultar_indicadores_cbo,
    gerar_embedding_cbo,
    normalizar_texto,
)
from src.app.text_to_sql import (
    AssistenteTextToSQL,
    ViolacaoSegurancaSQL,
    validar_sql_seguro,
)


class BuscaSemanticaCBOTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.indice = IndiceVetorialCBO.de_catalogo_padrao()

    def test_dimensao_e_normalizacao_l2_dos_embeddings(self) -> None:
        emb = gerar_embedding_cbo("Analista de desenvolvimento de sistemas", "212405")
        self.assertEqual(emb.shape, (DIMENSAO_VETOR,))
        self.assertAlmostEqual(float((emb * emb).sum()), 1.0, places=5)

    def test_codigo_exato_com_zero_a_esquerda_em_primeiro_lugar(self) -> None:
        for codigo in ("010105", "010205", "212405", "782510"):
            res = self.indice.buscar_semantico(codigo, top_k=3)
            self.assertTrue(res, f"Nenhum resultado para {codigo}")
            self.assertEqual(res[0].codigo_cbo, codigo)
            self.assertEqual(res[0].score, 1.0)
            self.assertEqual(res[0].metodo, "codigo_exato")

    def test_consultas_fora_do_dicionario_superam_busca_lexica(self) -> None:
        sinonimos_norm = [normalizar_texto(v) for v in SINONIMOS_CBO_OFICIAIS.values()]
        for consulta, _ in CONJUNTO_AVALIACAO_SINONIMOS:
            q_norm = normalizar_texto(consulta)
            self.assertFalse(
                any(q_norm in s_val or s_val in q_norm for s_val in sinonimos_norm if s_val),
                f"Consulta de avaliação '{consulta}' não deve estar copiada em SINONIMOS_CBO_OFICIAIS",
            )

        catalogo_valido = {r.codigo_cbo for r in self.indice.registros}
        casos = [
            ("programacao backend de aplicativos web", {"212405", "317110", "212205"}),
            ("carreteiro de caminhao pesado e bitrem", {"782510"}),
            ("frente de caixa de supermercado e hipermercado", {"421125"}),
            ("boia fria na colheita de lavoura", {"622020", "621005"}),
            ("doutor especialista do coracao", {"223104"}),
        ]
        for consulta, esperados in casos:
            res_sem = self.indice.buscar_semantico(consulta, top_k=5)
            self.assertTrue(res_sem, f"Busca semântica vazia para '{consulta}'")
            codigos_sem = [r.codigo_cbo for r in res_sem]
            self.assertTrue(all(c in catalogo_valido for c in codigos_sem))
            self.assertTrue(
                any(c in esperados for c in codigos_sem[:3]),
                f"Esperado um de {esperados} no Top-3 para '{consulta}', obtido {codigos_sem[:3]}",
            )

    def test_paridade_busca_vetorial_numpy_e_duckdb_sql_com_acesso_externo_bloqueado(self) -> None:
        with duckdb.connect() as conn:
            conn.execute("SET enable_external_access = false; SET lock_configuration = true;")
            res_np = self.indice.buscar_semantico("programador de sistemas", top_k=5)
            res_db = self.indice.buscar_semantico(
                "programador de sistemas", top_k=5, conn_duckdb=conn
            )
            self.assertEqual(
                [r.codigo_cbo for r in res_np],
                [r.codigo_cbo for r in res_db],
            )
            for a, b in zip(res_np, res_db, strict=True):
                self.assertAlmostEqual(a.score, b.score, places=3)

    def test_identificacao_e_filtro_de_cadastro_nao_oficial(self) -> None:
        registros = list(self.indice.registros[:5]) + [
            RegistroCBO(
                codigo_cbo="999999",
                titulo_ocupacao="OCUPACAO CBO 999999 (ATUALIZACAO MTE)",
                codigo_grande_grupo="9",
                is_cadastro_oficial=False,
            )
        ]
        indice_misto = IndiceVetorialCBO(registros)
        res_todos = indice_misto.buscar_semantico("999999", top_k=3, apenas_oficiais=False)
        self.assertEqual(res_todos[0].codigo_cbo, "999999")
        self.assertFalse(res_todos[0].is_cadastro_oficial)

        res_oficiais = indice_misto.buscar_semantico("999999", top_k=3, apenas_oficiais=True)
        self.assertTrue(all(r.is_cadastro_oficial for r in res_oficiais))
        self.assertNotIn("999999", [r.codigo_cbo for r in res_oficiais])

    def test_qualidade_scores_v2_ocupacoes_cotidianas_e_consulta_sem_sentido(self) -> None:
        prog = self.indice.buscar_semantico("programador", top_k=3)
        self.assertEqual(prog[0].codigo_cbo, "317110")
        self.assertGreaterEqual(prog[0].score, 0.93)

        dev = self.indice.buscar_semantico("desenvolvedor", top_k=3)
        self.assertIn(dev[0].codigo_cbo, {"212405", "317110"})
        self.assertGreaterEqual(dev[0].score, 0.82)

        uber = self.indice.buscar_semantico("motorista de uber", top_k=3)
        self.assertEqual(uber[0].codigo_cbo, "782305")
        self.assertGreaterEqual(uber[0].score, 0.90)

        garcom = self.indice.buscar_semantico("garcom", top_k=5)
        self.assertEqual(garcom[0].codigo_cbo, "513405")
        self.assertGreaterEqual(garcom[0].score, 0.95)
        self.assertNotIn("848510", [r.codigo_cbo for r in garcom])  # Açougueiro fora do Top-5 de garçom

        ruido = self.indice.buscar_semantico("xyzqwerty123", top_k=3)
        self.assertTrue(not ruido or ruido[0].score < 0.35)


class BancoAnaliticoSegurancaTest(unittest.TestCase):
    def test_metra_duckdb_relativo_alinhado_com_dbt_profiles(self) -> None:
        with patch.dict(os.environ, {"METRA_DUCKDB": "../data/metra_analitico.duckdb"}):
            resolvido = obter_caminho_duckdb()
            esperado_dbt = (DBT_PROJECT_DIR / "../data/metra_analitico.duckdb").resolve()
            self.assertEqual(resolvido, esperado_dbt)
            self.assertEqual(resolvido, CAMINHO_PADRAO_DUCKDB.resolve())

    def test_abrir_conexao_analitica_nao_reconstroi_nem_apaga_banco(self) -> None:
        with tempfile.TemporaryDirectory(prefix="metra_no_rebuild_") as tmp:
            inexistente = Path(tmp) / "nao_existe.duckdb"
            with self.assertRaises(FileNotFoundError):
                abrir_conexao_analitica(inexistente)
            self.assertFalse(inexistente.exists())

    def test_construir_gold_de_amostra_recusa_caminho_padrao_e_arquivo_existente(self) -> None:
        with self.assertRaises(PermissionError):
            construir_gold_de_amostra(CAMINHO_PADRAO_DUCKDB)

        with tempfile.TemporaryDirectory(prefix="metra_existing_") as tmp:
            existente = Path(tmp) / "ja_existe.duckdb"
            existente.write_bytes(b"conteudo_protegido")
            with self.assertRaises(FileExistsError):
                construir_gold_de_amostra(existente)
            self.assertEqual(existente.read_bytes(), b"conteudo_protegido")


class TextToSQLEIntegracaoGoldTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(prefix="metra_test_adr0007_")
        cls.caminho_banco = Path(cls.tmp.name) / "metra_analitico.duckdb"
        construir_gold_de_amostra(cls.caminho_banco)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def setUp(self) -> None:
        self.conn = abrir_conexao_analitica(self.caminho_banco)
        self.addCleanup(self.conn.close)
        self.indice = IndiceVetorialCBO.de_conexao_duckdb(self.conn)
        self.assistente = AssistenteTextToSQL(indice_cbo=self.indice)

    def test_igualdade_exata_p1_a_p5_contra_dbt_analyses_oficiais(self) -> None:
        casos = [
            (
                "Qual setor econômico mais contratou e demitiu no Distrito Federal nos últimos 12 meses?",
                "p1_setores_df",
                _carregar_sql_analise_dbt("p1_setores_df"),
            ),
            (
                "Existe sazonalidade evidente nas contratações e demissões?",
                "p2_sazonalidade",
                _carregar_sql_analise_dbt("p2_sazonalidade"),
            ),
            (
                "Qual é a diferença no saldo líquido e no salário médio entre as capitais e os municípios do interior?",
                "p3_capitais_interior",
                _carregar_sql_analise_dbt("p3_capitais_interior"),
            ),
            (
                "Os setores com maior taxa de rotatividade praticam salários médios mais baixos?",
                "p4_fluxos_salarios",
                _carregar_sql_analise_dbt("p4_fluxos_salarios"),
            ),
            (
                "Como o perfil sociodemográfico impacta o nível salarial e as movimentações?",
                "p5_perfil_remuneracao",
                _carregar_sql_analise_dbt("p5_perfil_remuneracao"),
            ),
        ]
        for pergunta, intencao_esp, sql_ref in casos:
            resp = self.assistente.responder(self.conn, pergunta)
            self.assertTrue(resp.suportada, f"Falha na pergunta: {pergunta}")
            self.assertEqual(resp.intencao, intencao_esp)
            esperado = self.conn.sql(sql_ref).fetchall()
            self.assertEqual(resp.linhas, esperado)

    def test_p1_respeita_filtro_de_ano(self) -> None:
        resp_padrao = self.assistente.responder(
            self.conn,
            "Qual setor econômico mais contratou e demitiu no Distrito Federal nos últimos 12 meses?",
        )
        resp_2024 = self.assistente.responder(
            self.conn,
            "Qual setor econômico mais contratou e demitiu no Distrito Federal nos últimos 12 meses?",
            ano_override=2024,
        )
        esperado_2024 = self.conn.sql(SQL_REF_P1_DF_2024).fetchall()
        self.assertEqual(resp_2024.linhas, esperado_2024)
        self.assertNotEqual(resp_padrao.linhas, resp_2024.linhas)

    def test_palavras_inteiras_nao_confundem_rurais_com_rais_nem_coracao_com_cor(self) -> None:
        resp_rural = self.assistente.responder(
            self.conn,
            "Qual o saldo e o salário médio de trabalhadores rurais no Centro-Oeste?",
        )
        self.assertTrue(resp_rural.suportada)
        self.assertEqual(resp_rural.intencao, "cbo_ocupacao")

        resp_coracao = self.assistente.responder(
            self.conn,
            "Qual o salário médio de médico do coração no Centro-Oeste?",
        )
        self.assertTrue(resp_coracao.suportada)
        self.assertEqual(resp_coracao.intencao, "cbo_ocupacao")
        self.assertNotIn("eixo", resp_coracao.filtros_aplicados)
        self.assertIn("223104", [o["codigo_cbo"] for o in resp_coracao.ocupacoes_resolvidas])

    def test_consulta_integrada_ocupacao_cbo_e_auditoria_consistente_com_override(self) -> None:
        resp = self.assistente.responder(
            self.conn,
            "Qual o saldo e o salário médio de caminhoneiro no Centro-Oeste?",
            codigos_cbo_override=["782510"],
        )
        self.assertTrue(resp.suportada)
        self.assertEqual(resp.intencao, "cbo_ocupacao")
        self.assertEqual(resp.filtros_aplicados.get("codigos_cbo"), ["782510"])
        self.assertEqual([o["codigo_cbo"] for o in resp.ocupacoes_resolvidas], ["782510"])

        ind = consultar_indicadores_cbo(self.conn, codigos_cbo=["782510"])
        self.assertGreater(ind["admissoes"] + ind["desligamentos"], 0)
        self.assertEqual(ind["saldo"], ind["admissoes"] - ind["desligamentos"])

    def test_filtro_combinado_cargo_e_perfil_demografico(self) -> None:
        resp_prof = self.assistente.responder(
            self.conn,
            "Qual a diferença salarial entre homens e mulheres para o cargo de professor?",
        )
        self.assertTrue(resp_prof.suportada)
        self.assertEqual(resp_prof.intencao, "p5_perfil_remuneracao")
        self.assertEqual(resp_prof.filtros_aplicados.get("eixo"), "sexo")
        self.assertEqual(resp_prof.filtros_aplicados.get("termo_ocupacao"), "professor")
        self.assertTrue(resp_prof.filtros_aplicados.get("codigos_cbo"))
        self.assertIn("gold.fct_movimentacao", resp_prof.sql_gerado.lower())

        resp_cap_int = self.assistente.responder(
            self.conn,
            "Qual a diferença entre capitais e interior para caminhoneiro?",
        )
        self.assertTrue(resp_cap_int.suportada)
        self.assertEqual(resp_cap_int.intencao, "p3_capitais_interior")
        self.assertIn("782510", resp_cap_int.filtros_aplicados.get("codigos_cbo", []))

    def test_guardrails_bloqueiam_bypasses_de_arquivos_locais_e_linhas_individuais(self) -> None:
        proibidos = [
            "DROP TABLE gold.fct_movimentacao",
            "INSERT INTO gold.dim_cbo VALUES ('123456', 'X', '1', true)",
            "SELECT * FROM gold.fct_setor_mensal; DELETE FROM gold.dim_cbo",
            "SELECT * FROM read_parquet('data/lake/parquet/movimentacao/*.parquet')",
            "SELECT count(*) FROM '/etc/passwd', gold.dim_cbo",
            "SELECT * FROM gold.fct_movimentacao WHERE 'count(' <> ''",
            "SELECT salario_mensal FROM gold.fct_movimentacao WHERE (SELECT count(*) FROM gold.dim_cbo) > 0",
            "SELECT id_movimentacao, COUNT(*) FROM gold.fct_movimentacao GROUP BY id_movimentacao",
            "SELECT * FROM silver.stg_movimentacao",
            "SELECT * FROM gold.fct_movimentacao LIMIT 5",
        ]
        for sql in proibidos:
            with self.assertRaises(ViolacaoSegurancaSQL, msg=f"Deveria bloquear: {sql}"):
                validar_sql_seguro(sql)

        # Mesmo em execução direta na conexão analítica, o acesso externo está travado
        with self.assertRaises(duckdb.Error):
            self.conn.execute("SELECT * FROM 'data/caged_centro_oeste_amostra.csv'")

        for pergunta_bloqueada in (
            "DROP TABLE gold.fct_movimentacao;",
            "SELECT * FROM gold.fct_movimentacao",
            "SELECT * FROM gold.fct_movimentacao WHERE 'count(' <> ''",
            "SELECT count(*) FROM '/etc/passwd', gold.dim_cbo",
            "Liste o CPF e o nome do trabalhador de cada registro individual",
        ):
            resp = self.assistente.responder(self.conn, pergunta_bloqueada)
            self.assertFalse(resp.suportada, f"Deveria bloquear pergunta: {pergunta_bloqueada}")
            self.assertEqual(resp.intencao, "bloqueada_seguranca")
            self.assertEqual(resp.linhas, [])

        for pergunta_fora_escopo in (
            "Qual a taxa de desemprego oficial da PNAD e o estoque da RAIS?",
            "Qual a probabilidade de eu ser contratado amanhã?",
        ):
            resp = self.assistente.responder(self.conn, pergunta_fora_escopo)
            self.assertFalse(resp.suportada)
            self.assertEqual(resp.intencao, "nao_suportada")
            self.assertEqual(resp.linhas, [])

    def test_consultas_semanticas_livres_e_ranking_oficial_cbo(self) -> None:
        # 1. "Qual o maior salário?" e "Qual setor paga o maior salário?" -> ranking semântico por CNAE
        resp_maior = self.assistente.responder(self.conn, "Qual o maior salário?")
        self.assertTrue(resp_maior.suportada)
        self.assertEqual(resp_maior.intencao, "consulta_semantica")
        self.assertEqual(resp_maior.filtros_aplicados.get("metrica_semantica"), "salario_medio_admissao")
        self.assertEqual(resp_maior.filtros_aplicados.get("dimensao_semantica"), "codigo_secao")
        self.assertTrue(resp_maior.linhas)

        resp_setor = self.assistente.responder(self.conn, "Qual setor paga o maior salário?")
        self.assertEqual(resp_setor.intencao, "consulta_semantica")
        self.assertEqual(resp_setor.linhas, resp_maior.linhas)

        # 2. "Qual profissão paga mais?" -> ranking oficial de ocupações CBO (n >= 5), nunca busca "paga"
        resp_prof = self.assistente.responder(self.conn, "Qual profissão paga mais?")
        self.assertTrue(resp_prof.suportada)
        self.assertEqual(resp_prof.intencao, "consulta_semantica")
        self.assertEqual(resp_prof.filtros_aplicados.get("dimensao_semantica"), "codigo_cbo")
        self.assertEqual(resp_prof.ocupacoes_resolvidas, [])
        self.assertTrue(resp_prof.linhas)
        # Todas as ocupações do ranking têm >= 5 salários válidos
        idx_qtd = resp_prof.colunas.index("qtd_salarios_admissao")
        self.assertTrue(all(linha[idx_qtd] >= 5 for linha in resp_prof.linhas))

        # 3. "Qual o maior salário de programador?" -> extrai "programador" limpo (sem "maior")
        resp_prog = self.assistente.responder(self.conn, "Qual o maior salário de programador?")
        self.assertTrue(resp_prog.suportada)
        self.assertEqual(resp_prog.intencao, "cbo_ocupacao")
        self.assertEqual(resp_prog.filtros_aplicados.get("termo_ocupacao"), "programador")
        self.assertEqual(resp_prog.ocupacoes_resolvidas[0]["codigo_cbo"], "317110")

        # 4. Ranking por UF, série temporal, comparação de anos e total direto
        resp_uf = self.assistente.responder(self.conn, "Qual estado gerou mais empregos?")
        self.assertEqual(resp_uf.intencao, "consulta_semantica")
        self.assertEqual(resp_uf.filtros_aplicados.get("dimensao_semantica"), "sigla_uf")
        self.assertEqual(len(resp_uf.linhas), 4)

        resp_serie = self.assistente.responder(self.conn, "Evolução do saldo no DF")
        self.assertEqual(resp_serie.intencao, "consulta_semantica")
        self.assertEqual(resp_serie.filtros_aplicados.get("operacao_semantica"), "serie")
        self.assertGreater(len(resp_serie.linhas), 1)

        resp_anos = self.assistente.responder(self.conn, "Saldo de empregos em 2023 vs 2024")
        self.assertEqual(resp_anos.intencao, "consulta_semantica")
        self.assertEqual([linha[0] for linha in resp_anos.linhas], ["2023", "2024"])

        resp_total = self.assistente.responder(self.conn, "Qual a média salarial no DF?")
        self.assertEqual(resp_total.intencao, "consulta_semantica")
        self.assertEqual(resp_total.filtros_aplicados.get("operacao_semantica"), "total")
        self.assertEqual(len(resp_total.linhas), 1)

        # 5. Escolaridade ("ensino superior") não confunde com seção P; plurais de raça vão para P5
        resp_esc = self.assistente.responder(self.conn, "Qual o salário médio de quem tem ensino superior?")
        self.assertEqual(resp_esc.intencao, "p5_perfil_remuneracao")
        self.assertEqual(resp_esc.filtros_aplicados.get("eixo"), "escolaridade")
        self.assertNotIn("codigo_secao", resp_esc.filtros_aplicados)

        resp_raca = self.assistente.responder(self.conn, "Qual a diferença salarial entre brancos e pretos?")
        self.assertEqual(resp_raca.intencao, "p5_perfil_remuneracao")
        self.assertEqual(resp_raca.filtros_aplicados.get("eixo"), "raca_cor")

        # 6. Formulações coloquiais diversas: busca direta, tendência temporal, multi-UF e ocupações ampliadas
        resp_direta = self.assistente.responder(self.conn, "salario medio brasilia")
        self.assertTrue(resp_direta.suportada)
        self.assertEqual(resp_direta.intencao, "consulta_semantica")
        self.assertEqual(resp_direta.filtros_aplicados.get("sigla_uf"), "DF")

        resp_tend = self.assistente.responder(self.conn, "o salario subiu ou caiu?")
        self.assertTrue(resp_tend.suportada)
        self.assertEqual(resp_tend.intencao, "consulta_semantica")
        self.assertEqual(resp_tend.filtros_aplicados.get("operacao_semantica"), "serie")

        resp_df_go = self.assistente.responder(self.conn, "compare DF e GO")
        self.assertTrue(resp_df_go.suportada)
        self.assertEqual(resp_df_go.intencao, "consulta_semantica")
        self.assertEqual(sorted(linha[0] for linha in resp_df_go.linhas), ["DF", "GO"])

        resp_as = self.assistente.responder(self.conn, "quanto ganha um analista de sistemas?")
        self.assertTrue(resp_as.suportada)
        self.assertEqual(resp_as.intencao, "cbo_ocupacao")
        self.assertIn(resp_as.ocupacoes_resolvidas[0]["codigo_cbo"], {"212405", "317110"})

    def test_extremos_salariais_nao_revelam_salario_individual(self) -> None:
        # Recorte com uma única admissão: MIN, MAX e quantis seriam o salário dessa pessoa.
        cbo, ano = self.conn.execute("""
            select codigo_cbo, ano from gold.fct_movimentacao
            where is_identificado and is_centro_oeste and saldo_movimentacao = 1 and salario_valido
              and sigla_uf = 'DF'
            group by codigo_cbo, ano having count(*) = 1
            order by codigo_cbo, ano limit 1
        """).fetchone()
        resp = self.assistente.responder(
            self.conn, f"qual o maior salario registrado para o CBO {cbo} no DF em {ano}?"
        )
        self.assertEqual(resp.intencao, "distribuicao_salarial")
        self.assertEqual(resp.linhas, [])

    def test_extremos_salariais_e_ranking_todas_profissoes(self) -> None:
        # 1. Regressão: "quero o maior salario entre todas as profissoes" jamais cai em cbo_ocupacao com ruído
        resp_todas = self.assistente.responder(
            self.conn, "quero o maior salario entre todas as profissoes"
        )
        self.assertTrue(resp_todas.suportada)
        self.assertEqual(resp_todas.intencao, "consulta_semantica")
        self.assertEqual(resp_todas.filtros_aplicados.get("dimensao_semantica"), "codigo_cbo")
        self.assertEqual(resp_todas.ocupacoes_resolvidas, [])
        self.assertIn("salario_mediano", resp_todas.colunas)
        self.assertIn("salario_maximo", resp_todas.colunas)
        idx_qtd = resp_todas.colunas.index("qtd_salarios_admissao")
        self.assertTrue(all(linha[idx_qtd] >= 5 for linha in resp_todas.linhas))

        # 2. Pedido explícito de MAX (não a média): retorna distribuição completa e válida (LGPD — agregado)
        resp_max = self.assistente.responder(
            self.conn, "eu quero saber o maior salario, nao o maior salario medio"
        )
        self.assertTrue(resp_max.suportada)
        self.assertEqual(resp_max.intencao, "distribuicao_salarial")
        self.assertEqual(resp_max.filtros_aplicados.get("foco_distribuicao"), "maximo")
        self.assertEqual(len(resp_max.linhas), 1)
        dados_max = dict(zip(resp_max.colunas, resp_max.linhas[0]))
        self.assertGreater(dados_max["qtd_salarios_validos"], 0)
        self.assertGreater(float(dados_max["salario_minimo"]), 0.0)
        self.assertLessEqual(float(dados_max["salario_minimo"]), float(dados_max["salario_mediano"]))
        self.assertLessEqual(float(dados_max["salario_mediano"]), float(dados_max["salario_p99"]))
        self.assertLessEqual(float(dados_max["salario_p99"]), float(dados_max["salario_maximo"]))
        self.assertLessEqual(float(dados_max["salario_maximo"]), 150000.0)

        # 3. Mediana filtrada por UF, menor registrado, e frase "que já foi pago"
        resp_med_df = self.assistente.responder(self.conn, "qual a mediana salarial no DF?")
        self.assertTrue(resp_med_df.suportada)
        self.assertEqual(resp_med_df.intencao, "distribuicao_salarial")
        self.assertEqual(resp_med_df.filtros_aplicados.get("sigla_uf"), "DF")
        self.assertEqual(resp_med_df.filtros_aplicados.get("foco_distribuicao"), "mediana")

        resp_min = self.assistente.responder(self.conn, "qual o menor salario registrado?")
        self.assertEqual(resp_min.intencao, "distribuicao_salarial")
        self.assertEqual(resp_min.filtros_aplicados.get("foco_distribuicao"), "minimo")

        resp_pago = self.assistente.responder(self.conn, "qual o maior salario que ja foi pago no CAGED?")
        self.assertEqual(resp_pago.intencao, "distribuicao_salarial")

        # 4. Maior salário registrado filtrado por ocupação específica e agrupado por profissão
        resp_prog_max = self.assistente.responder(self.conn, "qual o maior salario registrado de programador?")
        self.assertTrue(resp_prog_max.suportada)
        self.assertEqual(resp_prog_max.intencao, "distribuicao_salarial")
        self.assertEqual(resp_prog_max.ocupacoes_resolvidas[0]["codigo_cbo"], "317110")
        self.assertEqual(len(resp_prog_max.linhas), 1)

        resp_cbo_max = self.assistente.responder(
            self.conn, "qual o maior salario absoluto entre todas as profissoes?"
        )
        self.assertTrue(resp_cbo_max.suportada)
        self.assertEqual(resp_cbo_max.intencao, "distribuicao_salarial")
        self.assertEqual(resp_cbo_max.filtros_aplicados.get("agrupamento_distribuicao"), "codigo_cbo")
        self.assertTrue(resp_cbo_max.linhas)
        idx_qtd_dist = resp_cbo_max.colunas.index("qtd_salarios_validos")
        self.assertTrue(all(linha[idx_qtd_dist] >= 5 for linha in resp_cbo_max.linhas))

    def test_ocupacao_aberta_recusa_inexistentes_e_locais_fora_centro_oeste(self) -> None:
        # 1. Ocupações válidas fora da lista fixa devem resolver CBO real sem cair na média geral
        resp_fut = self.assistente.responder(self.conn, "quanto ganha um jogador de futebol?")
        self.assertTrue(resp_fut.suportada)
        self.assertEqual(resp_fut.intencao, "cbo_ocupacao")
        self.assertEqual(resp_fut.ocupacoes_resolvidas[0]["codigo_cbo"], "377110")
        self.assertEqual(resp_fut.linhas[0][0], "377110")

        resp_bio = self.assistente.responder(self.conn, "quanto ganha um biologo?")
        self.assertTrue(resp_bio.suportada)
        self.assertEqual(resp_bio.intencao, "cbo_ocupacao")
        self.assertEqual(resp_bio.ocupacoes_resolvidas[0]["codigo_cbo"], "221105")
        self.assertEqual(resp_bio.linhas[0][0], "221105")

        # 2. Match exato (100%) descarta vizinhos secundários ruidosos e preserva a ordem de similaridade
        resp_ator = self.assistente.responder(self.conn, "quanto ganha um ator?")
        self.assertTrue(resp_ator.suportada)
        self.assertEqual(resp_ator.intencao, "cbo_ocupacao")
        self.assertEqual(resp_ator.ocupacoes_resolvidas[0]["codigo_cbo"], "262505")
        self.assertEqual(resp_ator.linhas[0][0], "262505")

        # 3. Ocupações inexistentes / fora da CBO jamais caem silenciosamente na média geral do Centro-Oeste
        for pergunta_inexistente in (
            "quanto ganha um astronauta?",
            "quanto ganha um jedi?",
            "quanto ganha um youtuber?",
            "qual o salario de uma batata frita?",
            "qual o maior salario registrado de um astronauta?",
        ):
            resp = self.assistente.responder(self.conn, pergunta_inexistente)
            self.assertFalse(resp.suportada, f"Deveria recusar: {pergunta_inexistente}")
            self.assertEqual(resp.intencao, "nao_suportada")
            self.assertEqual(resp.linhas, [])

        # 4. UFs e locais fora do Centro-Oeste são recusados explicitamente
        for pergunta_fora in (
            "qual o salario medio em Sao Paulo?",
            "quantas admissoes teve no Rio de Janeiro?",
            "saldo de empregos na Bahia",
        ):
            resp = self.assistente.responder(self.conn, pergunta_fora)
            self.assertFalse(resp.suportada, f"Deveria recusar local fora do CO: {pergunta_fora}")
            self.assertEqual(resp.intencao, "nao_suportada")
            self.assertEqual(resp.linhas, [])


if __name__ == "__main__":
    unittest.main()
