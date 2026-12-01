"""Testes das visões P1 a P5, sem acesso ao banco de produção."""

from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import altair as alt
import duckdb
import pandas as pd
from streamlit.testing.v1 import AppTest

from src.app import dashboard


def dados_p1() -> pd.DataFrame:
    return pd.DataFrame({
        "codigo_secao": list("ABCDEFGHIJ"),
        "descricao_secao": [f"Setor {secao}" for secao in "ABCDEFGHIJ"],
        "admissoes": [100, 90, 80, 70, 60, 50, 40, 30, 20, 0],
        "desligamentos": [110, 50, 70, 60, 50, 40, 30, 20, 10, 5],
        "saldo": [-10, 40, 10, 10, 10, 10, 10, 10, 10, -5],
        "ranking_admissoes": list(range(1, 11)),
        "inicio": ["2024-01-01"] * 10,
        "fim": ["2024-12-01"] * 10,
        "competencias_disponiveis": [12] * 10,
    })


def dados_p2() -> pd.DataFrame:
    linhas = []
    for ano, meses in ((2023, range(1, 13)), (2026, (1, 2))):
        for mes in meses:
            for secao, media in (("A", 10), ("B", 20)):
                media_mes = media if mes == 1 else 0
                admissoes = media_mes if ano == 2023 else (media * 10 if mes == 1 else None)
                linhas.append({
                    "ano": ano, "mes": mes, "competencia": f"{ano}-{mes:02d}-01",
                    "sigla_uf": "GO", "codigo_secao": secao,
                    "admissoes": admissoes, "desligamentos": 0 if admissoes is not None else None,
                    "saldo": admissoes, "anos_considerados": 1,
                    "media_admissoes_mes": media_mes, "media_desligamentos_mes": 0,
                    "media_saldo_mes": media_mes,
                })
    return pd.DataFrame(linhas)


def dados_p3() -> pd.DataFrame:
    linhas = []
    for recorte, fator in (("GO", 1), ("DF", 2), ("Centro-Oeste", 3)):
        for nivel, ano, saldo in (("anual", 2024, 20), ("anual", 2023, 10), ("total", None, 30)):
            saldo *= fator
            interior = None if recorte == "DF" else saldo // 2
            linhas.append({
                "recorte": recorte, "nivel": nivel, "ano": ano,
                "saldo_capital": saldo, "saldo_interior": interior,
                "diferenca_saldo": saldo - interior if interior is not None else None,
                "salario_capital": 3000, "salario_interior": 2000 if interior is not None else None,
                "diferenca_salario": 1000 if interior is not None else None,
                "n_capital": saldo, "n_interior": interior or 0,
            })
    return pd.DataFrame(linhas)


def dados_p4() -> pd.DataFrame:
    return pd.DataFrame({
        "codigo_secao": list("ABCDEF"),
        "indice_fluxos_pareados_pct": [20, 20, 80, 80, 50, None],
        "salario_medio_admissao": [1000, 3000, 1000, 3000, 2000, 9000],
        "saldo": [1, 2, -1, -2, 0, 0],
        "correlacao_pearson": [0.0] * 6,
    })


def dados_p5(eixo: str = "sexo") -> pd.DataFrame:
    return pd.DataFrame({
        "eixo": [eixo] * 5,
        "codigo_categoria": [1, 1, 2, 3, 9],
        "categoria": ["Homens", "Homens", "Mulheres", "Sem salário", "Não informado"],
        "admissoes": [1, 2, 2, 1, 1],
        "desligamentos": [0, 0, 3, 0, 0],
        "saldo": [1, 2, -1, 1, 1],
        "soma_salarios_admissao": [1000, 2000, 6000, 0, 3000],
        "qtd_salarios_admissao": [1, 2, 2, 0, 1],
    })


class DashboardTest(unittest.TestCase):
    def setUp(self) -> None:
        st_patch = patch.object(dashboard, "st")
        self.st = st_patch.start()
        self.addCleanup(st_patch.stop)
        self.st.columns.side_effect = lambda larguras: [
            MagicMock() for _ in range(larguras if isinstance(larguras, int) else len(larguras))
        ]
        self.st.radio.return_value = "sexo"

    def test_painel_propaga_cbos_resolvidos_aos_kpis_e_pergunta_p1(self) -> None:
        self.st.tabs.return_value = [MagicMock() for _ in range(5)]
        resposta = SimpleNamespace(filtros_aplicados={"codigos_cbo": ["231205", "231210"]})
        indicadores = {"saldo": 3, "salario_medio": 3000, "qtd_salarios": 3, "admissoes": 4, "desligamentos": 1}
        with (
            patch.object(dashboard, "obter_resposta_cached", return_value=resposta) as consulta,
            patch.object(dashboard, "consultar_kpis_recorte_cached", return_value=indicadores) as kpis,
            patch.object(dashboard, "renderizar_resposta_geral"),
        ):
            dashboard.render_view_painel_executivo("teste.duckdb", "GO", 2024, "G", "professor")
        kpis.assert_called_once_with(
            "teste.duckdb", sigla_uf="GO", ano=2024, codigo_secao="G", codigos_cbo=("231205", "231210"),
        )
        self.assertEqual(consulta.call_count, 5)
        pergunta_p1 = consulta.call_args_list[1].args[1]
        self.assertIn("em GO em 2024", pergunta_p1)
        self.assertNotIn("Distrito Federal", pergunta_p1)
        self.assertNotIn("12 meses", pergunta_p1)
        self.assertEqual(consulta.call_args_list[0].kwargs["filtro_cargo"], "professor")

    def test_p1_ranking_top8_kpis_e_filtros(self) -> None:
        with patch.object(dashboard, "render_kpi") as kpi:
            dashboard.render_p1_setores_df(dados_p1(), "professor", {"sigla_uf": "GO", "ano": 2024})
        self.assertIn("GO (Ano 2024) — professor", self.st.markdown.call_args_list[0].args[0])
        self.assertEqual(kpi.call_args_list[0].args[1], "Seção A (100)")
        self.assertEqual(kpi.call_args_list[1].args[1], "Seção B (+40)")
        self.assertEqual(kpi.call_args_list[2].args[1:], ("2024-01 a 2024-12", "12 competências"))
        grafico = self.st.bar_chart.call_args.args[0]
        self.assertEqual(grafico.index.tolist(), [f"{secao} - Setor {secao}" for secao in "ABCDEFGH"])
        self.assertEqual(grafico.loc["A - Setor A"].tolist(), [100, 110])
        tabela = self.st.dataframe.call_args.args[0].set_index("Seção")
        self.assertEqual(len(tabela), 10)
        self.assertEqual(tabela.loc["A", "Pos."], "1º")
        self.assertEqual(tabela.loc["J", "Saldo"], "-5")

    def test_p1_sem_admissoes_mantem_tabela_sem_grafico(self) -> None:
        with patch.object(dashboard, "render_kpi") as kpi:
            dashboard.render_p1_setores_df(dados_p1().iloc[-1:])
        kpi.assert_not_called()
        self.st.bar_chart.assert_not_called()
        self.assertEqual(self.st.dataframe.call_args.args[0]["Desligamentos"].tolist(), ["5"])

    def test_p2_curvas_medias_sem_duplicar_setores_nem_incluir_ano_parcial(self) -> None:
        dashboard.render_p2_sazonalidade(dados_p2(), filtros={"codigo_secao": "A"})
        historico, sazonal = [chamada.args[0] for chamada in self.st.line_chart.call_args_list]
        self.assertEqual(len(historico), 13)
        self.assertEqual(historico.loc["2023-01", "Admissões"], 30)
        self.assertEqual(historico.loc["2026-01", "Admissões"], 300)
        self.assertNotIn("2026-02", historico.index)
        self.assertEqual(sazonal.loc["01 - Jan", "Média admissões"], 30)
        self.assertEqual(sazonal.loc["02 - Fev", "Média admissões"], 0)
        tabela = self.st.dataframe.call_args.args[0].set_index("Mês")
        self.assertEqual(tabela.loc["01 - Jan", "Média saldo (anos compl.)"], "+30")
        self.assertEqual(tabela.loc["01 - Jan", "Saldo acumulado (série total)"], "+330")
        self.assertIn("Seção A", self.st.markdown.call_args_list[0].args[0])

    def test_p2_ano_parcial_preserva_mes_ausente_e_zero_observado(self) -> None:
        df = dados_p2().query("ano == 2026").copy()
        df[["media_admissoes_mes", "media_desligamentos_mes", "media_saldo_mes"]] = None
        df["anos_considerados"] = 0
        for zero_observado in (False, True):
            with self.subTest(zero_observado=zero_observado):
                if zero_observado:
                    df.loc[df["mes"] == 2, ["admissoes", "desligamentos", "saldo"]] = 0
                self.st.reset_mock()
                dashboard.render_p2_sazonalidade(df)
                sazonal = self.st.line_chart.call_args.args[0]
                self.assertEqual(sazonal.loc["01 - Jan", "Saldo"], 300)
                tabela = self.st.dataframe.call_args.args[0].set_index("Mês")
                self.assertTrue(tabela["Média saldo (anos compl.)"].eq("—").all())
                self.assertEqual(tabela.loc["02 - Fev", "Saldo acumulado (série total)"], "0" if zero_observado else "—")

    def test_p3_recorte_serie_anual_total_e_df_sem_interior(self) -> None:
        for filtros, recorte in (({}, "Centro-Oeste"), ({"sigla_uf": "GO"}, "GO"), ({"sigla_uf": "DF"}, "DF")):
            with self.subTest(recorte=recorte):
                fator = {"GO": 1, "DF": 2, "Centro-Oeste": 3}[recorte]
                self.st.reset_mock()
                with patch.object(dashboard, "render_kpi") as kpi:
                    dashboard.render_p3_capitais_interior(dados_p3(), filtros=filtros)
                self.assertIn(f"({recorte})", self.st.markdown.call_args_list[0].args[0])
                tabela = self.st.dataframe.call_args_list[0].args[0].set_index("Período")
                self.assertEqual(tabela.index.tolist(), ["2023", "2024", "Total"])
                self.assertEqual(tabela["Saldo Capital"].tolist(), [f"+{saldo * fator}" for saldo in (10, 20, 30)])
                salarios = self.st.bar_chart.call_args_list[0].args[0]
                self.assertEqual(salarios.index.tolist(), ["2023", "2024"])
                saldos = self.st.bar_chart.call_args_list[1].args[0]
                self.assertEqual(saldos["Capitais"].tolist(), [10 * fator, 20 * fator])
                if recorte == "DF":
                    self.assertTrue(tabela["Salário Interior"].eq("—").all())
                    self.assertTrue(tabela["n Interior"].eq("0").all())
                    self.assertTrue(salarios["Interior"].isna().all())
                    self.assertEqual(kpi.call_args_list[1].args[1], "—")
                else:
                    self.assertEqual(tabela.loc["Total", "Dif. Saldo (Cap. − Int.)"], f"+{15 * fator}")
                    self.assertEqual(tabela.loc["Total", "Dif. Salário (Cap. − Int.)"], "R$ 1.000,00")
                self.assertIn(f"+{30 * fator}", kpi.call_args_list[0].args[2])

    def test_p4_quadrantes_mediana_destaque_e_dados_ausentes(self) -> None:
        df = dados_p4()
        original = df.copy(deep=True)
        dashboard.render_p4_rotatividade(df, filtros={"codigo_secao": "B"})
        pontos, spec = self.st.vega_lite_chart.call_args.args
        alt.LayerChart.from_dict(spec, validate=True)
        self.assertEqual(pontos["Quadrante"].tolist(), [
            "Índice baixo / salário baixo", "Índice baixo / salário alto",
            "Índice alto / salário baixo", "Índice alto / salário alto",
            "Índice alto / salário alto",
        ])
        self.assertEqual(pontos.loc[pontos["Selecionada"], "codigo_secao"].tolist(), ["B"])
        tabela = self.st.dataframe.call_args.args[0].set_index("Seção")
        self.assertEqual(tabela.loc["F", "Quadrante"], "Sem dados")
        self.assertTrue(any("KPIs do topo consideram apenas a seção selecionada" in chamada.args[0]
                            for chamada in self.st.caption.call_args_list))
        pd.testing.assert_frame_equal(df, original)

    def test_p4_sem_filtro_sem_pares_e_secao_indisponivel(self) -> None:
        dashboard.render_p4_rotatividade(dados_p4())
        self.assertFalse(self.st.vega_lite_chart.call_args.args[0]["Selecionada"].any())
        for df in (dados_p4().iloc[5:], dados_p4().iloc[:0]):
            with self.subTest(vazio=df.empty):
                self.st.reset_mock()
                dashboard.render_p4_rotatividade(df, filtros={"codigo_secao": "F"})
                self.st.vega_lite_chart.assert_not_called()
                self.assertIn("Seção F", self.st.info.call_args.args[0])
                self.assertEqual(len(self.st.dataframe.call_args.args[0]), len(df))

    def test_p5_media_ponderada_hiatos_e_saldo_nos_quatro_eixos(self) -> None:
        for eixo in dashboard.MAPA_EIXOS_DEMOGRAFICOS:
            with self.subTest(eixo=eixo):
                self.st.reset_mock()
                self.st.radio.return_value = eixo
                dashboard.render_p5_sociodemografico(dados_p5(eixo), {"eixo": eixo, "codigo_secao": "C"})
                grafico, spec = self.st.vega_lite_chart.call_args.args
                alt.LayerChart.from_dict(spec, validate=True)
                grafico = grafico.set_index("categoria")
                # A média inclui a categoria não informada: 12000 / 6 = 2000.
                self.assertEqual(grafico.loc["Homens", "dif_media_reais"], -1000)
                self.assertEqual(grafico.loc["Mulheres", "dif_media_reais"], 1000)
                self.assertEqual(grafico.loc["Homens", "dif_media_pct"], -50)
                self.assertEqual(set(grafico.index), {"Homens", "Mulheres"})
                tabela = self.st.dataframe.call_args.args[0].set_index("Categoria")
                self.assertEqual(tabela.loc["Homens", "Saldo líquido"], "+3")
                self.assertEqual(tabela.loc["Mulheres", "Saldo líquido"], "-1")
                self.assertEqual(tabela.loc["Homens", "Diferença salarial (R$)"], "R$ -1.000,00")
                self.assertEqual(tabela.loc["Sem salário", "Diferença salarial (R$)"], "—")
                self.assertIn("Não informado", tabela.index)
                self.assertTrue(any("CNAE C" in call.args[0] for call in self.st.caption.call_args_list))
                self.st.bar_chart.assert_called_once()

    def test_p5_sem_salarios_e_sem_registros(self) -> None:
        df = dados_p5()
        df[["soma_salarios_admissao", "qtd_salarios_admissao"]] = 0
        dashboard.render_p5_sociodemografico(df, {"eixo": "sexo"})
        tabela = self.st.dataframe.call_args.args[0]
        for coluna in ("Salário médio", "Diferença salarial (R$)", "Dif. p/ média"):
            self.assertTrue(tabela[coluna].eq("—").all())
        self.st.vega_lite_chart.assert_not_called()
        self.st.bar_chart.assert_not_called()
        self.st.info.assert_called_once()
        self.st.reset_mock()
        dashboard.render_p5_sociodemografico(pd.DataFrame(), {})
        self.st.radio.assert_not_called()
        self.st.info.assert_called_once()

    def test_p5_troca_de_dimensao_preserva_filtros_e_resposta(self) -> None:
        self.st.radio.return_value = "raca_cor"
        novo_df = dados_p5("raca_cor")
        resposta = SimpleNamespace(linhas=novo_df.values.tolist(), colunas=list(novo_df.columns))
        filtros = {
            "eixo": "sexo", "codigo_secao": "C", "sigla_uf": "GO", "ano": 2024,
            "termo_ocupacao": "professor", "codigos_cbo": ["231205"],
        }
        with patch.object(dashboard, "obter_resposta_cached", return_value=resposta) as consulta:
            resultado = dashboard.render_p5_sociodemografico(dados_p5(), filtros, "teste.duckdb")
        self.assertIs(resultado, resposta)
        self.assertEqual(consulta.call_args.kwargs, {
            "filtro_cargo": "professor", "codigos_cbo_override": ["231205"],
            "sigla_uf_override": "GO", "ano_override": 2024,
            "eixo_override": "raca_cor", "codigo_secao_override": "C",
        })
        self.assertEqual(set(self.st.vega_lite_chart.call_args.args[0]["categoria"]), {"Homens", "Mulheres"})

    def test_consulta_semantica_renderiza_ranking_serie_e_total(self) -> None:
        df_rank = pd.DataFrame({
            "chave": ["U", "K"],
            "rotulo": ["U — Organismos internacionais", "K — Atividades financeiras"],
            "admissoes": [100, 500],
            "desligamentos": [90, 450],
            "saldo": [10, 50],
            "qtd_salarios_admissao": [95, 490],
            "salario_medio_admissao": [6800.0, 3400.0],
            "indice_fluxos_pareados_pct": [94.7, 94.7],
        })
        resp_rank = SimpleNamespace(
            titulo_intencao="Maior Salário médio de admissão por Seção CNAE (Centro-Oeste · 2023–2026)",
            ressalva_metodologica="Média ponderada.",
            filtros_aplicados={
                "metrica_semantica": "salario_medio_admissao",
                "titulo_metrica": "Salário médio de admissão",
                "formato_metrica": "moeda",
                "operacao_semantica": "ranking",
                "label_dimensao": "Seção CNAE",
            },
        )
        with patch.object(dashboard, "render_kpi") as kpi:
            dashboard.render_consulta_semantica(df_rank, resp_rank)
        self.assertEqual(kpi.call_count, 3)
        self.st.bar_chart.assert_called_once()
        self.st.dataframe.assert_called_once()

        self.st.reset_mock()
        resp_serie = SimpleNamespace(
            titulo_intencao="Evolução de Saldo líquido por Ano",
            ressalva_metodologica="",
            filtros_aplicados={
                "metrica_semantica": "saldo",
                "titulo_metrica": "Saldo líquido",
                "formato_metrica": "inteiro",
                "operacao_semantica": "serie",
                "label_dimensao": "Ano",
            },
        )
        with patch.object(dashboard, "render_kpi") as kpi:
            dashboard.render_consulta_semantica(df_rank, resp_serie)
        self.assertEqual(kpi.call_count, 3)
        self.st.line_chart.assert_called_once()

        self.st.reset_mock()
        resp_total = SimpleNamespace(
            titulo_intencao="Salário médio de admissão (DF)",
            ressalva_metodologica="",
            filtros_aplicados={
                "metrica_semantica": "salario_medio_admissao",
                "titulo_metrica": "Salário médio de admissão",
                "formato_metrica": "moeda",
                "operacao_semantica": "total",
                "label_dimensao": "Recorte",
            },
        )
        with patch.object(dashboard, "render_kpi") as kpi:
            dashboard.render_consulta_semantica(df_rank.iloc[:1].drop(columns=["chave"]), resp_total)
        self.assertEqual(kpi.call_count, 4)
        self.st.dataframe.assert_called_once()

    def test_gerar_resumo_executivo_resposta_cobre_semantica_cbo_e_recusa(self) -> None:
        df_rank = pd.DataFrame({
            "chave": ["U", "K"],
            "rotulo": ["U — Organismos internacionais", "K — Atividades financeiras"],
            "admissoes": [100, 500],
            "desligamentos": [90, 450],
            "saldo": [10, 50],
            "qtd_salarios_admissao": [95, 490],
            "salario_medio_admissao": [6800.0, 3400.0],
            "indice_fluxos_pareados_pct": [94.7, 94.7],
        })
        resp_rank = SimpleNamespace(
            suportada=True,
            intencao="consulta_semantica",
            titulo_intencao="Maior Salário médio de admissão por Seção CNAE",
            filtros_aplicados={
                "metrica_semantica": "salario_medio_admissao",
                "titulo_metrica": "Salário médio de admissão",
                "formato_metrica": "moeda",
                "operacao_semantica": "ranking",
                "direcao_semantica": "desc",
                "label_dimensao": "Seção CNAE",
                "dimensao_implicita": True,
            },
            ocupacoes_resolvidas=[],
            motivo_recusa=None,
        )
        resumo_rank = dashboard.gerar_resumo_executivo_resposta(resp_rank, df_rank)
        self.assertIn("U — Organismos internacionais", resumo_rank)
        self.assertIn("R$ 6.800,00", resumo_rank)
        self.assertIn("LGPD", resumo_rank)

        df_cbo = pd.DataFrame({
            "codigo_cbo": ["317110"],
            "titulo_ocupacao": ["Programador de sistemas de informação"],
            "admissoes": [500],
            "desligamentos": [400],
            "saldo": [100],
            "salario_medio_admissao": [5200.0],
        })
        resp_cbo = SimpleNamespace(
            suportada=True,
            intencao="cbo_ocupacao",
            titulo_intencao="Indicadores por Ocupação CBO 2002",
            filtros_aplicados={},
            ocupacoes_resolvidas=[{"codigo_cbo": "317110", "score": 0.955}],
            motivo_recusa=None,
        )
        resumo_cbo = dashboard.gerar_resumo_executivo_resposta(resp_cbo, df_cbo)
        self.assertIn("317110", resumo_cbo)
        self.assertIn("95.5%", resumo_cbo)
        self.assertIn("R$ 5.200,00", resumo_cbo)

        resp_recusa = SimpleNamespace(
            suportada=False,
            intencao="bloqueada_seguranca",
            titulo_intencao="Bloqueio",
            filtros_aplicados={},
            ocupacoes_resolvidas=[],
            motivo_recusa="Consulta bloqueada por LGPD.",
        )
        self.assertEqual(
            dashboard.gerar_resumo_executivo_resposta(resp_recusa, pd.DataFrame()),
            "Consulta bloqueada por LGPD.",
        )


class KpisDashboardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = duckdb.connect()
        self.addCleanup(self.conn.close)
        self.conn.execute("""
            CREATE SCHEMA gold;
            CREATE TABLE gold.fct_movimentacao AS
            SELECT make_date(ano, 1, 1) AS competencia, * FROM (VALUES
                (2024, 'GO', 'G', '231205',  1,  1000, true,  true,  true),
                (2024, 'GO', 'G', '231205',  1,  3000, true,  true,  true),
                (2024, 'GO', 'G', '231205', -1, 50000, true,  true,  true),
                (2024, 'GO', 'G', '231210',  1,  5000, true,  true,  true),
                (2024, 'GO', 'G', '212405',  1,  9000, true,  true,  true),
                (2023, 'GO', 'G', '231205',  1,  7000, true,  true,  true),
                (2024, 'DF', 'G', '231205',  1,  8000, true,  true,  true),
                (2024, 'GO', 'A', '231205',  1,  6000, true,  true,  true),
                (2024, 'GO', 'G', '231205',  1,     0, false, true,  true),
                (2024, 'GO', 'G', '231205',  1, 11000, true,  false, true),
                (2024, 'GO', 'G', '231205',  1, 12000, true,  true,  false),
                (2022, 'GO', 'G', '231205',  1, 13000, true,  true,  true)
            ) AS t(ano, sigla_uf, codigo_secao, codigo_cbo, saldo_movimentacao,
                   salario_mensal, salario_valido, is_identificado, is_centro_oeste);
            CREATE TABLE gold.fct_setor_mensal AS
            SELECT competencia, sigla_uf, codigo_secao,
                count(*) FILTER (WHERE saldo_movimentacao = 1) AS admissoes,
                count(*) FILTER (WHERE saldo_movimentacao = -1) AS desligamentos,
                sum(saldo_movimentacao) AS saldo,
                sum(CASE WHEN saldo_movimentacao = 1 AND salario_valido THEN salario_mensal ELSE 0 END) AS soma_salarios_admissao,
                count(*) FILTER (WHERE saldo_movimentacao = 1 AND salario_valido) AS qtd_salarios_admissao
            FROM gold.fct_movimentacao
            WHERE is_identificado AND is_centro_oeste AND ano BETWEEN 2023 AND 2026
            GROUP BY competencia, sigla_uf, codigo_secao;
        """)
        conexao = patch.object(dashboard, "obter_conexao_cached", return_value=self.conn)
        conexao.start()
        self.addCleanup(conexao.stop)
        dashboard.consultar_kpis_recorte_cached.clear()
        self.addCleanup(dashboard.consultar_kpis_recorte_cached.clear)

    def test_kpis_com_e_sem_ocupacao_respeitam_filtros_e_cache(self) -> None:
        casos = [
            ({}, (5, 1, 4, 4500, 4)),
            ({"codigos_cbo": ("231205",)}, (3, 1, 2, 2000, 2)),
            ({"codigos_cbo": ("231205", "231210")}, (4, 1, 3, 3000, 3)),
            ({"codigos_cbo": ("231205",), "codigo_secao": "A"}, (1, 0, 1, 6000, 1)),
            ({"codigos_cbo": ("231205",), "ano": 2023}, (1, 0, 1, 7000, 1)),
            ({"codigos_cbo": ("231205",), "sigla_uf": "DF"}, (1, 0, 1, 8000, 1)),
            ({"codigos_cbo": ("999999",)}, (0, 0, 0, None, 0)),
            ({}, (5, 1, 4, 4500, 4)),
        ]
        for overrides, valores in casos:
            with self.subTest(overrides=overrides):
                filtros = {"sigla_uf": "GO", "ano": 2024, "codigo_secao": "G", **overrides}
                resultado = dashboard.consultar_kpis_recorte_cached("teste.duckdb", **filtros)
                self.assertEqual(resultado, dict(zip(
                    ("admissoes", "desligamentos", "saldo", "salario_medio", "qtd_salarios"), valores,
                )))

    def test_kpis_ocupacao_sem_salario_valido(self) -> None:
        self.conn.execute("UPDATE gold.fct_movimentacao SET salario_valido = false WHERE codigo_cbo = '231205'")
        resultado = dashboard.consultar_kpis_recorte_cached(
            "teste.duckdb", sigla_uf="GO", ano=2024, codigo_secao="G", codigos_cbo=("231205",),
        )
        self.assertEqual(resultado, {"admissoes": 3, "desligamentos": 1, "saldo": 2, "salario_medio": None, "qtd_salarios": 0})


class DashboardStreamlitTest(unittest.TestCase):
    def test_renderizacao_real_p1_a_p5(self) -> None:
        app = AppTest.from_string("""
from src.app.dashboard import (
    render_p1_setores_df, render_p2_sazonalidade, render_p3_capitais_interior,
    render_p4_rotatividade, render_p5_sociodemografico,
)
from tests.test_dashboard import dados_p1, dados_p2, dados_p3, dados_p4, dados_p5
render_p1_setores_df(dados_p1(), filtros={"sigla_uf": "GO", "ano": 2024})
render_p2_sazonalidade(dados_p2())
render_p3_capitais_interior(dados_p3(), filtros={"sigla_uf": "DF"})
render_p4_rotatividade(dados_p4(), filtros={"codigo_secao": "B"})
render_p5_sociodemografico(dados_p5(), {"eixo": "sexo", "codigo_secao": "C"})
""").run()
        self.assertEqual(len(app.exception), 0, str(app.exception))
        self.assertEqual(len(app.dataframe), 6)
        self.assertEqual(len(app.get("vega_lite_chart")), 10)

    def test_chat_assistente_multi_turno_e_bloqueio_lgpd(self) -> None:
        app = AppTest.from_string("""
from types import SimpleNamespace
from unittest.mock import patch
from src.app import dashboard

def fake_responder(caminho, pergunta, **kwargs):
    if "cpf" in pergunta.lower():
        return SimpleNamespace(
            pergunta_original=pergunta,
            suportada=False,
            intencao="bloqueada_seguranca",
            titulo_intencao="Bloqueio",
            filtros_aplicados={},
            formula_metrica="N/A",
            ressalva_metodologica="Proteção LGPD.",
            sql_gerado="",
            colunas=[],
            linhas=[],
            ocupacoes_resolvidas=[],
            motivo_recusa="Listagem de CPF bloqueada.",
        )
    return SimpleNamespace(
        pergunta_original=pergunta,
        suportada=True,
        intencao="consulta_semantica",
        titulo_intencao="Maior Salário médio de admissão por Seção CNAE",
        filtros_aplicados={
            "metrica_semantica": "salario_medio_admissao",
            "titulo_metrica": "Salário médio de admissão",
            "formato_metrica": "moeda",
            "operacao_semantica": "ranking",
            "direcao_semantica": "desc",
            "label_dimensao": "Seção CNAE",
            "dimensao_implicita": True,
        },
        formula_metrica="salario_medio_admissao",
        ressalva_metodologica="Média ponderada.",
        sql_gerado="select 1",
        colunas=["chave", "rotulo", "admissoes", "desligamentos", "saldo", "qtd_salarios_admissao", "salario_medio_admissao", "indice_fluxos_pareados_pct"],
        linhas=[
            ("U", "U — Organismos internacionais", 100, 90, 10, 95, 6800.0, 94.7),
            ("K", "K — Atividades financeiras", 500, 450, 50, 490, 3400.0, 94.7),
        ],
        ocupacoes_resolvidas=[],
        motivo_recusa=None,
    )

with patch.object(dashboard, "obter_resposta_cached", side_effect=fake_responder):
    dashboard.render_view_assistente_sql("teste.duckdb", None, None, None, None)
""").run()
        self.assertEqual(len(app.exception), 0, str(app.exception))
        # Estado inicial: boas-vindas + 8 sugestões + barra de chat nativa
        self.assertEqual(len(app.chat_input), 1)
        self.assertEqual(len(app.chat_message), 0)

        # Turno 1: envia pergunta via chat_input
        app.chat_input[0].set_value("Qual o maior salário?").run()
        self.assertEqual(len(app.exception), 0, str(app.exception))
        self.assertEqual(len(app.chat_message), 2)
        self.assertGreaterEqual(len(app.dataframe), 1)

        # Turno 2: bloqueio LGPD no mesmo histórico (mantém 2 turnos = 4 balões)
        app.chat_input[0].set_value("Listar CPF").run()
        self.assertEqual(len(app.exception), 0, str(app.exception))
        self.assertEqual(len(app.chat_message), 4)
        self.assertEqual(len(app.error), 1)

    def test_render_distribuicao_salarial_global_e_agrupada(self) -> None:
        from src.app.text_to_sql import RespostaTextToSQL

        resp_global = RespostaTextToSQL(
            pergunta_original="eu quero saber o maior salario, nao o maior salario medio",
            suportada=True,
            intencao="distribuicao_salarial",
            titulo_intencao="Maior Salário Válido (MAX) e Distribuição Salarial (Centro-Oeste · 2023–2026)",
            filtros_aplicados={
                "foco_distribuicao": "maximo",
                "agrupamento_distribuicao": None,
                "label_dimensao": None,
                "teto_salario_valido": 150000,
            },
            formula_metrica="MAX/MIN/QUANTILE_CONT",
            ressalva_metodologica="Agregação estatística pura (LGPD).",
            sql_gerado="select 1",
            colunas=[
                "rotulo", "qtd_salarios_validos", "salario_minimo", "salario_p10",
                "salario_mediano", "salario_medio_admissao", "salario_p90",
                "salario_p95", "salario_p99", "salario_maximo", "qtd_no_teto",
            ],
            linhas=[("Distribuição no recorte", 7513595, 0.01, 1350.0, 1639.44, 2022.94, 2975.0, 3795.0, 7938.56, 150000.0, 7)],
            ocupacoes_resolvidas=[],
            motivo_recusa=None,
        )
        df_g = pd.DataFrame(resp_global.linhas, columns=resp_global.colunas)
        resumo = dashboard.gerar_resumo_executivo_resposta(resp_global, df_g)
        self.assertIn("R$ 150.000,00", resumo)
        self.assertIn("R$ 7.938,56", resumo)
        self.assertIn("R$ 1.639,44", resumo)
        self.assertIn("LGPD", resumo)

        app = AppTest.from_string("""
import pandas as pd
from src.app import dashboard
from src.app.text_to_sql import RespostaTextToSQL

resp_global = RespostaTextToSQL(
    pergunta_original="eu quero saber o maior salario, nao o maior salario medio",
    suportada=True,
    intencao="distribuicao_salarial",
    titulo_intencao="Maior Salário Válido (MAX) e Distribuição Salarial",
    filtros_aplicados={"foco_distribuicao": "maximo", "teto_salario_valido": 150000},
    formula_metrica="MAX/MIN/QUANTILE_CONT",
    ressalva_metodologica="Agregação pura (LGPD).",
    sql_gerado="select 1",
    colunas=[
        "rotulo", "qtd_salarios_validos", "salario_minimo", "salario_p10",
        "salario_mediano", "salario_medio_admissao", "salario_p90",
        "salario_p95", "salario_p99", "salario_maximo", "qtd_no_teto",
    ],
    linhas=[("Distribuição no recorte", 1000, 100.0, 1400.0, 1800.0, 2200.0, 3500.0, 4800.0, 9500.0, 150000.0, 2)],
    ocupacoes_resolvidas=[],
    motivo_recusa=None,
)
dashboard.renderizar_resposta_geral(resp_global, "teste.duckdb", "dist_g")

resp_grupo = RespostaTextToSQL(
    pergunta_original="qual a mediana salarial por profissao?",
    suportada=True,
    intencao="distribuicao_salarial",
    titulo_intencao="Mediana (P50) por Ocupação (CBO 2002)",
    filtros_aplicados={
        "foco_distribuicao": "mediana",
        "agrupamento_distribuicao": "codigo_cbo",
        "label_dimensao": "Ocupação (CBO 2002)",
        "teto_salario_valido": 150000,
    },
    formula_metrica="QUANTILE_CONT",
    ressalva_metodologica="n >= 5.",
    sql_gerado="select 1",
    colunas=[
        "chave", "rotulo", "qtd_salarios_validos", "salario_minimo", "salario_p10",
        "salario_mediano", "salario_medio_admissao", "salario_p90",
        "salario_p95", "salario_p99", "salario_maximo", "qtd_no_teto",
    ],
    linhas=[
        ("123705", "123705 — Diretor de P&D", 27, 1280.0, 2600.0, 18354.57, 18742.52, 40479.36, 44083.53, 47589.99, 48500.0, 0),
        ("214715", "214715 — Engenheiro de minas", 30, 3000.0, 5000.0, 17000.0, 16121.50, 22000.0, 24000.0, 24900.0, 25000.0, 0),
    ],
    ocupacoes_resolvidas=[],
    motivo_recusa=None,
)
dashboard.renderizar_resposta_geral(resp_grupo, "teste.duckdb", "dist_cbo")
""").run()
        self.assertEqual(len(app.exception), 0, str(app.exception))
        self.assertGreaterEqual(len(app.dataframe), 2)


if __name__ == "__main__":
    unittest.main()
