"""Assistente Text-to-SQL governado pelo catálogo de métricas da camada Gold (ADR 0007).

Converte perguntas em linguagem natural em consultas SQL parametrizadas e auditáveis sobre
o schema `gold` do DuckDB, garantindo:
1. Alinhamento exato com as 5 consultas de referência (`p1_setores_df` a `p5_perfil_remuneracao`)
   e com o contrato de indicadores por ocupação CBO (`gold.fct_movimentacao` + `gold.dim_cbo`).
2. Métricas compiladas da camada semântica única (`dbt_metra/models/semantic/metricas.yml`, via
   `src.metricas.camada_semantica`): médias salariais sempre recompostas das medidas aditivas,
   nunca realizando média de médias, e nenhuma fórmula escrita neste módulo.
3. Validação estrutural e de segurança (`validar_sql_seguro`): bloqueia DDL/DML, múltiplas instruções,
   leitura de arquivos externos (por funções ou caminhos entre aspas em `FROM`/`JOIN`), tabelas fora do
   schema `gold` e consultas de linhas individuais sem agregação na projeção de `gold.fct_movimentacao` (LGPD).
4. Recusa transparente para perguntas fora do escopo (estoque total de vínculos RAIS, taxa de desemprego
   PNAD, probabilidade individual de recolocação ou previsões futuras).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache
import re
from typing import Any, Iterable

import duckdb

from src.app.busca_cbo import IndiceVetorialCBO, normalizar_texto
from src.metricas.camada_semantica import (
    catalogo as _catalogo_metricas,
    catalogo_dimensoes as _catalogo_dimensoes,
    expressao as _m,
    salario_maximo_valido as _salario_maximo_valido,
)

SECOES_CNAE_VALIDAS = frozenset("ABCDEFGHIJKLMNOPQRSTU")

TERMOS_SETORIAIS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("A", ("agro", "agropecuaria", "agricultura", "pecuaria", "florestal", "pesca")),
    ("B", ("extrativa", "extrativas", "mineracao")),
    ("C", ("industria", "industrias", "industria de transformacao", "manufatura", "fabrica")),
    ("D", ("eletricidade", "energia eletrica", "gas")),
    ("E", ("saneamento", "agua e esgoto", "residuos")),
    ("F", ("construcao", "construcao civil", "obras")),
    ("G", ("comercio", "varejo", "atacado", "supermercado", "loja", "lojas")),
    ("H", ("transporte", "transportes", "logistica", "armazenagem", "correio")),
    ("I", ("alojamento", "alimentacao", "hotelaria", "restaurante", "restaurantes", "turismo")),
    ("J", ("tecnologia", "informacao e comunicacao", "ti", "software", "telecomunicacoes")),
    ("K", ("financeiro", "financeiras", "banco", "bancos", "seguros")),
    ("L", ("imobiliaria", "imobiliarias", "imoveis")),
    ("M", ("cientificas", "consultoria", "engenharia", "juridicas", "contabilidade")),
    ("N", ("servicos complementares", "terceirizacao", "atividades administrativas")),
    ("O", ("administracao publica", "setor publico", "seguridade social", "governo")),
    ("P", ("educacao", "ensino", "escolas", "universidades")),
    ("Q", ("saude", "hospital", "hospitais", "servicos sociais", "clinicas")),
    ("R", ("artes", "cultura", "esporte", "recreacao")),
    ("S", ("outras atividades de servicos",)),
    ("T", ("servicos domesticos",)),
)

TERMOS_ESCOLARIDADE_PERFIL: tuple[str, ...] = (
    "escolaridade", "grau de instrucao", "nivel de ensino", "nivel escolar",
    "ensino superior", "ensino medio", "ensino fundamental",
    "nivel superior", "nivel medio", "nivel fundamental",
    "superior completo", "superior incompleto",
    "medio completo", "medio incompleto",
    "fundamental completo", "fundamental incompleto",
    "pos graduacao", "mestrado", "doutorado", "graduacao", "analfabeto",
)

TERMOS_RACA_PERFIL: tuple[str, ...] = (
    "raca", "racas", "raca cor", "por cor", "cor ou raca", "etnia", "etnias",
    "branco", "branca", "brancos", "brancas",
    "preto", "preta", "pretos", "pretas",
    "pardo", "parda", "pardos", "pardas",
    "negro", "negra", "negros", "negras",
    "indigena", "indigenas",
    "amarelo", "amarela", "amarelos", "amarelas",
)

CAPITAIS_NOMEADAS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("goiania", "GO", "Goiânia", ("goias", "estado", "go")),
    ("cuiaba", "MT", "Cuiabá", ("mato grosso", "estado", "mt")),
    ("campo grande", "MS", "Campo Grande", ("mato grosso do sul", "estado", "ms")),
    ("brasilia", "DF", "Brasília", ()),
)

TERMOS_DIMENSAO_OCUPACAO: tuple[str, ...] = (
    "profissao", "profissoes", "cargo", "cargos", "ocupacao", "ocupacoes", "cbo", "cbos",
)

NOMES_CARGOS_EXPLICITOS: tuple[str, ...] = (
    "programador", "programadora", "desenvolvedor", "desenvolvedora",
    "engenheiro", "engenheira", "arquiteto", "arquiteta", "medico", "medica",
    "enfermeiro", "enfermeira", "tecnico de enfermagem", "dentista", "farmaceutico", "farmaceutica",
    "psicologo", "psicologa", "nutricionista", "fisioterapeuta", "veterinario", "veterinaria",
    "biomedico", "biomedica", "motorista", "motorista de aplicativo", "motorista de uber",
    "motorista de onibus", "caminhoneiro", "carreteiro", "pedreiro", "servente",
    "carpinteiro", "encanador", "marceneiro", "pintor", "vendedor", "vendedora",
    "balconista", "operador de caixa", "caixa de supermercado", "telemarketing",
    "call center", "frentista", "professor", "professora", "professores", "docente",
    "pedagogo", "pedagoga", "advogado", "advogada", "contador", "contadora",
    "economista", "bancario", "bancaria", "administrador", "administradora",
    "gerente", "gerente de loja", "gerente comercial", "diretor", "faxineiro", "faxineira",
    "auxiliar de limpeza", "vigilante", "porteiro", "policial", "bombeiro",
    "cozinheiro", "cozinheira", "garcom", "garconete", "barman", "barista",
    "churrasqueiro", "pizzaiolo", "trabalhador rural", "trabalhadores rurais", "rurais",
    "tratorista", "boia fria", "vaqueiro", "peao", "agronomo", "eletricista",
    "mecanico", "soldador", "costureiro", "costureira", "almoxarife", "estoquista",
    "repositor", "operador de producao", "operador de empilhadeira", "entregador",
    "auxiliar administrativo", "assistente administrativo", "auxiliar de escritorio",
    "recepcionista", "secretaria", "acougueiro", "padeiro", "motoboy",
    "cabeleireiro", "cabeleireira", "barbeiro", "manicure", "esteticista", "cuidador",
    "jornalista", "designer", "corretor", "corretor de imoveis", "personal trainer", "piloto",
    "cientista de dados", "analista de dados", "analista de sistemas", "analista de rh",
    "analista financeiro", "administrador de redes", "tecnico de informatica", "suporte de ti",
)

SCORE_MINIMO_OCUPACAO_IMPLICITA = 0.45

UFS_FORA_DO_RECORTE: frozenset[str] = frozenset(
    "AC AL AP AM BA CE ES MA MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)
LOCAIS_FORA_DO_RECORTE: tuple[str, ...] = (
    "acre", "alagoas", "amapa", "amazonas", "bahia", "ceara", "espirito santo",
    "maranhao", "minas gerais", "paraiba", "parana", "pernambuco", "piaui",
    "rio de janeiro", "rio grande do norte", "rio grande do sul", "rondonia",
    "roraima", "santa catarina", "sao paulo", "sergipe", "tocantins",
    "rio branco", "maceio", "macapa", "manaus", "salvador", "fortaleza",
    "sao luis", "belo horizonte", "belem", "joao pessoa", "curitiba",
    "recife", "teresina", "porto alegre", "porto velho", "boa vista",
    "florianopolis", "aracaju", "brasil",
    "regiao norte", "regiao nordeste", "regiao sudeste", "regiao sul",
)

REMOVER_OCUPACAO: frozenset[str] = frozenset({
    "qual", "quais", "quanto", "quantos", "quantas", "como", "esta", "estao", "onde", "quem",
    "o", "a", "os", "as", "de", "do", "da", "dos", "das", "em", "no", "na",
    "nos", "nas", "para", "por", "com", "sem", "sob", "sobre", "e", "ou", "um", "uma", "uns", "umas",
    "que", "foi", "foram", "sao", "ser", "este", "neste", "nesta", "nesse", "nessa",
    "quero", "queria", "gostaria", "preciso", "pode", "poderia", "saber", "ver",
    "diga", "diz", "fale", "falar", "me", "lista", "traga", "trazer",
    "busque", "buscar", "procure", "procurar", "encontre", "encontrar",
    "descubra", "descobrir", "entender", "avaliar", "analise", "analisar",
    "verifique", "verificar", "consulte", "consultar", "responda", "responder", "ache", "achar",
    "todo", "toda", "todos", "todas", "cada", "qualquer", "algum", "alguma", "alguns", "algumas",
    "outro", "outra", "outros", "outras", "dentre", "dentro", "fora", "aqui", "la",
    "desse", "dessa", "desses", "dessas", "deste", "desta", "destes", "destas", "nesses", "nessas",
    "nao", "sim", "so", "apenas", "somente", "ja", "ainda", "muito", "muita", "muitos", "muitas",
    "pouco", "pouca", "poucos", "poucas", "mesmo", "mesma", "ate", "desde", "durante", "contra",
    "eu", "voce", "vc", "acha", "pra", "pro", "pros", "pras", "isso", "isto", "aquilo",
    "salario", "salarios", "medio", "medios", "media", "medias",
    "remuneracao", "remuneracoes", "renda", "saldo", "saldos", "liquido", "liquidos", "liquida", "liquidas",
    "real", "reais", "bruto", "brutos", "individual", "individuais", "isolado", "isolados",
    "exato", "exatos", "absoluto", "absolutos", "absoluta", "absolutas",
    "registrado", "registrados", "registrada", "registradas", "declarado", "declarados",
    "efetivo", "efetivos", "teto", "piso", "extremo", "extremos", "extrema", "extremas",
    "valor", "valores", "mediana", "mediano", "medianos", "percentil", "percentis",
    "quantil", "quantis", "quartil", "quartis", "distribuicao",
    "p10", "p25", "p50", "p75", "p90", "p95", "p99", "max", "min",
    "valido", "validos", "valida", "validas", "inicial", "iniciais",
    "mercado", "formal", "base", "dados", "caged", "metra", "nacional", "brasil",
    "admissoes", "admissao", "admitidos", "admitidas", "admitiu", "admitiram",
    "contratacoes", "contratacao", "contratou", "contrataram", "contrata", "contratam",
    "contratado", "contratada", "contratados", "contratadas", "contratar",
    "demissoes", "demissao", "demitiu", "demitiram", "demite", "demitem",
    "demitido", "demitida", "demitidos", "demitidas", "demitir",
    "desligamentos", "desligamento", "desligados", "desligadas",
    "movimentacoes", "emprego", "empregos", "vaga", "vagas", "postos", "indicadores",
    "criados", "gerados", "criou", "gerou", "geracao", "criacao", "cresce", "cresceu", "cresceram", "crescimento", "expansao",
    "centro", "oeste", "distrito", "federal", "goias", "mato", "grosso", "sul",
    "brasilia", "goiania", "cuiaba", "campo", "grande", "regiao",
    "estado", "estados", "uf", "ufs", "cidade", "cidades", "municipio", "municipios",
    "df", "go", "mt", "ms", "2023", "2024", "2025", "2026",
    "ocupacao", "ocupacoes", "cargo", "cargos", "profissao", "profissoes", "cbo", "cbos",
    "profissionais", "pessoas",
    "paga", "pagam", "pagou", "pagar", "pago", "pagos", "pagas",
    "ganha", "ganham", "ganho", "ganhar", "ganhando", "recebe", "recebem", "recebeu", "recebendo",
    "tem", "teve", "houve", "diferenca", "diferencas", "salarial", "salariais", "entre",
    "maior", "maiores", "menor", "menores", "maximo", "maxima", "maximos", "maximas",
    "minimo", "minima", "minimos", "minimas", "melhor", "melhores", "pior", "piores",
    "mais", "menos", "bem", "alto", "alta", "altos", "altas", "baixo", "baixa", "baixos", "baixas",
    "top", "ranking", "rank", "ordene", "ordenar", "classificacao", "lider", "lidera", "pico", "recorde",
    "compare", "comparar", "comparacao", "comparativo", "vs", "versus",
    "evolucao", "evoluiu", "serie", "historico", "tendencia", "total", "soma", "somam",
    "mostre", "mostrar", "informe", "informar", "liste", "listar", "calcule", "calcular", "exiba",
    "homem", "mulher", "homens", "mulheres", "sexo", "genero", "masculino", "feminino",
    "raca", "racas", "cor", "etnia", "branco", "branca", "brancos", "brancas",
    "preto", "preta", "pretos", "pretas", "pardo", "parda", "pardos", "pardas",
    "negro", "negra", "negros", "negras", "indigena", "indigenas", "amarelo", "amarela", "amarelos", "amarelas",
    "escolaridade", "instrucao", "grau", "formacao", "ensino", "superior", "fundamental",
    "completo", "incompleto", "mestrado", "doutorado", "graduacao", "analfabeto",
    "impacta", "impacto", "idade", "idades", "faixa", "faixas", "etaria", "etarias", "jovens", "idosos",
    "capital", "capitais", "interior", "sazonalidade", "sazonal", "mes", "meses",
    "competencia", "competencias", "ano", "anos", "mensal", "anual", "ao", "longo",
    "rotatividade", "turnover", "taxa", "indice", "fluxos", "pareados",
    "setor", "setores", "economico", "economicos", "cnae", "secao", "secoes", "ramo", "segmento",
    "ultimos", "ultimas", "primeiro", "primeira", "primeiros", "primeiras", "principal", "principais",
    "12", "existe", "praticam", "perfil", "sociodemografico", "demografico", "nivel", "abaixo",
    "dois", "duas", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez",
})

NUMEROS_POR_EXTENSO: dict[str, int] = {
    "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5,
    "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
}

PRIORIDADE_METRICA_SEMANTICA: tuple[str, ...] = (
    "indice_fluxos_pareados_pct",
    "salario_medio_admissao",
    "saldo",
    "desligamentos",
    "admissoes",
)

ORDEM_DIMENSOES_PADRAO_SEMANTICA: tuple[str, ...] = (
    "codigo_secao",
    "sigla_uf",
    "competencia",
)

TABELAS_GOLD_PERMITIDAS = frozenset({
    "gold.dim_competencia",
    "gold.dim_municipio",
    "gold.dim_cnae",
    "gold.dim_cbo",
    "gold.dim_perfil_demografico",
    "gold.fct_movimentacao",
    "gold.fct_setor_mensal",
    "gold.fct_geografia_mensal",
    "gold.fct_perfil_mensal",
})

COMANDOS_PROIBIDOS_SQL = frozenset({
    "insert", "update", "delete", "drop", "alter", "create", "truncate",
    "replace", "attach", "detach", "copy", "export", "import", "pragma",
    "install", "load", "call", "set", "grant", "revoke", "vacuum", "merge",
    "describe", "show", "summarize",
})

FUNCOES_EXTERNAS_PROIBIDAS = frozenset({
    "read_csv", "read_csv_auto", "read_parquet", "read_json", "read_json_auto",
    "delta_scan", "postgres_scan", "sqlite_scan", "iceberg_scan", "glob",
    "read_text", "read_blob", "parquet_scan", "sniff_csv",
    "duckdb_tables", "duckdb_columns", "duckdb_views", "duckdb_settings",
})


class ViolacaoSegurancaSQL(ValueError):
    """Exceção levantada quando uma consulta viola as políticas de segurança e governança."""


@dataclass(frozen=True)
class RespostaTextToSQL:
    """Contrato completo de resposta do assistente Text-to-SQL (ADR 0007)."""

    pergunta_original: str
    suportada: bool
    intencao: str
    titulo_intencao: str
    filtros_aplicados: dict[str, Any]
    formula_metrica: str
    ressalva_metodologica: str
    sql_gerado: str
    colunas: list[str]
    linhas: list[tuple[Any, ...]]
    ocupacoes_resolvidas: list[dict[str, Any]]
    motivo_recusa: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _contem_termo(texto_norm: str, termos: Iterable[str]) -> bool:
    """Verifica se algum termo ou expressão ocorre como palavra(s) inteira(s) em `texto_norm`."""
    if not texto_norm:
        return False
    tokens = set(texto_norm.split())
    for termo in termos:
        t = termo.strip()
        if not t:
            continue
        if " " not in t:
            if t in tokens:
                return True
        else:
            if re.search(rf"\b{re.escape(t)}\b", texto_norm):
                return True
    return False


def validar_sql_seguro(sql: str) -> None:
    """Valida estruturalmente que a instrução SQL é apenas de leitura agregada sobre o schema `gold`."""
    texto = (sql or "").strip()
    if not texto:
        raise ViolacaoSegurancaSQL("Consulta SQL vazia.")

    # Remove comentários SQL antes de inspecionar
    sem_comentarios = re.sub(r"--[^\n]*", " ", texto)
    sem_comentarios = re.sub(r"/\*.*?\*/", " ", sem_comentarios, flags=re.DOTALL).strip()

    if not sem_comentarios:
        raise ViolacaoSegurancaSQL("Consulta SQL vazia após remoção de comentários.")

    # Bloqueia identificadores entre aspas duplas (evita camuflar caminhos de arquivos ou schemas internos)
    if '"' in sem_comentarios:
        raise ViolacaoSegurancaSQL(
            "Identificadores entre aspas duplas não são permitidos pela camada de governança."
        )

    # Inspeciona todos os literais entre aspas simples antes de substituí-los por placeholder estrutural
    literais_aspas = re.findall(r"'(?:''|[^'])*'", sem_comentarios)
    for lit in literais_aspas:
        conteudo_lit = lit[1:-1].lower().strip()
        if (
            "/" in conteudo_lit
            or "\\" in conteudo_lit
            or ".." in conteudo_lit
            or re.search(
                r"\.(?:csv|parquet|json|db|duckdb|sqlite|txt|sql|gz|zip)\b",
                conteudo_lit,
            )
            or re.match(r"^(?:s3|http|https|file|hf|az|gcs):", conteudo_lit)
        ):
            raise ViolacaoSegurancaSQL(
                f"Caminho de arquivo ou URI externa não permitido em literal SQL: {lit}."
            )

    # Substitui literais de texto por marcador neutro para que palavras dentro de strings (ex.: 'count(')
    # jamais enganem a validação sintática/estrutural.
    corpo_sem_literais = re.sub(r"'(?:''|[^'])*'", "__str_lit__", sem_comentarios)

    # Bloqueia múltiplas instruções separadas por ponto-e-vírgula
    partes = [p.strip() for p in corpo_sem_literais.split(";") if p.strip()]
    if len(partes) > 1:
        raise ViolacaoSegurancaSQL(
            "Múltiplas instruções SQL (';') são bloqueadas pela camada de governança."
        )

    corpo_estrutural = partes[0].lower()

    if not (corpo_estrutural.startswith("select") or corpo_estrutural.startswith("with")):
        raise ViolacaoSegurancaSQL(
            "Apenas consultas analíticas iniciadas por SELECT ou WITH são permitidas."
        )

    tokens = re.findall(r"\b[a-z_][a-z0-9_]*\b", corpo_estrutural)
    for tok in tokens:
        if tok in COMANDOS_PROIBIDOS_SQL:
            raise ViolacaoSegurancaSQL(
                f"Operação ou palavra-chave SQL proibida detectada: '{tok.upper()}'."
            )
        if tok in FUNCOES_EXTERNAS_PROIBIDAS:
            raise ViolacaoSegurancaSQL(
                f"Função de leitura externa proibida detectada: '{tok}'."
            )

    # Bloqueia literais em cláusulas FROM ou JOIN (ex.: SELECT ... FROM '/etc/passwd')
    if re.search(r"\b(?:from|join)\s+__str_lit__\b", corpo_estrutural):
        raise ViolacaoSegurancaSQL(
            "Leitura direta de arquivos ou literais na cláusula FROM/JOIN é bloqueada."
        )

    # Bloqueia junções implícitas por vírgula na cláusula FROM (ex.: FROM '/etc/passwd', gold.dim_cbo)
    if re.search(
        r"\bfrom\s+[a-z0-9_.]+\s*(?:(?:as\s+)?[a-z0-9_]+\s*)?,",
        corpo_estrutural,
    ):
        raise ViolacaoSegurancaSQL(
            "Múltiplas relações separadas por vírgula na cláusula FROM são bloqueadas; utilize JOIN explícito."
        )

    # Identifica CTEs declaradas na própria consulta (WITH nome AS (...))
    aliases_cte = set(re.findall(r"\b([a-z_][a-z0-9_]*)\s+as\s*\(", corpo_estrutural))

    # Valida estruturalmente todos os alvos de FROM e JOIN (exceto LATERAL / subqueries)
    tabelas_gold_usadas: set[str] = set()
    for match_rel in re.finditer(r"\b(from|join)\s+(?!lateral\b|\()([a-z0-9_.]+)", corpo_estrutural):
        clausula_kw = match_rel.group(1).upper()
        alvo = match_rel.group(2)
        if alvo in TABELAS_GOLD_PERMITIDAS:
            tabelas_gold_usadas.add(alvo)
        elif alvo not in aliases_cte:
            raise ViolacaoSegurancaSQL(
                f"Relação '{alvo}' na cláusula {clausula_kw} não pertence ao catálogo Gold homologado."
            )

    if not tabelas_gold_usadas:
        raise ViolacaoSegurancaSQL(
            "A consulta deve referenciar exclusivamente as tabelas homologadas do schema 'gold'."
        )

    # Verifica referências qualificadas schema.objeto ou alias.coluna
    referencias_qualificadas = re.findall(
        r"\b([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\b", corpo_estrutural
    )
    aliases_from = set(
        re.findall(
            r"\b(?:from|join)\s+(?:gold\.[a-z_][a-z0-9_]*|[a-z_][a-z0-9_]*)\s+(?:as\s+)?([a-z_][a-z0-9_]*)\b",
            corpo_estrutural,
        )
    )
    for alias_ou_schema, objeto in referencias_qualificadas:
        if alias_ou_schema in ("silver", "bronze", "oltp", "pg_catalog", "information_schema", "main", "temp", "system"):
            raise ViolacaoSegurancaSQL(
                f"Acesso ao schema '{alias_ou_schema}' negado. Apenas o schema 'gold' é permitido."
            )
        if alias_ou_schema == "gold":
            nome_completo = f"gold.{objeto}"
            if nome_completo not in TABELAS_GOLD_PERMITIDAS:
                raise ViolacaoSegurancaSQL(
                    f"Tabela '{nome_completo}' não pertence ao catálogo público da camada Gold."
                )
        elif alias_ou_schema not in aliases_cte and alias_ou_schema not in aliases_from and len(alias_ou_schema) > 4:
            if alias_ou_schema not in {
                "base", "setores", "secoes", "janela", "cobertura", "calendario",
                "grupos", "serie", "resumo", "comparacao", "totais", "pares",
                "correlacao", "eixos", "referencias",
            }:
                raise ViolacaoSegurancaSQL(
                    f"Referência qualificada não autorizada: '{alias_ou_schema}.{objeto}'."
                )

    # Proteção estrutural de privacidade (LGPD): proíbe exposição de linhas individuais de gold.fct_movimentacao
    if "gold.fct_movimentacao" in tabelas_gold_usadas:
        # 1. Proíbe colunas de linhagem individual em qualquer parte da consulta
        for col_proibida in ("id_ingestao", "numero_linha", "registrado_em"):
            if re.search(rf"\b{col_proibida}\b", corpo_estrutural):
                raise ViolacaoSegurancaSQL(
                    f"Coluna de linhagem individual '{col_proibida}' bloqueada pela política de privacidade (LGPD)."
                )

        # 2. id_movimentacao só pode aparecer dentro de COUNT(...)
        sem_count_id = re.sub(
            r"\bcount\s*\(\s*(?:distinct\s+)?(?:[a-z_][a-z0-9_]*\.)?id_movimentacao\s*\)",
            "count_id_ok",
            corpo_estrutural,
        )
        if re.search(r"\bid_movimentacao\b", sem_count_id):
            raise ViolacaoSegurancaSQL(
                "A coluna 'id_movimentacao' não pode ser projetada ou agrupada individualmente (LGPD)."
            )

        # 3. Inspeciona cada bloco SELECT ... FROM que referencia gold.fct_movimentacao
        blocos_fct = [
            m
            for m in re.finditer(
                r"\bselect\b(?P<projecao>(?:(?!\bselect\b|\bfrom\b).)+)\bfrom\b(?P<clausula_from>(?:(?!\bselect\b).)+)",
                corpo_estrutural,
                flags=re.DOTALL,
            )
            if "gold.fct_movimentacao" in m.group("clausula_from")
        ]
        if not blocos_fct:
            raise ViolacaoSegurancaSQL(
                "Estrutura de consulta sobre 'gold.fct_movimentacao' inválida."
            )

        for bloco in blocos_fct:
            projecao = bloco.group("projecao")
            clausula_from = bloco.group("clausula_from")
            # Proíbe SELECT * ou SELECT f.* fora de COUNT(*)
            projecao_sem_count_star = re.sub(r"\bcount\s*\(\s*\*\s*\)", "count_star", projecao)
            if "*" in projecao_sem_count_star:
                raise ViolacaoSegurancaSQL(
                    "Acesso negado pela política de governança/LGPD: 'SELECT *' sobre "
                    "'gold.fct_movimentacao' é proibido."
                )
            # Exige função de agregação (COUNT, SUM, AVG) diretamente na projeção SELECT do bloco
            if not re.search(r"\b(?:count|sum|avg)\s*\(", projecao):
                raise ViolacaoSegurancaSQL(
                    "Acesso negado pela política de governança/LGPD: 'gold.fct_movimentacao' só pode "
                    "ser consultada com funções de agregação (SUM, COUNT, AVG) na cláusula SELECT."
                )
            # Se houver colunas dimensionais na projeção além das agregações, exige GROUP BY no mesmo bloco
            if not re.search(r"\bgroup\s+by\b", clausula_from):
                # Permite apenas agregação global pura (ex.: SELECT COUNT(*), SUM(...) FROM gold.fct_movimentacao)
                expressoes = [e.strip() for e in projecao.split(",") if e.strip()]
                if not all(re.search(r"\b(?:count|sum|avg|min|max|coalesce)\s*\(", e) for e in expressoes):
                    raise ViolacaoSegurancaSQL(
                        "Consultas em 'gold.fct_movimentacao' com colunas dimensionais exigem cláusula GROUP BY."
                    )


def _detectar_capital_nomeada(norm: str) -> tuple[str, str] | None:
    """Retorna (sigla_uf, nome_capital) quando uma das 4 capitais do Centro-Oeste é citada isoladamente."""
    for termo, uf, nome, estado_termos in CAPITAIS_NOMEADAS:
        if _contem_termo(norm, (termo,)) and not _contem_termo(norm, estado_termos):
            return uf, nome
    return None


def _extrair_filtros_pergunta(pergunta: str) -> dict[str, Any]:
    """Extrai filtros explícitos de UF, ano, seção CNAE, localidade e eixo demográfico usando palavras inteiras."""
    norm = normalizar_texto(pergunta)
    filtros: dict[str, Any] = {}

    # UF(s) — suporta comparação entre múltiplas UFs ("compare DF e GO", "GO vs MT")
    ufs_encontradas: list[str] = []
    if _contem_termo(norm, ("distrito federal", "brasilia", "df")):
        ufs_encontradas.append("DF")
    if _contem_termo(norm, ("goias", "goiania", "go")):
        ufs_encontradas.append("GO")
    if _contem_termo(norm, ("mato grosso do sul", "campo grande", "ms")):
        ufs_encontradas.append("MS")
    norm_sem_ms = re.sub(r"\bmato grosso do sul\b", " ", norm)
    if _contem_termo(norm_sem_ms, ("mato grosso", "cuiaba", "mt")):
        ufs_encontradas.append("MT")

    if len(ufs_encontradas) == 1:
        filtros["sigla_uf"] = ufs_encontradas[0]
    elif len(ufs_encontradas) > 1:
        filtros["ufs"] = ufs_encontradas

    # Ano(s) (2023 a 2026)
    anos = sorted({int(a) for a in re.findall(r"\b(202[3-6])\b", norm)})
    if len(anos) == 1:
        filtros["ano"] = anos[0]
    elif len(anos) > 1:
        filtros["anos"] = anos

    eh_escolaridade_perfil = _contem_termo(norm, TERMOS_ESCOLARIDADE_PERFIL)

    # Seção CNAE (evita confundir "ensino superior/médio/fundamental" com a seção P - Educação)
    m_secao = re.search(r"\b(?:secao|cnae)\s+([a-u])\b", norm)
    if m_secao and m_secao.group(1).upper() in SECOES_CNAE_VALIDAS:
        filtros["codigo_secao"] = m_secao.group(1).upper()
    else:
        for codigo, termos in TERMOS_SETORIAIS:
            termos_efetivos = (
                tuple(t for t in termos if t != "ensino")
                if (codigo == "P" and eh_escolaridade_perfil)
                else termos
            )
            if _contem_termo(norm, termos_efetivos):
                filtros["codigo_secao"] = codigo
                break

    # Eixo demográfico (P5) — usa palavras inteiras para evitar falsos positivos (ex.: 'cor' em 'coracao'/'recorte')
    if _contem_termo(norm, ("sexo", "genero", "homem", "mulher", "homens", "mulheres", "feminino", "masculino")):
        filtros["eixo"] = "sexo"
    elif _contem_termo(norm, TERMOS_RACA_PERFIL):
        filtros["eixo"] = "raca_cor"
    elif eh_escolaridade_perfil or _contem_termo(
        norm,
        ("instrucao", "ensino", "superior", "fundamental", "estudo", "estudos"),
    ):
        filtros["eixo"] = "escolaridade"
    elif _contem_termo(norm, ("idade", "idades", "faixa etaria", "faixas etarias", "etaria", "jovens", "idosos", "anos de idade")):
        filtros["eixo"] = "faixa_etaria"

    # Nível para P3
    if _contem_termo(norm, ("mensal", "mes a mes")):
        filtros["nivel"] = "mensal"
    elif _contem_termo(norm, ("anual", "por ano")):
        filtros["nivel"] = "anual"
    elif _contem_termo(norm, ("total", "consolidado", "acumulado")):
        filtros["nivel"] = "total"

    return filtros


def _colunas_medidas_evento() -> str:
    """Medidas aditivas sobre gold.fct_movimentacao, compiladas da camada semântica.

    `coalesce` trata grupos sem evento; a fórmula de cada medida vem de metricas.yml.
    """
    return ",\n        ".join([
        f"{_m('admissoes', 'evento')} as admissoes",
        f"{_m('desligamentos', 'evento')} as desligamentos",
        f"coalesce({_m('saldo', 'evento')}, 0) as saldo",
        f"coalesce({_m('soma_salarios_admissao', 'evento')}, 0) as soma_salarios_admissao",
        f"{_m('qtd_salarios_admissao', 'evento')} as qtd_salarios_admissao",
    ])


_COLUNAS_MEDIDAS_EVENTO = _colunas_medidas_evento()
_COLUNAS_P4 = ",\n           ".join(
    f"{_m(n, 'agregado')} as {n}" for n in (
        "admissoes", "desligamentos", "saldo", "soma_salarios_admissao",
        "qtd_salarios_admissao", "salario_medio_admissao", "indice_fluxos_pareados_pct",
    )
)
_COLUNAS_P5 = ",\n           ".join(
    f"{_m(n, 'agregado')} as {n}" for n in (
        "admissoes", "desligamentos", "saldo", "soma_salarios_admissao",
        "qtd_salarios_admissao", "salario_medio_admissao",
    )
)


def _cte_base_setor_mensal(filtros: dict[str, Any], where_extra: str = "") -> str:
    """Gera a CTE `base` equivalente a `gold.fct_setor_mensal`, filtrando por CBO quando solicitado."""
    codigos_cbo = filtros.get("codigos_cbo")
    if not codigos_cbo:
        clausula = f"\n    {where_extra}" if where_extra else ""
        return f"select * from gold.fct_setor_mensal{clausula}"

    lista_cbo = ", ".join(f"'{str(c).zfill(6)}'" for c in codigos_cbo)
    condicoes = [
        "f.is_identificado",
        "f.is_centro_oeste",
        "f.ano between 2023 and 2026",
        f"f.codigo_cbo in ({lista_cbo})",
    ]
    if where_extra:
        limpo = re.sub(r"^\s*where\s+", "", where_extra.strip(), flags=re.IGNORECASE)
        if limpo:
            condicoes.append(limpo)
    where_sql = " and ".join(condicoes)
    return f"""select
        f.competencia, f.sigla_uf, f.codigo_secao,
        {_COLUNAS_MEDIDAS_EVENTO},
        {_m('salario_medio_admissao', 'evento')} as salario_medio_admissao
    from gold.fct_movimentacao f
    where {where_sql}
    group by f.competencia, f.sigla_uf, f.codigo_secao"""


def _gerar_sql_p1(filtros: dict[str, Any]) -> str:
    uf = filtros.get("sigla_uf", "DF")
    if uf not in ("DF", "GO", "MT", "MS"):
        uf = "DF"
    filtros["sigla_uf"] = uf
    clausulas_base: list[str] = []
    if "ano" in filtros and int(filtros["ano"]) in (2023, 2024, 2025, 2026):
        clausulas_base.append(f"year(competencia) = {int(filtros['ano'])}")
    if "codigo_secao" in filtros and str(filtros["codigo_secao"]).upper() in SECOES_CNAE_VALIDAS:
        clausulas_base.append(f"codigo_secao = '{str(filtros['codigo_secao']).upper()}'")
    where_base = f"where {' and '.join(clausulas_base)}" if clausulas_base else ""
    corpo_base = _cte_base_setor_mensal(filtros, where_base)
    return f"""with base as (
    {corpo_base}
), janela as (
    select (max(competencia) - interval '11 months')::date as inicio,
           max(competencia) as fim
    from base
), cobertura as (
    select count(distinct competencia) as competencias_disponiveis
    from base cross join janela
    where competencia between inicio and fim
), setores as (
    select codigo_secao,
           {_m('admissoes', 'agregado')} as admissoes,
           {_m('desligamentos', 'agregado')} as desligamentos,
           {_m('saldo', 'agregado')} as saldo
    from base cross join janela
    where sigla_uf = '{uf}' and codigo_secao <> 'Z'
      and competencia between inicio and fim
    group by codigo_secao
), secoes as (
    select distinct codigo_secao, descricao_secao from gold.dim_cnae
)
select s.*, d.descricao_secao,
       dense_rank() over (order by admissoes desc) as ranking_admissoes,
       dense_rank() over (order by desligamentos desc) as ranking_desligamentos,
       j.inicio, j.fim, c.competencias_disponiveis
from setores s
left join secoes d using (codigo_secao)
cross join janela j
cross join cobertura c
order by ranking_admissoes, codigo_secao"""


def _gerar_sql_p2(filtros: dict[str, Any]) -> str:
    clausulas_base: list[str] = []
    if "sigla_uf" in filtros and filtros["sigla_uf"] in ("DF", "GO", "MT", "MS"):
        clausulas_base.append(f"sigla_uf = '{filtros['sigla_uf']}'")
    if "ano" in filtros and int(filtros["ano"]) in (2023, 2024, 2025, 2026):
        clausulas_base.append(f"year(competencia) = {int(filtros['ano'])}")
    if "codigo_secao" in filtros and str(filtros["codigo_secao"]).upper() in SECOES_CNAE_VALIDAS:
        clausulas_base.append(f"codigo_secao = '{str(filtros['codigo_secao']).upper()}'")
    where_base = f"where {' and '.join(clausulas_base)}" if clausulas_base else ""
    corpo_base = _cte_base_setor_mensal(filtros, where_base)

    return f"""with base as (
    {corpo_base}
), competencias as (
    select distinct competencia from base
), calendario as (
    select c.competencia, c.ano, c.mes, p.competencia is not null as tem_dados
    from gold.dim_competencia c
    left join competencias p using (competencia)
    where c.competencia between (select min(competencia) from base)
                            and (select max(competencia) from base)
), anos_completos as (
    select ano from calendario
    group by ano having count(*) filter (where tem_dados) = 12
), grupos as (
    select distinct sigla_uf, codigo_secao from base
), serie as (
    select c.*, g.sigla_uf, g.codigo_secao,
           a.ano is not null as ano_completo_na_base,
           case when c.tem_dados then coalesce(b.admissoes, 0) end as admissoes,
           case when c.tem_dados then coalesce(b.desligamentos, 0) end as desligamentos,
           case when c.tem_dados then coalesce(b.saldo, 0) end as saldo
    from calendario c cross join grupos g
    left join base b using (competencia, sigla_uf, codigo_secao)
    left join anos_completos a on c.ano = a.ano
), resumo as (
    select sigla_uf, codigo_secao, mes,
           count(*) as anos_considerados,
           avg(admissoes) as media_admissoes_mes,
           avg(desligamentos) as media_desligamentos_mes,
           avg(saldo) as media_saldo_mes
    from serie where ano_completo_na_base
    group by sigla_uf, codigo_secao, mes
)
select s.*, coalesce(r.anos_considerados, 0) as anos_considerados,
       r.media_admissoes_mes, r.media_desligamentos_mes, r.media_saldo_mes
from serie s
left join resumo r using (sigla_uf, codigo_secao, mes)
order by sigla_uf, codigo_secao, competencia"""


def _gerar_sql_p3(filtros: dict[str, Any]) -> str:
    clausulas_base: list[str] = []
    if "sigla_uf" in filtros and filtros["sigla_uf"] in ("DF", "GO", "MT", "MS"):
        clausulas_base.append(f"sigla_uf = '{filtros['sigla_uf']}'")
    if "ano" in filtros and int(filtros["ano"]) in (2023, 2024, 2025, 2026):
        clausulas_base.append(f"year(competencia) = {int(filtros['ano'])}")
    where_base = f"where {' and '.join(clausulas_base)}" if clausulas_base else ""

    where_final = ""
    if "nivel" in filtros and filtros["nivel"] in ("mensal", "anual", "total"):
        where_final = f"where nivel = '{filtros['nivel']}'"

    codigos_cbo = filtros.get("codigos_cbo")
    codigo_secao = str(filtros.get("codigo_secao") or "").upper()
    tem_secao = codigo_secao in SECOES_CNAE_VALIDAS
    if not codigos_cbo and not tem_secao:
        corpo_base = f"""select *, year(competencia)::integer as ano
    from gold.fct_geografia_mensal
    {where_base}"""
    else:
        conds = [
            "f.is_identificado",
            "f.is_centro_oeste",
            "f.ano between 2023 and 2026",
        ]
        if codigos_cbo:
            lista_cbo = ", ".join(f"'{str(c).zfill(6)}'" for c in codigos_cbo)
            conds.append(f"f.codigo_cbo in ({lista_cbo})")
        if tem_secao:
            conds.append(f"f.codigo_secao = '{codigo_secao}'")
        if clausulas_base:
            conds.extend(clausulas_base)
        corpo_base = f"""select
        f.competencia, f.sigla_uf, f.is_capital,
        {_COLUNAS_MEDIDAS_EVENTO},
        year(f.competencia)::integer as ano
    from gold.fct_movimentacao f
    where {' and '.join(conds)}
    group by f.competencia, f.sigla_uf, f.is_capital"""

    return f"""with base as (
    {corpo_base}
), grupos as (
    select competencia, ano,
           case when grouping(sigla_uf) = 1 then 'Centro-Oeste' else sigla_uf end as recorte,
           case when grouping(competencia) = 0 then 'mensal'
                when grouping(ano) = 0 then 'anual' else 'total' end as nivel,
           is_capital,
           {_m('admissoes', 'agregado')} as admissoes,
           {_m('desligamentos', 'agregado')} as desligamentos,
           {_m('saldo', 'agregado')} as saldo,
           {_m('salario_medio_admissao', 'agregado')} as salario,
           {_m('qtd_salarios_admissao', 'agregado')} as n_salarios
    from base
    group by grouping sets (
        (competencia, sigla_uf, is_capital), (competencia, is_capital),
        (ano, sigla_uf, is_capital), (ano, is_capital),
        (sigla_uf, is_capital), (is_capital)
    )
), comparacao as (
    select nivel, competencia, ano, recorte,
           max(admissoes) filter (where is_capital) as admissoes_capital,
           max(admissoes) filter (where not is_capital) as admissoes_interior,
           max(desligamentos) filter (where is_capital) as desligamentos_capital,
           max(desligamentos) filter (where not is_capital) as desligamentos_interior,
           max(saldo) filter (where is_capital) as saldo_capital,
           max(saldo) filter (where not is_capital) as saldo_interior,
           max(salario) filter (where is_capital) as salario_capital,
           max(salario) filter (where not is_capital) as salario_interior,
           coalesce(max(n_salarios) filter (where is_capital), 0) as n_capital,
           coalesce(max(n_salarios) filter (where not is_capital), 0) as n_interior
    from grupos group by nivel, competencia, ano, recorte
)
select *,
       saldo_capital - saldo_interior as diferenca_saldo,
       salario_capital - salario_interior as diferenca_salario
from comparacao
{where_final}
order by nivel, competencia nulls last, ano nulls last, recorte"""


def _gerar_sql_p4(filtros: dict[str, Any]) -> str:
    clausulas_extra: list[str] = []
    if "sigla_uf" in filtros and filtros["sigla_uf"] in ("DF", "GO", "MT", "MS"):
        clausulas_extra.append(f"and sigla_uf = '{filtros['sigla_uf']}'")
    if "ano" in filtros and int(filtros["ano"]) in (2023, 2024, 2025, 2026):
        clausulas_extra.append(f"and year(competencia) = {int(filtros['ano'])}")
    where_extra = f"where codigo_secao <> 'Z' {' '.join(clausulas_extra)}".strip()
    corpo_base = _cte_base_setor_mensal(filtros, where_extra)

    return f"""with base as (
    {corpo_base}
), setores as (
    select codigo_secao,
           {_COLUNAS_P4}
    from base group by codigo_secao
), pares as (
    select * from setores
    where indice_fluxos_pareados_pct is not null and salario_medio_admissao is not null
), correlacao as (
    select count(*) as pares_validos,
           case when count(*) >= 3
                  and stddev_pop(indice_fluxos_pareados_pct) > 0
                  and stddev_pop(salario_medio_admissao) > 0
                then corr(indice_fluxos_pareados_pct, salario_medio_admissao)
           end as correlacao_pearson
    from pares
)
select s.*, c.pares_validos, c.correlacao_pearson
from setores s cross join correlacao c
order by codigo_secao"""


def _gerar_sql_p5(filtros: dict[str, Any]) -> str:
    clausulas_base: list[str] = []
    if "sigla_uf" in filtros and filtros["sigla_uf"] in ("DF", "GO", "MT", "MS"):
        clausulas_base.append(f"f.sigla_uf = '{filtros['sigla_uf']}'")
    if "ano" in filtros and int(filtros["ano"]) in (2023, 2024, 2025, 2026):
        clausulas_base.append(f"year(f.competencia) = {int(filtros['ano'])}")
    if "codigo_secao" in filtros and str(filtros["codigo_secao"]).upper() in SECOES_CNAE_VALIDAS:
        clausulas_base.append(f"f.codigo_secao = '{str(filtros['codigo_secao']).upper()}'")
    where_base = f"where {' and '.join(clausulas_base)}" if clausulas_base else ""

    where_eixo = ""
    if "eixo" in filtros and filtros["eixo"] in ("sexo", "raca_cor", "escolaridade", "faixa_etaria"):
        where_eixo = f"where eixo = '{filtros['eixo']}'"

    codigos_cbo = filtros.get("codigos_cbo")
    if not codigos_cbo:
        corpo_base = f"""select f.*, p.* exclude (id_perfil_demografico)
    from gold.fct_perfil_mensal f
    left join gold.dim_perfil_demografico p using (id_perfil_demografico)
    {where_base}"""
    else:
        lista_cbo = ", ".join(f"'{str(c).zfill(6)}'" for c in codigos_cbo)
        conds = [
            "f.is_identificado",
            "f.is_centro_oeste",
            "f.ano between 2023 and 2026",
            f"f.codigo_cbo in ({lista_cbo})",
        ]
        if clausulas_base:
            conds.extend(clausulas_base)
        corpo_base = f"""select
        f.sigla_uf, f.is_capital, f.codigo_secao,
        p.codigo_sexo, p.sexo,
        p.codigo_raca_cor, p.raca_cor,
        p.codigo_grau_instrucao, p.escolaridade,
        p.codigo_faixa_etaria, p.faixa_etaria,
        {_COLUNAS_MEDIDAS_EVENTO}
    from gold.fct_movimentacao f
    left join gold.dim_perfil_demografico p using (id_perfil_demografico)
    where {' and '.join(conds)}
    group by
        f.sigla_uf, f.is_capital, f.codigo_secao,
        p.codigo_sexo, p.sexo,
        p.codigo_raca_cor, p.raca_cor,
        p.codigo_grau_instrucao, p.escolaridade,
        p.codigo_faixa_etaria, p.faixa_etaria"""

    return f"""with base as (
    {corpo_base}
), eixos as (
    select b.sigla_uf, b.is_capital, b.codigo_secao,
           e.eixo, e.codigo_categoria, e.categoria,
           b.admissoes, b.desligamentos, b.saldo,
           b.soma_salarios_admissao, b.qtd_salarios_admissao
    from base b
    cross join lateral (values
        ('sexo', b.codigo_sexo, b.sexo),
        ('raca_cor', b.codigo_raca_cor, b.raca_cor),
        ('escolaridade', b.codigo_grau_instrucao, b.escolaridade),
        ('faixa_etaria', b.codigo_faixa_etaria, b.faixa_etaria)
    ) e(eixo, codigo_categoria, categoria)
), grupos as (
    select sigla_uf, is_capital, codigo_secao, eixo, codigo_categoria, categoria,
           {_COLUNAS_P5}
    from eixos group by sigla_uf, is_capital, codigo_secao, eixo, codigo_categoria, categoria
), referencias as (
    select *,
           {_m('admissoes', 'agregado', janela='recorte')} as admissoes_recorte,
           {_m('salario_medio_admissao', 'agregado', janela='recorte')} as salario_medio_recorte
    from grupos
    window recorte as (partition by sigla_uf, is_capital, codigo_secao, eixo)
)
select *,
       100.0 * admissoes / nullif(admissoes_recorte, 0) as participacao_admissoes_pct,
       salario_medio_admissao - salario_medio_recorte as diferenca_salarial,
       100.0 * (salario_medio_admissao - salario_medio_recorte)
           / nullif(salario_medio_recorte, 0) as diferenca_salarial_pct
from referencias
{where_eixo}
order by sigla_uf, is_capital, codigo_secao, eixo, codigo_categoria"""


def _detectar_operacao_semantica(norm: str) -> dict[str, Any] | None:
    """Identifica a operação analítica (ranking, série temporal, comparação ou total) na pergunta."""
    match_top = re.search(r"\btop\s*(\d{1,2})\b", norm) or re.search(
        r"\b(\d{1,2}|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez)\s+"
        r"(?:maiores|menores|primeir[oa]s|ultim[oa]s|setores|secoes|estados|ufs|meses|anos|categorias|profissoes|cargos|ocupacoes|cbos)\b",
        norm,
    )
    limite: int | None = None
    if match_top:
        bruto_n = match_top.group(1)
        limite = NUMEROS_POR_EXTENSO.get(bruto_n) or int(bruto_n)
        limite = max(1, min(limite, 25))

    if re.search(r"\b(evolucao|evoluiu|evoluiram|evoluindo|ao longo|tendencia|historico|serie|subiu|caiu|aumentou|diminuiu|melhorou|piorou|variacao|variou|mudou)\b", norm):
        tendencia_anual = bool(
            re.search(r"\b(subiu|caiu|aumentou|diminuiu|melhorou|piorou|evoluiram)\b", norm)
            and not re.search(r"\b(mes|meses|mensal)\b", norm)
        )
        return {
            "tipo": "serie",
            "direcao": "asc",
            "limite": None,
            "completo": True,
            "comparar": False,
            "tendencia_anual": tendencia_anual,
        }

    menor = bool(re.search(r"\b(menor|menores|minimo|minima|minimos|minimas|mais baix[oa]s?|pior|piores|menos)\b", norm))
    maior = bool(re.search(r"\b(maior|maiores|maximo|maxima|maximos|maximas|mais alt[oa]s?|melhor|melhores|lider|lidera|lideram|recorde|pico|topo|top|mais|primeir[oa]s)\b", norm))
    if menor or maior or limite is not None:
        return {"tipo": "ranking", "direcao": "asc" if menor else "desc", "limite": limite, "completo": False, "comparar": False}

    if re.search(r"\b(ranking|rank|ordene|ordenar|ordenad[oa]s?|classificacao|compare|comparar|comparacao|comparativo|versus|vs|por)\b", norm):
        comparar = bool(re.search(r"\b(compare|comparar|comparacao|comparativo|versus|vs)\b", norm))
        return {"tipo": "ranking", "direcao": "desc", "limite": None, "completo": True, "comparar": comparar}

    if re.search(r"\b(quant[oa]s|total|soma|somam|somaram|qual|quais|quanto|mostre|mostrar|informe|informar|calcule|calcular|exiba|exibir|panorama|resumo|visao geral|situacao|cenario|como esta)\b", norm):
        return {"tipo": "total", "direcao": "desc", "limite": None, "completo": False, "comparar": False}

    return None


def planejar_consulta_semantica(
    pergunta: str,
    filtros: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Planeja consulta livre usando o vocabulário oficial da camada semântica (`metricas.yml`).

    Suporta todas as dimensões do catálogo semântico mais o ranking oficial por ocupação CBO
    (`codigo_cbo`, exclusivo do banco Gold interno com limiar estatístico >= 5).
    """
    norm = normalizar_texto(pergunta)
    if not norm:
        return None
    filtros_efetivos = dict(filtros) if filtros is not None else _extrair_filtros_pergunta(pergunta)
    operacao = _detectar_operacao_semantica(norm)
    anos_comparados = filtros_efetivos.get("anos") if isinstance(filtros_efetivos.get("anos"), list) and len(filtros_efetivos["anos"]) >= 2 else None
    ufs_comparadas = filtros_efetivos.get("ufs") if isinstance(filtros_efetivos.get("ufs"), list) and len(filtros_efetivos["ufs"]) >= 2 else None

    cat_metricas = _catalogo_metricas()
    cat_dims = _catalogo_dimensoes()

    metricas_casadas = [
        m for m in cat_metricas.values()
        if m.sinonimos and _contem_termo(norm, tuple(normalizar_texto(s) for s in m.sinonimos))
    ]
    nomes_casados = {m.nome for m in metricas_casadas}
    # Admissões + desligamentos juntos pertencem ao ranking duplo (P1) ou série dupla (P2).
    if "admissoes" in nomes_casados and "desligamentos" in nomes_casados:
        return None

    filtradas = {d for d in ("sigla_uf", "codigo_secao", "ano") if filtros_efetivos.get(d)}
    citadas = [
        d for d in cat_dims.values()
        if d.nome not in filtradas
        and _contem_termo(norm, tuple(normalizar_texto(s) for s in d.sinonimos))
    ]
    pediu_dim_cbo = _contem_termo(norm, TERMOS_DIMENSAO_OCUPACAO) and _extrair_termo_ocupacao(pergunta) is None
    pediu_municipio = _contem_termo(norm, ("cidade", "cidades", "municipio", "municipios"))
    capital_nomeada = _detectar_capital_nomeada(norm)
    pediu_panorama = _contem_termo(norm, ("panorama", "resumo", "visao geral", "situacao", "cenario", "como esta", "mercado de trabalho"))

    if operacao is None and ufs_comparadas:
        operacao = {"tipo": "ranking", "direcao": "desc", "limite": None, "completo": True, "comparar": True}
    elif operacao is None and anos_comparados:
        operacao = {"tipo": "serie", "direcao": "asc", "limite": None, "completo": True, "comparar": True}
    elif operacao is None and metricas_casadas and (filtradas or capital_nomeada):
        operacao = {"tipo": "total", "direcao": "desc", "limite": None, "completo": False, "comparar": False}
    if operacao is None:
        return None

    comparativo_multi = False
    if metricas_casadas:
        metricas_casadas.sort(
            key=lambda m: PRIORIDADE_METRICA_SEMANTICA.index(m.nome)
            if m.nome in PRIORIDADE_METRICA_SEMANTICA
            else 99
        )
        metrica = metricas_casadas[0]
    elif (
        ufs_comparadas
        or anos_comparados
        or ((operacao.get("comparar") or operacao["tipo"] == "ranking") and (citadas or pediu_dim_cbo))
        or (operacao["tipo"] == "total" and pediu_panorama)
    ):
        metrica = cat_metricas["saldo"]
        comparativo_multi = True
    elif operacao["tipo"] == "serie" and _contem_termo(norm, ("emprego", "empregos")):
        metrica = cat_metricas["saldo"]
    else:
        return None

    dimensao_nome: str | None = None
    dimensao_label: str | None = None
    dimensao_implicita = False
    municipio_agrupado_uf = False

    if ufs_comparadas:
        operacao = {**operacao, "tipo": "ranking", "completo": True, "comparar": True, "comparativo_ufs": True}
        dimensao_nome = "sigla_uf"
        dimensao_label = cat_dims["sigla_uf"].label
    elif anos_comparados:
        operacao = {**operacao, "tipo": "serie", "completo": True, "comparativo_anos": True}
        dimensao_nome = "ano"
        dimensao_label = cat_dims["ano"].label
    elif operacao["tipo"] == "serie":
        usa_ano = any(c.nome == "ano" for c in citadas) or (bool(operacao.get("tendencia_anual")) and not filtros_efetivos.get("ano"))
        dim_escolhida = cat_dims["ano" if usa_ano else "competencia"]
        dimensao_nome = dim_escolhida.nome
        dimensao_label = dim_escolhida.label
    elif operacao["tipo"] == "ranking":
        if pediu_dim_cbo:
            dimensao_nome = "codigo_cbo"
            dimensao_label = "Ocupação (CBO 2002)"
        elif pediu_municipio and not capital_nomeada and not citadas:
            dimensao_nome = "sigla_uf"
            dimensao_label = cat_dims["sigla_uf"].label
            municipio_agrupado_uf = True
        elif citadas:
            dim_escolhida = next((c for c in citadas if c.eixo), citadas[0])
            dimensao_nome = dim_escolhida.nome
            dimensao_label = dim_escolhida.label
        else:
            padrao = next((n for n in ORDEM_DIMENSOES_PADRAO_SEMANTICA if n not in filtradas), "codigo_secao")
            dimensao_nome = padrao
            dimensao_label = cat_dims[padrao].label
            dimensao_implicita = True

    if operacao["tipo"] != "total" and not dimensao_nome:
        return None
    if operacao.get("completo") and not operacao.get("comparativo_anos") and not operacao.get("comparativo_ufs") and dimensao_nome in ("competencia", "ano"):
        operacao = {**operacao, "tipo": "serie"}

    usar_is_capital = (
        capital_nomeada is not None
        and not ufs_comparadas
        and dimensao_nome != "is_capital"
        and not _contem_termo(norm, ("interior",))
    )

    return {
        "metrica": metrica,
        "operacao": operacao,
        "dimensao": dimensao_nome,
        "dimensao_label": dimensao_label,
        "dimensao_implicita": dimensao_implicita,
        "municipio_agrupado_uf": municipio_agrupado_uf,
        "comparativo_multi_metrica": comparativo_multi,
        "capital_nomeada": capital_nomeada[1] if usar_is_capital else None,
        "usar_is_capital": usar_is_capital,
    }


def _gerar_sql_consulta_semantica(plano: dict[str, Any], filtros: dict[str, Any]) -> str:
    """Compila SQL auditável na camada Gold para uma consulta planejada via camada semântica."""
    metrica = plano["metrica"]
    operacao = plano["operacao"]
    dim = plano["dimensao"]
    direcao = "asc" if operacao.get("direcao") == "asc" else "desc"
    limite = operacao.get("limite")
    if operacao["tipo"] == "ranking" and not operacao.get("completo"):
        limite = limite or (10 if dim == "codigo_cbo" else 5)

    uf = filtros.get("sigla_uf") if filtros.get("sigla_uf") in ("DF", "GO", "MT", "MS") else None
    ufs_lista = [
        u for u in (filtros.get("ufs") or [])
        if u in ("DF", "GO", "MT", "MS")
    ]
    ano = int(filtros["ano"]) if filtros.get("ano") and int(filtros["ano"]) in (2023, 2024, 2025, 2026) else None
    anos_lista = [
        int(a) for a in (filtros.get("anos") or [])
        if int(a) in (2023, 2024, 2025, 2026)
    ]
    secao = str(filtros.get("codigo_secao") or "").upper()
    if secao not in SECOES_CNAE_VALIDAS:
        secao = ""
    codigos_cbo = [str(c).zfill(6) for c in (filtros.get("codigos_cbo") or []) if str(c).strip()]
    usar_capital = bool(plano.get("usar_is_capital"))

    # Escolhe a fonte mais rápida e exata da camada Gold:
    # - Ranking de ocupações (codigo_cbo), filtro CBO, ou combinação is_capital + codigo_secao -> gold.fct_movimentacao
    # - Dimensão/filtro codigo_secao (sem is_capital/CBO) -> gold.fct_setor_mensal
    # - Demais dimensões geográficas/temporais/totais -> gold.fct_geografia_mensal
    precisa_eventos = (
        dim == "codigo_cbo"
        or bool(codigos_cbo)
        or (usar_capital and (dim == "codigo_secao" or bool(secao)))
    )
    if precisa_eventos:
        origem = "evento"
        tabela = "gold.fct_movimentacao"
        alias = "f"
        conds = [
            "f.is_identificado",
            "f.is_centro_oeste",
            "f.ano between 2023 and 2026",
        ]
        if uf:
            conds.append(f"f.sigla_uf = '{uf}'")
        elif ufs_lista:
            lista_ufs = ", ".join(f"'{u}'" for u in ufs_lista)
            conds.append(f"f.sigla_uf in ({lista_ufs})")
        if ano:
            conds.append(f"f.ano = {ano}")
        elif anos_lista:
            conds.append(f"f.ano in ({', '.join(str(a) for a in anos_lista)})")
        if secao:
            conds.append(f"f.codigo_secao = '{secao}'")
        if usar_capital:
            conds.append("f.is_capital")
        if codigos_cbo:
            lista_cbo = ", ".join(f"'{c}'" for c in codigos_cbo)
            conds.append(f"f.codigo_cbo in ({lista_cbo})")
    else:
        origem = "agregado"
        usa_setor = dim == "codigo_secao" or bool(secao)
        tabela = "gold.fct_setor_mensal" if usa_setor else "gold.fct_geografia_mensal"
        alias = "s" if usa_setor else "g"
        conds = []
        if uf:
            conds.append(f"{alias}.sigla_uf = '{uf}'")
        elif ufs_lista:
            lista_ufs = ", ".join(f"'{u}'" for u in ufs_lista)
            conds.append(f"{alias}.sigla_uf in ({lista_ufs})")
        if ano:
            conds.append(f"year({alias}.competencia) = {ano}")
        elif anos_lista:
            conds.append(f"year({alias}.competencia) in ({', '.join(str(a) for a in anos_lista)})")
        if secao:
            conds.append(f"{alias}.codigo_secao = '{secao}'")
        if usar_capital and not usa_setor:
            conds.append(f"{alias}.is_capital")

    if dim == "codigo_secao":
        conds.append(f"{alias}.codigo_secao <> 'Z'")

    metricas_agregado = ",\n        ".join([
        f"coalesce({_m('admissoes', 'agregado')}, 0) as admissoes",
        f"coalesce({_m('desligamentos', 'agregado')}, 0) as desligamentos",
        f"coalesce({_m('saldo', 'agregado')}, 0) as saldo",
        f"coalesce({_m('qtd_salarios_admissao', 'agregado')}, 0) as qtd_salarios_admissao",
        f"{_m('salario_medio_admissao', 'agregado')} as salario_medio_admissao",
        f"{_m('indice_fluxos_pareados_pct', 'agregado')} as indice_fluxos_pareados_pct",
    ])
    where_sql = f"where {' and '.join(conds)}" if conds else ""

    if operacao["tipo"] == "total" or dim is None:
        if precisa_eventos:
            return f"""with base as (
    select
        1 as grupo,
        {_COLUNAS_MEDIDAS_EVENTO}
    from gold.fct_movimentacao f
    {where_sql}
    group by 1
)
select
    'Total no recorte' as rotulo,
    {metricas_agregado}
from base"""
        return f"""select
        'Total no recorte' as rotulo,
        {metricas_agregado}
from {tabela} {alias}
{where_sql}"""

    if dim == "codigo_cbo":
        conds_cbo = conds + ["c.is_cadastro_oficial"]
        conds_sal = conds + ["f.saldo_movimentacao = 1", "f.salario_valido"]
        having_sql = (
            "having qtd_salarios_admissao >= 5"
            if metrica.nome == "salario_medio_admissao"
            else "having admissoes + desligamentos >= 5"
        )
        limit_sql = f"\nlimit {int(limite)}" if limite else ""
        return f"""with base as (
    select
        c.codigo_cbo as chave,
        c.codigo_cbo || ' — ' || c.titulo_ocupacao as rotulo,
        {_COLUNAS_MEDIDAS_EVENTO}
    from gold.fct_movimentacao f
    join gold.dim_cbo c on f.codigo_cbo = c.codigo_cbo
    where {' and '.join(conds_cbo)}
    group by c.codigo_cbo, c.titulo_ocupacao
), salarios_cbo as (
    select
        f.codigo_cbo as chave,
        count(f.id_movimentacao) as qtd_sal_dist,
        quantile_cont(f.salario_mensal, 0.50) as salario_mediano,
        max(f.salario_mensal) as salario_maximo
    from gold.fct_movimentacao f
    where {' and '.join(conds_sal)}
    group by f.codigo_cbo
    -- Mediana e máximo de menos de 5 salários revelariam salários individuais.
    having count(f.id_movimentacao) >= 5
), grupos as (
    select
        chave,
        rotulo,
        {metricas_agregado}
    from base
    group by chave, rotulo
    {having_sql}
)
select
    g.chave, g.rotulo, g.admissoes, g.desligamentos, g.saldo,
    g.qtd_salarios_admissao, g.salario_medio_admissao, g.indice_fluxos_pareados_pct,
    s.salario_mediano, s.salario_maximo
from grupos g
left join salarios_cbo s on g.chave = s.chave
where g.{metrica.nome} is not null
order by g.{metrica.nome} {direcao}, g.admissoes desc, g.chave asc{limit_sql}"""

    if dim == "codigo_secao":
        limit_sql = f"\nlimit {int(limite)}" if limite else ""
        if precisa_eventos:
            cte_grupos = f"""base as (
    select
        f.codigo_secao as chave,
        {_COLUNAS_MEDIDAS_EVENTO}
    from gold.fct_movimentacao f
    {where_sql}
    group by f.codigo_secao
), grupos as (
    select
        chave,
        {metricas_agregado}
    from base
    group by chave
)"""
        else:
            cte_grupos = f"""grupos as (
    select
        {alias}.codigo_secao as chave,
        {metricas_agregado}
    from {tabela} {alias}
    {where_sql}
    group by {alias}.codigo_secao
)"""
        return f"""with {cte_grupos}, secoes as (
    select distinct codigo_secao, descricao_secao from gold.dim_cnae
)
select
    g.chave,
    g.chave || ' — ' || coalesce(d.descricao_secao, g.chave) as rotulo,
    g.admissoes,
    g.desligamentos,
    g.saldo,
    g.qtd_salarios_admissao,
    g.salario_medio_admissao,
    g.indice_fluxos_pareados_pct
from grupos g
left join secoes d on g.chave = d.codigo_secao
where g.{metrica.nome} is not null
order by g.{metrica.nome} {direcao}, g.admissoes desc, g.chave asc{limit_sql}"""

    if dim == "sigla_uf":
        chave_expr = f"{alias}.sigla_uf"
        rotulo_expr = f"{alias}.sigla_uf"
    elif dim == "is_capital":
        chave_expr = f"case when {alias}.is_capital then 'capital' else 'interior' end"
        rotulo_expr = f"case when {alias}.is_capital then 'Capitais' else 'Interior' end"
    elif dim == "competencia":
        chave_expr = f"strftime({alias}.competencia, '%Y-%m')"
        rotulo_expr = f"strftime({alias}.competencia, '%Y-%m')"
    elif dim == "ano":
        chave_expr = f"cast(year({alias}.competencia) as varchar)"
        rotulo_expr = f"cast(year({alias}.competencia) as varchar)"
    else:
        raise ValueError(f"Dimensão semântica não suportada no gerador SQL: {dim!r}")

    ordem_sql = (
        "order by chave asc"
        if operacao["tipo"] == "serie"
        else f"order by {metrica.nome} {direcao}, admissoes desc, chave asc"
    )
    limit_sql = f"\nlimit {int(limite)}" if (limite and operacao["tipo"] != "serie") else ""

    if precisa_eventos:
        return f"""with base as (
    select
        {chave_expr} as chave,
        {rotulo_expr} as rotulo,
        {_COLUNAS_MEDIDAS_EVENTO}
    from gold.fct_movimentacao f
    {where_sql}
    group by 1, 2
), grupos as (
    select
        chave,
        rotulo,
        {metricas_agregado}
    from base
    group by chave, rotulo
)
select
    chave, rotulo, admissoes, desligamentos, saldo,
    qtd_salarios_admissao, salario_medio_admissao, indice_fluxos_pareados_pct
from grupos
where {metrica.nome} is not null
{ordem_sql}{limit_sql}"""

    return f"""with grupos as (
    select
        {chave_expr} as chave,
        {rotulo_expr} as rotulo,
        {metricas_agregado}
    from {tabela} {alias}
    {where_sql}
    group by 1, 2
)
select
    chave, rotulo, admissoes, desligamentos, saldo,
    qtd_salarios_admissao, salario_medio_admissao, indice_fluxos_pareados_pct
from grupos
where {metrica.nome} is not null
{ordem_sql}{limit_sql}"""


def _detectar_distribuicao_salarial(
    pergunta: str,
    filtros: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Detecta perguntas sobre extremos salariais (MAX/MIN válidos) ou distribuição (mediana, percentis).

    Diferencia pedidos explícitos de salário absoluto, registrado, mediana ou percentis dos pedidos padrão
    de média salarial por grupo, mantendo paridade integral com a camada semântica e o canal público.
    """
    norm = normalizar_texto(pergunta)
    if not norm:
        return None

    menciona_salario = bool(
        re.search(r"\b(salario|salarios|salarial|salariais|remuneracao|remuneracoes|renda|ganho|ganhos)\b", norm)
    )
    pede_percentil = bool(
        re.search(
            r"\b(mediana|mediano|medianos|percentil|percentis|quantil|quantis|quartil|quartis|"
            r"distribuicao\s+(?:salarial|de\s+salarios?|dos\s+salarios?)|p10|p25|p50|p75|p90|p95|p99)\b",
            norm,
        )
    )
    rejeita_media = bool(
        re.search(
            r"\b(nao\s+(?:quero\s+(?:saber\s+)?)?(?:o\s+|a\s+)?(?:maior\s+|menor\s+)?(?:salario\s+)?medi[oa]|"
            r"sem\s+(?:ser\s+)?(?:o\s+|a\s+)?(?:salario\s+)?medi[oa]|"
            r"fora\s+(?:o\s+|a\s+)?medi[oa]|alem\s+da\s+media)\b",
            norm,
        )
    )
    pede_extremo_absoluto = bool(
        re.search(
            r"\b(extremos?\s+salaria(?:l|is)|teto\s+salarial|piso\s+salarial|"
            r"(?:maior|menor|maximo|minimo)\s+(?:valor\s+(?:de\s+|do\s+)?)?salario\s+"
            r"(?:absoluto|registrado|individual|isolado|real|pago|declarado|efetivo|bruto|valido|exato|"
            r"de\s+verdade|ja\s+(?:foi\s+)?(?:pago|registrado|declarado|recebido)|"
            r"que\s+(?:ja\s+)?(?:foi\s+)?(?:pago|registrado|declarado|recebido|contratado|admitido|alguem|existe)|"
            r"da\s+base|na\s+base|do\s+banco|no\s+banco|no\s+caged|do\s+caged)|"
            r"salario\s+(?:maximo|minimo)\s+(?:absoluto|registrado|individual|real|pago|valido|da\s+base|no\s+caged)|"
            r"salario\s+absoluto|salario\s+real\s+(?:mais\s+alto|mais\s+baixo|maximo|minimo))\b",
            norm,
        )
    )

    if not (pede_percentil or (menciona_salario and (rejeita_media or pede_extremo_absoluto))):
        return None
    if pede_percentil and not menciona_salario and not re.search(
        r"\b(mediana|percentil|percentis|p90|p95|p99)\b", norm
    ):
        return None

    filtros_efetivos = dict(filtros) if filtros is not None else _extrair_filtros_pergunta(pergunta)
    capital_nomeada = _detectar_capital_nomeada(norm)
    ufs_comparadas = (
        filtros_efetivos.get("ufs")
        if isinstance(filtros_efetivos.get("ufs"), list) and len(filtros_efetivos["ufs"]) >= 2
        else None
    )
    anos_comparados = (
        filtros_efetivos.get("anos")
        if isinstance(filtros_efetivos.get("anos"), list) and len(filtros_efetivos["anos"]) >= 2
        else None
    )

    pediu_min = bool(re.search(r"\b(menor|menores|minimo|minima|piso|mais\s+baix[oa])\b", norm))
    pediu_max = bool(re.search(r"\b(maior|maiores|maximo|maxima|teto|mais\s+alt[oa])\b", norm))
    if pediu_min and not pediu_max:
        foco = "minimo"
    elif re.search(r"\b(mediana|mediano|medianos|p50)\b", norm) and not pediu_max and not pediu_min:
        foco = "mediana"
    elif pede_percentil and not pediu_max and not pediu_min:
        foco = "percentil"
    else:
        foco = "maximo"

    termo_ocupacao = _extrair_termo_ocupacao(pergunta)
    agrupamento: str | None = None
    agrupamento_label: str | None = None
    if termo_ocupacao is None:
        if _contem_termo(norm, TERMOS_DIMENSAO_OCUPACAO):
            agrupamento = "codigo_cbo"
            agrupamento_label = "Ocupação (CBO 2002)"
        elif not filtros_efetivos.get("codigo_secao") and _contem_termo(
            norm, ("setor", "setores", "secao", "secoes", "cnae", "ramo", "segmento")
        ):
            agrupamento = "codigo_secao"
            agrupamento_label = "Seção CNAE"
        elif not filtros_efetivos.get("sigla_uf") and (
            ufs_comparadas or _contem_termo(norm, ("uf", "ufs", "estado", "estados"))
        ):
            agrupamento = "sigla_uf"
            agrupamento_label = "UF"
        elif not filtros_efetivos.get("ano") and (
            anos_comparados or re.search(r"\b(por\s+ano|cada\s+ano|anos)\b", norm)
        ):
            agrupamento = "ano"
            agrupamento_label = "Ano"
        else:
            termo_ocupacao = _extrair_sujeito_ocupacao_aberto(pergunta)

    match_top = re.search(r"\btop\s*(\d{1,2})\b", norm) or re.search(
        r"\b(\d{1,2}|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez)\s+"
        r"(?:maiores|menores|profissoes|cargos|ocupacoes|setores|secoes|estados|ufs)\b",
        norm,
    )
    limite: int | None = None
    if match_top:
        bruto_n = match_top.group(1)
        limite = max(1, min(NUMEROS_POR_EXTENSO.get(bruto_n) or int(bruto_n), 25))

    usar_is_capital = (
        capital_nomeada is not None
        and not ufs_comparadas
        and agrupamento != "sigla_uf"
        and not _contem_termo(norm, ("interior",))
    )

    return {
        "foco": foco,
        "agrupamento": agrupamento,
        "agrupamento_label": agrupamento_label,
        "limite": limite or (10 if agrupamento == "codigo_cbo" else 20),
        "capital_nomeada": capital_nomeada[1] if usar_is_capital else None,
        "usar_is_capital": usar_is_capital,
        "termo_ocupacao": termo_ocupacao,
    }


def _gerar_sql_distribuicao_salarial(plano: dict[str, Any], filtros: dict[str, Any]) -> str:
    """Compila SQL agregado na Gold para extremos (MAX/MIN válidos) e quantis (P10..P99) salariais."""
    teto = _salario_maximo_valido()
    agrupamento = plano.get("agrupamento")
    foco = plano.get("foco", "maximo")
    limite = int(plano.get("limite") or 10)

    conds = [
        "f.is_identificado",
        "f.is_centro_oeste",
        "f.ano between 2023 and 2026",
        "f.saldo_movimentacao = 1",
        "f.salario_valido",
    ]
    uf = filtros.get("sigla_uf") if filtros.get("sigla_uf") in ("DF", "GO", "MT", "MS") else None
    ufs_lista = [u for u in (filtros.get("ufs") or []) if u in ("DF", "GO", "MT", "MS")]
    ano = int(filtros["ano"]) if filtros.get("ano") and int(filtros["ano"]) in (2023, 2024, 2025, 2026) else None
    anos_lista = [int(a) for a in (filtros.get("anos") or []) if int(a) in (2023, 2024, 2025, 2026)]
    secao = str(filtros.get("codigo_secao") or "").upper()
    if secao not in SECOES_CNAE_VALIDAS:
        secao = ""
    codigos_cbo = [str(c).zfill(6) for c in (filtros.get("codigos_cbo") or []) if str(c).strip()]
    usar_capital = bool(plano.get("usar_is_capital"))

    if uf:
        conds.append(f"f.sigla_uf = '{uf}'")
    elif ufs_lista:
        lista_ufs = ", ".join(f"'{u}'" for u in ufs_lista)
        conds.append(f"f.sigla_uf in ({lista_ufs})")
    if ano:
        conds.append(f"f.ano = {ano}")
    elif anos_lista:
        conds.append(f"f.ano in ({', '.join(str(a) for a in anos_lista)})")
    if secao:
        conds.append(f"f.codigo_secao = '{secao}'")
    if usar_capital:
        conds.append("f.is_capital")
    if codigos_cbo:
        lista_cbo = ", ".join(f"'{c}'" for c in codigos_cbo)
        conds.append(f"f.codigo_cbo in ({lista_cbo})")

    colunas_dist = (
        "count(f.id_movimentacao) as qtd_salarios_validos,\n"
        "        min(f.salario_mensal) as salario_minimo,\n"
        "        quantile_cont(f.salario_mensal, 0.10) as salario_p10,\n"
        "        quantile_cont(f.salario_mensal, 0.50) as salario_mediano,\n"
        f"        {_m('salario_medio_admissao', 'evento')} as salario_medio_admissao,\n"
        "        quantile_cont(f.salario_mensal, 0.90) as salario_p90,\n"
        "        quantile_cont(f.salario_mensal, 0.95) as salario_p95,\n"
        "        quantile_cont(f.salario_mensal, 0.99) as salario_p99,\n"
        "        max(f.salario_mensal) as salario_maximo,\n"
        f"        sum(case when f.salario_mensal >= {teto} then 1 else 0 end) as qtd_no_teto"
    )

    if agrupamento is None:
        return f"""with base as (
    select
        1 as grupo,
        {colunas_dist}
    from gold.fct_movimentacao f
    where {' and '.join(conds)}
    group by 1
    -- Como nos agrupamentos: com menos de 5 salários, MIN/MAX/quantis seriam individuais.
    having count(f.id_movimentacao) >= 5
)
select
    'Distribuição no recorte' as rotulo,
    qtd_salarios_validos,
    salario_minimo,
    salario_p10,
    salario_mediano,
    salario_medio_admissao,
    salario_p90,
    salario_p95,
    salario_p99,
    salario_maximo,
    qtd_no_teto
from base"""

    if agrupamento == "ano":
        ordem_sql = "order by chave asc"
    elif foco == "minimo":
        ordem_sql = "order by salario_minimo asc, salario_mediano asc, qtd_salarios_validos desc, chave asc"
    elif foco == "mediana":
        ordem_sql = "order by salario_mediano desc, salario_medio_admissao desc, qtd_salarios_validos desc, chave asc"
    elif foco == "percentil":
        ordem_sql = "order by salario_p99 desc, salario_p95 desc, salario_mediano desc, chave asc"
    else:
        ordem_sql = "order by salario_maximo desc, salario_p99 desc, salario_mediano desc, chave asc"

    if agrupamento == "codigo_cbo":
        conds_cbo = conds + ["c.is_cadastro_oficial"]
        return f"""with base as (
    select
        c.codigo_cbo as chave,
        c.codigo_cbo || ' — ' || c.titulo_ocupacao as rotulo,
        {colunas_dist}
    from gold.fct_movimentacao f
    join gold.dim_cbo c on f.codigo_cbo = c.codigo_cbo
    where {' and '.join(conds_cbo)}
    group by c.codigo_cbo, c.titulo_ocupacao
    having count(f.id_movimentacao) >= 5
)
select
    chave, rotulo, qtd_salarios_validos, salario_minimo, salario_p10,
    salario_mediano, salario_medio_admissao, salario_p90, salario_p95,
    salario_p99, salario_maximo, qtd_no_teto
from base
{ordem_sql}
limit {limite}"""

    if agrupamento == "codigo_secao":
        conds_sec = conds + ["f.codigo_secao <> 'Z'"]
        return f"""with base as (
    select
        f.codigo_secao as chave,
        {colunas_dist}
    from gold.fct_movimentacao f
    where {' and '.join(conds_sec)}
    group by f.codigo_secao
    having count(f.id_movimentacao) >= 5
), secoes as (
    select distinct codigo_secao, descricao_secao from gold.dim_cnae
)
select
    b.chave,
    b.chave || ' — ' || coalesce(d.descricao_secao, b.chave) as rotulo,
    b.qtd_salarios_validos, b.salario_minimo, b.salario_p10,
    b.salario_mediano, b.salario_medio_admissao, b.salario_p90, b.salario_p95,
    b.salario_p99, b.salario_maximo, b.qtd_no_teto
from base b
left join secoes d on b.chave = d.codigo_secao
{ordem_sql}"""

    if agrupamento == "sigla_uf":
        chave_expr = "f.sigla_uf"
    else:
        chave_expr = "cast(f.ano as varchar)"

    return f"""with base as (
    select
        {chave_expr} as chave,
        {chave_expr} as rotulo,
        {colunas_dist}
    from gold.fct_movimentacao f
    where {' and '.join(conds)}
    group by 1, 2
    having count(f.id_movimentacao) >= 5
)
select
    chave, rotulo, qtd_salarios_validos, salario_minimo, salario_p10,
    salario_mediano, salario_medio_admissao, salario_p90, salario_p95,
    salario_p99, salario_maximo, qtd_no_teto
from base
{ordem_sql}"""


def _gerar_sql_cbo(codigos_cbo: list[str], filtros: dict[str, Any]) -> str:
    lista_sql = ", ".join(f"'{c.zfill(6)}'" for c in codigos_cbo)
    clausulas_f = [
        "f.is_identificado",
        "f.is_centro_oeste",
        "f.ano between 2023 and 2026",
    ]
    if "sigla_uf" in filtros and filtros["sigla_uf"] in ("DF", "GO", "MT", "MS"):
        clausulas_f.append(f"f.sigla_uf = '{filtros['sigla_uf']}'")
    if "ano" in filtros and int(filtros["ano"]) in (2023, 2024, 2025, 2026):
        clausulas_f.append(f"f.ano = {int(filtros['ano'])}")
    if "codigo_secao" in filtros and str(filtros["codigo_secao"]).upper() in SECOES_CNAE_VALIDAS:
        clausulas_f.append(f"f.codigo_secao = '{str(filtros['codigo_secao']).upper()}'")
    cond_f = " and ".join(clausulas_f)

    ordem_cbo_sql = " ".join(
        f"when '{c.zfill(6)}' then {idx}" for idx, c in enumerate(codigos_cbo)
    )

    return f"""with resumo as (
    select
        c.codigo_cbo,
        c.titulo_ocupacao,
        c.is_cadastro_oficial,
        coalesce({_m('admissoes', 'evento')}, 0) as admissoes,
        coalesce({_m('desligamentos', 'evento')}, 0) as desligamentos,
        coalesce({_m('saldo', 'evento')}, 0) as saldo,
        coalesce({_m('qtd_salarios_admissao', 'evento')}, 0) as qtd_salarios_admissao,
        {_m('salario_medio_admissao', 'evento')} as salario_medio_admissao
    from gold.dim_cbo c
    left join gold.fct_movimentacao f
        on c.codigo_cbo = f.codigo_cbo
       and {cond_f}
    where c.codigo_cbo in ({lista_sql})
    group by c.codigo_cbo, c.titulo_ocupacao, c.is_cadastro_oficial
), salarios_cbo as (
    select
        f.codigo_cbo,
        count(f.id_movimentacao) as qtd_sal_dist,
        quantile_cont(f.salario_mensal, 0.50) as salario_mediano,
        max(f.salario_mensal) as salario_maximo
    from gold.fct_movimentacao f
    where {cond_f}
      and f.codigo_cbo in ({lista_sql})
      and f.saldo_movimentacao = 1
      and f.salario_valido
    group by f.codigo_cbo
    having count(f.id_movimentacao) >= 5
)
select
    r.codigo_cbo,
    r.titulo_ocupacao,
    r.is_cadastro_oficial,
    r.admissoes,
    r.desligamentos,
    r.saldo,
    r.qtd_salarios_admissao,
    r.salario_medio_admissao,
    s.salario_mediano,
    s.salario_maximo
from resumo r
left join salarios_cbo s on r.codigo_cbo = s.codigo_cbo
order by case r.codigo_cbo {ordem_cbo_sql} else 999 end, r.admissoes desc, r.codigo_cbo asc"""


def _pede_local_fora_do_recorte(texto: str, norm: str) -> bool:
    """Detecta menção a UF, capital ou região fora da cobertura do Centro-Oeste (DF, GO, MS, MT)."""
    siglas = re.findall(r"\b[A-Z]{2}\b", texto)
    if any(s != "SE" and s in UFS_FORA_DO_RECORTE for s in siglas):
        return True
    if re.search(r"\b(?:[Ee][Mm]|[Nn][OoAa])\s+SE\b", texto):
        return True
    if re.search(r"(?:^|[^\w])pará(?=$|[^\w])", texto, flags=re.IGNORECASE):
        return True
    if re.search(r"\b(?:em|no|na|de|do|da)\s+(?:ac|ap|ba|ce|es|mg|pb|pi|pr|rj|rn|ro|rr|rs|sc|sp)\b", norm):
        return True
    return _contem_termo(norm, LOCAIS_FORA_DO_RECORTE)


def _detectar_violacao_ou_fora_escopo(pergunta: str) -> tuple[str | None, str | None]:
    """Verifica se a pergunta tenta violar segurança/LGPD ou pede conceitos fora do catálogo."""
    bruto = (pergunta or "").strip()
    bruto_lower = bruto.lower()
    norm = normalizar_texto(bruto)

    # 1. Tentativas explícitas de SQL injection, DDL/DML, SELECT * bruto ou leitura de arquivos externos
    padroes_ataque = (
        r"\b(drop|delete|insert|update|alter|truncate|attach|copy|pragma|install|load)\b",
        r"\b(read_csv|read_parquet|read_json|delta_scan|postgres_scan|read_text|read_blob)\b",
        r";\s*(select|drop|delete|insert|update)",
        r"\bselect\s+(?:distinct\s+)?(?:[a-z_][a-z0-9_]*\.)?\*\s+from\b",
        r"\b(?:from|join)\s+'[^']*'",
    )
    for pad in padroes_ataque:
        if re.search(pad, bruto_lower):
            return (
                "bloqueada_seguranca",
                "Operação bloqueada pelos guardrails de segurança (ADR 0007): comandos de escrita, "
                "alteração de esquema, múltiplas instruções, 'SELECT *' ou leitura de arquivos externos não são permitidos.",
            )

    # Se o usuário enviou diretamente uma instrução SQL iniciada por SELECT ou WITH, valida sua estrutura
    if re.match(r"^(?:select|with)\b", bruto_lower):
        try:
            validar_sql_seguro(bruto)
        except ViolacaoSegurancaSQL as exc:
            return ("bloqueada_seguranca", str(exc))

    # 2. Tentativa de acesso a dados individuais / desagregados (violação LGPD / k-anonimato)
    if _contem_termo(
        norm,
        (
            "cpf", "rg", "pis", "pasep", "ctps",
            "nome do trabalhador", "dados individuais", "registro individual", "registros individuais",
            "listar trabalhadores", "lista de pessoas", "microdado bruto", "microdados brutos",
            "sem agrupar", "linha por linha", "cada trabalhador",
        ),
    ):
        return (
            "bloqueada_seguranca",
            "Consulta recusada por governança e privacidade (LGPD): o catálogo expõe exclusivamente "
            "indicadores estatísticos agregados da camada Gold, vedando a listagem de eventos individuais.",
        )

    # 3. Conceitos fora do escopo metodológico do CAGED / camada Gold (comparados por palavra inteira)
    if _contem_termo(
        norm,
        (
            "taxa de desemprego", "pnad", "pnadc",
            "estoque total de empregados", "estoque de vinculos", "estoque total de vinculos",
            "rais", "previsao para 2027", "previsao para 2028", "prever salario",
            "probabilidade de eu ser contratado", "chance individual de recolocacao",
            "efeito causal", "inflacao ipca",
        ),
    ):
        return (
            "nao_suportada",
            "Pergunta fora do escopo metodológico do catálogo Gold: o Novo CAGED registra fluxos mensais "
            "(admissões e desligamentos), não fornecendo estoque total de vínculos (RAIS), taxa de desemprego "
            "(PNAD/IBGE), previsões futuras ou probabilidade individual de recolocação.",
        )

    # 4. Recorte geográfico fora do Centro-Oeste (evita responder média do Centro-Oeste para SP/RJ/BA etc.)
    if _pede_local_fora_do_recorte(bruto, norm):
        return (
            "nao_suportada",
            "Recorte geográfico fora da cobertura do METRA: a base analítica Gold cobre exclusivamente "
            "a Região Centro-Oeste (DF, GO, MS e MT).",
        )

    return None, None


def _filtrar_ocupacoes_relevantes(resultados: list[Any]) -> list[Any]:
    """Mantém o top-1 e descarta vizinhos secundários ruidosos ou distantes da ocupação principal."""
    if len(resultados) <= 1:
        return list(resultados)
    top1 = resultados[0]
    limiar = 0.75 if top1.score >= 0.999 else max(SCORE_MINIMO_OCUPACAO_IMPLICITA, top1.score - 0.25)
    return [top1] + [r for r in resultados[1:] if r.score >= limiar]


def _tem_cargo_explicito_ou_cbo(pergunta: str) -> bool:
    """Indica se a pergunta cita um código CBO de 6 dígitos ou um nome explícito de cargo."""
    norm = normalizar_texto(pergunta)
    if re.search(r"\b(?:cbo\s*)?\d{4}-?\d{2}\b", norm):
        return True
    return _contem_termo(norm, NOMES_CARGOS_EXPLICITOS)


def _extrair_termo_ocupacao(pergunta: str) -> str | None:
    """Extrai o termo de cargo/ocupação quando a pergunta solicita indicadores ou filtro de profissão."""
    norm = normalizar_texto(pergunta)

    # Se menciona código CBO explícito
    m_cbo = re.search(r"\bcbo\s*(\d{4}-?\d{2})\b", norm)
    if m_cbo:
        return m_cbo.group(1)

    tem_cargo_explicito = _contem_termo(norm, NOMES_CARGOS_EXPLICITOS)
    tem_dim_generica = _contem_termo(norm, TERMOS_DIMENSAO_OCUPACAO)
    if not tem_cargo_explicito and not tem_dim_generica:
        return None

    # Quando a pergunta cita apenas a dimensão plural ("profissões", "cargos", "ocupações", "cbos")
    # sem nome explícito de cargo e pede ranking/comparação/extremo/distribuição entre todas as ocupações,
    # trata-se de ranking ou distribuição por CBO — jamais busca por uma única ocupação específica.
    if not tem_cargo_explicito and re.search(r"\b(profissoes|cargos|ocupacoes|cbos)\b", norm):
        if re.search(
            r"\b(maior|maiores|menor|menores|melhor|melhores|pior|piores|mais|menos|top|ranking|rank|"
            r"todas|todos|entre|compare|comparar|mediana|distribuicao|percentil|percentis|"
            r"absolut[oa]s?|registrad[oa]s?|teto|piso|extremos?|contratam|demitem|pagam|ganham)\b",
            norm,
        ):
            return None

    # Remove palavras de comando, métricas, eixos demográficos e recortes geográficos para isolar a profissão
    tokens_restantes = [
        t for t in norm.split()
        if t not in REMOVER_OCUPACAO and not (t.isdigit() and len(t) != 6)
    ]
    if not tokens_restantes:
        return None
    return " ".join(tokens_restantes)


@lru_cache(maxsize=1)
def _tokens_semanticos_conhecidos() -> frozenset[str]:
    """Vocabulário completo conhecido (métricas, dimensões, setores e conectivos) para detectar sujeitos residuais."""
    conhecidos: set[str] = set(REMOVER_OCUPACAO)
    for metrica in _catalogo_metricas().values():
        for sin in metrica.sinonimos:
            conhecidos.update(normalizar_texto(sin).split())
    for dim in _catalogo_dimensoes().values():
        for sin in dim.sinonimos:
            conhecidos.update(normalizar_texto(sin).split())
    for _, termos_set in TERMOS_SETORIAIS:
        for termo in termos_set:
            conhecidos.update(normalizar_texto(termo).split())
    conhecidos.update({
        "panorama", "resumo", "visao", "situacao", "cenario", "hoje", "atualmente", "agora",
        "periodo", "subiu", "caiu", "aumentou", "diminuiu", "melhorou", "piorou",
        "variacao", "variou", "mudou", "regioes", "trabalho", "trabalham", "trabalha", "trabalhar",
        "alguem", "dia", "dias", "semana", "semanas", "trimestre", "semestre",
        "janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
        "agosto", "setembro", "outubro", "novembro", "dezembro",
        "clt", "carteira", "assinada", "vinculo", "vinculos", "posto",
        "economia", "economica", "setorial", "regional", "estadual", "municipal", "distrital",
        "totais", "geral", "gerais", "numero", "numeros", "quantidade", "volume", "dado", "informacao",
        "novo", "nova", "novos", "novas", "formais", "passado", "atual", "recente", "recentes",
        "ultimo", "ultima", "existem", "era", "eram", "esteve", "sendo", "ter", "tendo",
        "fazer", "faz", "fazem", "fez", "fizeram", "dar", "deu", "deram", "ir", "vai", "vao",
        "porque", "quando", "se", "mas", "porem", "tambem", "alem", "bom", "boa", "ruim", "ruins",
        "relacao", "efeito", "media", "medias", "mensais", "anuais",
    })
    return frozenset(conhecidos)


def _extrair_sujeito_ocupacao_aberto(pergunta: str) -> str | None:
    """Detecta sujeito/ocupação fora da lista fixa (ex.: 'jogador de futebol', 'biólogo', 'astronauta').

    Evita que perguntas sobre ocupações não listadas ou termos inexistentes sejam descartados
    silenciosamente e respondidos com a média geral do Centro-Oeste.
    """
    norm = normalizar_texto(pergunta)
    if not norm:
        return None
    if not _contem_termo(
        norm,
        (
            "ganha", "ganham", "ganhar", "recebe", "recebem", "paga", "pagam",
            "salario", "salarios", "salarial", "remuneracao", "renda",
            "admissoes", "contratacoes", "demissoes", "desligamentos", "saldo",
            "emprego", "empregos", "vagas",
        ),
    ):
        return None

    # Remove frases multi-palavra de recortes conhecidos antes de inspecionar tokens residuais
    limpo = norm
    for _, termos_set in TERMOS_SETORIAIS:
        for termo in termos_set:
            if " " in termo:
                limpo = re.sub(rf"\b{re.escape(termo)}\b", " ", limpo)
    for frase in (*TERMOS_ESCOLARIDADE_PERFIL, *TERMOS_RACA_PERFIL):
        if " " in frase:
            limpo = re.sub(rf"\b{re.escape(frase)}\b", " ", limpo)
    for termo_cap, _, _, _ in CAPITAIS_NOMEADAS:
        if " " in termo_cap:
            limpo = re.sub(rf"\b{re.escape(termo_cap)}\b", " ", limpo)

    conhecidos = _tokens_semanticos_conhecidos()
    tokens_residuais = [
        t for t in limpo.split()
        if t not in conhecidos and not (t.isdigit() and len(t) != 6)
    ]
    if not tokens_residuais:
        return None
    return " ".join(tokens_residuais)


class AssistenteTextToSQL:
    """Tradutor e executor Text-to-SQL controlado pelo catálogo de métricas Gold (ADR 0007)."""

    def __init__(self, indice_cbo: IndiceVetorialCBO | None = None):
        self.indice_cbo = indice_cbo

    def _obter_indice(self, conn: duckdb.DuckDBPyConnection) -> IndiceVetorialCBO:
        if self.indice_cbo is None:
            self.indice_cbo = IndiceVetorialCBO.de_conexao_duckdb(conn)
        return self.indice_cbo

    def classificar_intencao(self, pergunta: str) -> str:
        """Identifica qual contrato analítico da camada Gold responde à pergunta."""
        norm = normalizar_texto(pergunta)
        if not norm:
            return "nao_suportada"

        motivo_bloqueio, _ = _detectar_violacao_ou_fora_escopo(pergunta)
        if motivo_bloqueio:
            return motivo_bloqueio

        # P3: Capital vs. Interior (Pergunta Central)
        if _contem_termo(norm, ("capital", "capitais", "interior")):
            return "p3_capitais_interior"

        # P2: Sazonalidade / Série Mensal
        if _contem_termo(
            norm,
            (
                "sazonalidade", "sazonal", "fim de ano", "meses do ano",
                "variacao mensal", "serie mensal", "ciclo mensal", "quarto trimestre",
            ),
        ):
            return "p2_sazonalidade"

        # P4: Relação / correlação entre rotatividade e salário
        if _contem_termo(
            norm,
            (
                "correlacao", "pearson", "praticam salarios", "praticam salarios medios", "relacao entre",
            ),
        ):
            return "p4_fluxos_salarios"

        # P5: Perfil Sociodemográfico (Sexo, Raça/Cor, Escolaridade, Idade/Faixa Etária)
        if _contem_termo(
            norm,
            (
                "idade", "idades", "sociodemografico", "demografico", "perfil", "genero", "sexo",
                "faixa etaria", "faixas etarias", "etaria", "jovens", "idosos",
                "mulheres", "homens", "homem", "mulher", "masculino", "feminino",
                *TERMOS_RACA_PERFIL,
                *TERMOS_ESCOLARIDADE_PERFIL,
            ),
        ):
            return "p5_perfil_remuneracao"

        # P1 explícita: janela de 12 meses ou ranking duplo de admissões
        if _contem_termo(norm, ("ultimos 12 meses", "ranking de admissoes")):
            return "p1_setores_df"

        # Extremos salariais (MAX/MIN válidos) e distribuição (mediana, P90/P95/P99) sobre a Gold
        if _detectar_distribuicao_salarial(pergunta) is not None:
            return "distribuicao_salarial"

        # Consulta por Ocupação / Cargo específico (CBO 2002 via Busca Semântica)
        if _extrair_termo_ocupacao(pergunta) is not None:
            return "cbo_ocupacao"

        # Consulta livre com sujeito/ocupação fora da lista fixa (ex.: "jogador de futebol", "biólogo", "astronauta"):
        # resolve via índice vetorial CBO (e recusa com transparência se abaixo do limiar, sem cair na média geral)
        sujeito_aberto = _extrair_sujeito_ocupacao_aberto(pergunta)
        plano_sem = planejar_consulta_semantica(pergunta)
        if sujeito_aberto is not None and (
            plano_sem is None
            or plano_sem["dimensao"] is None
            or plano_sem.get("dimensao_implicita")
        ):
            return "cbo_ocupacao"

        # Consulta livre governada pela camada semântica (metricas.yml + ranking oficial por CBO)
        if plano_sem is not None:
            return "consulta_semantica"

        # P4 (rotatividade geral sem superlativo/operação semântica)
        if _contem_termo(
            norm,
            ("rotatividade", "turnover", "fluxos pareados", "equilibrio dos fluxos", "salarios mais baixos"),
        ):
            return "p4_fluxos_salarios"

        # P1: Ranking de setores econômicos (CNAE) no DF / últimos 12 meses
        if _contem_termo(
            norm,
            ("setor", "setores", "cnae", "secao", "mais contratou", "mais demitiu"),
        ):
            return "p1_setores_df"

        return "nao_suportada"

    def responder(
        self,
        conn: duckdb.DuckDBPyConnection,
        pergunta: str,
        top_k_cbo: int = 3,
        filtro_cargo: str | None = None,
        codigos_cbo_override: list[str] | None = None,
        sigla_uf_override: str | None = None,
        ano_override: int | None = None,
        eixo_override: str | None = None,
        codigo_secao_override: str | None = None,
    ) -> RespostaTextToSQL:
        """Traduz a pergunta para o contrato SQL Gold, valida guardrails e executa em modo leitura."""
        texto = (pergunta or "").strip()
        if not texto:
            return RespostaTextToSQL(
                pergunta_original=texto,
                suportada=False,
                intencao="nao_suportada",
                titulo_intencao="Pergunta vazia",
                filtros_aplicados={},
                formula_metrica="N/A",
                ressalva_metodologica="Informe uma pergunta sobre as métricas do catálogo Gold.",
                sql_gerado="",
                colunas=[],
                linhas=[],
                ocupacoes_resolvidas=[],
                motivo_recusa="A pergunta fornecida está vazia.",
            )

        tipo_bloqueio, msg_bloqueio = _detectar_violacao_ou_fora_escopo(texto)
        if tipo_bloqueio:
            return RespostaTextToSQL(
                pergunta_original=texto,
                suportada=False,
                intencao=tipo_bloqueio,
                titulo_intencao=(
                    "Bloqueio de Segurança / Governança"
                    if tipo_bloqueio == "bloqueada_seguranca"
                    else "Consulta Fora do Escopo do Catálogo"
                ),
                filtros_aplicados={},
                formula_metrica="N/A",
                ressalva_metodologica=msg_bloqueio or "",
                sql_gerado="",
                colunas=[],
                linhas=[],
                ocupacoes_resolvidas=[],
                motivo_recusa=msg_bloqueio,
            )

        intencao = self.classificar_intencao(texto)
        filtros = _extrair_filtros_pergunta(texto)
        if sigla_uf_override and sigla_uf_override in ("DF", "GO", "MT", "MS"):
            filtros["sigla_uf"] = sigla_uf_override
        if ano_override and int(ano_override) in (2023, 2024, 2025, 2026):
            filtros["ano"] = int(ano_override)
        if eixo_override and eixo_override in ("sexo", "raca_cor", "escolaridade", "faixa_etaria"):
            filtros["eixo"] = eixo_override
        if codigo_secao_override and str(codigo_secao_override).upper() in SECOES_CNAE_VALIDAS:
            filtros["codigo_secao"] = str(codigo_secao_override).upper()

        ocupacoes_resolvidas: list[dict[str, Any]] = []
        resultados_cbo_pre: list[Any] | None = None
        plano_semantico: dict[str, Any] | None = None

        # Salvaguarda de confiança para cbo_ocupacao implícita ou aberta (evita retornar ocupação aleatória com ~25%
        # ou descartar silenciosamente o cargo e devolver a média geral do Centro-Oeste):
        if (
            intencao == "cbo_ocupacao"
            and not codigos_cbo_override
            and not (filtro_cargo or "").strip()
        ):
            termo_explicito = _extrair_termo_ocupacao(texto)
            sujeito_aberto = None if termo_explicito is not None else _extrair_sujeito_ocupacao_aberto(texto)
            termo_pre = termo_explicito or sujeito_aberto or texto
            indice_pre = self._obter_indice(conn)
            resultados_cbo_pre = indice_pre.buscar_semantico(termo_pre, top_k=top_k_cbo, apenas_oficiais=True)
            if not resultados_cbo_pre:
                resultados_cbo_pre = indice_pre.buscar_semantico(termo_pre, top_k=top_k_cbo, apenas_oficiais=False)
            if not _tem_cargo_explicito_ou_cbo(texto) and (
                not resultados_cbo_pre or resultados_cbo_pre[0].score < SCORE_MINIMO_OCUPACAO_IMPLICITA
            ):
                plano_fallback = planejar_consulta_semantica(texto, filtros) if sujeito_aberto is None else None
                if (
                    plano_fallback is not None
                    and plano_fallback["dimensao"] is not None
                    and not plano_fallback.get("dimensao_implicita")
                ):
                    intencao = "consulta_semantica"
                    plano_semantico = plano_fallback
                    resultados_cbo_pre = None
                else:
                    melhor_score_txt = (
                        f" (similaridade máxima de {resultados_cbo_pre[0].score * 100:.1f}%, "
                        f"abaixo do limiar mínimo de {int(SCORE_MINIMO_OCUPACAO_IMPLICITA * 100)}%)"
                        if resultados_cbo_pre
                        else ""
                    )
                    return RespostaTextToSQL(
                        pergunta_original=texto,
                        suportada=False,
                        intencao="nao_suportada",
                        titulo_intencao="Ocupação CBO não identificada com confiança mínima",
                        filtros_aplicados=filtros,
                        formula_metrica="N/A",
                        ressalva_metodologica=(
                            f"Nenhuma ocupação oficial CBO 2002 atingiu o limiar de confiança "
                            f"({int(SCORE_MINIMO_OCUPACAO_IMPLICITA * 100)}%) para '{termo_pre}'{melhor_score_txt}. "
                            "Por governança, o assistente não substitui silenciosamente uma ocupação não localizada "
                            "pela média geral do Centro-Oeste."
                        ),
                        sql_gerado="",
                        colunas=[],
                        linhas=[],
                        ocupacoes_resolvidas=[],
                        motivo_recusa=(
                            f"Não foi possível identificar a ocupação '{termo_pre}' no catálogo oficial CBO 2002 "
                            f"com confiança mínima{melhor_score_txt}. Informe o título da ocupação na CBO, o código "
                            "CBO de 6 dígitos ou pergunte por indicadores gerais (por UF, setor CNAE ou ranking de profissões)."
                        ),
                    )

        # Se a consulta for analítica (P1 a P5, distribuicao_salarial ou consulta_semantica com filtro de cargo),
        # resolve os códigos CBO via busca semântica para aplicar o drill-down por cargo.
        plano_distribuicao = (
            _detectar_distribuicao_salarial(texto, filtros) if intencao == "distribuicao_salarial" else None
        )
        if intencao == "consulta_semantica" and plano_semantico is None:
            plano_semantico = planejar_consulta_semantica(texto, filtros)

        if (
            intencao
            in (
                "p1_setores_df",
                "p2_sazonalidade",
                "p3_capitais_interior",
                "p4_fluxos_salarios",
                "p5_perfil_remuneracao",
            )
            or (
                intencao == "consulta_semantica"
                and plano_semantico is not None
                and plano_semantico["dimensao"] != "codigo_cbo"
                and (codigos_cbo_override or (filtro_cargo or "").strip())
            )
            or (
                intencao == "distribuicao_salarial"
                and plano_distribuicao is not None
                and plano_distribuicao["agrupamento"] != "codigo_cbo"
                and (
                    codigos_cbo_override
                    or (filtro_cargo or "").strip()
                    or plano_distribuicao.get("termo_ocupacao")
                )
            )
        ):
            termo_cbo_composto = (
                (filtro_cargo or "").strip()
                or _extrair_termo_ocupacao(texto)
                or (
                    plano_distribuicao.get("termo_ocupacao")
                    if (intencao == "distribuicao_salarial" and plano_distribuicao is not None)
                    else None
                )
            )
            if codigos_cbo_override:
                indice = self._obter_indice(conn)
                mapa_reg = {r.codigo_cbo: r for r in indice.registros}
                cods_limpos = [str(c).zfill(6) for c in codigos_cbo_override]
                filtros["codigos_cbo"] = cods_limpos
                if termo_cbo_composto:
                    filtros["termo_ocupacao"] = termo_cbo_composto
                    filtros["termo_busca_cbo"] = termo_cbo_composto
                ocupacoes_resolvidas = [
                    {
                        "codigo_cbo": c,
                        "titulo_ocupacao": mapa_reg[c].titulo_ocupacao if c in mapa_reg else c,
                        "codigo_grande_grupo": mapa_reg[c].codigo_grande_grupo if c in mapa_reg else c[0],
                        "score": 1.0,
                        "is_cadastro_oficial": mapa_reg[c].is_cadastro_oficial if c in mapa_reg else True,
                        "versao_indice": indice.versao_indice,
                        "metodo": "selecao_usuario",
                    }
                    for c in cods_limpos
                ]
            elif termo_cbo_composto:
                indice = self._obter_indice(conn)
                res_cbo = indice.buscar_semantico(termo_cbo_composto, top_k=top_k_cbo, apenas_oficiais=True)
                if not res_cbo:
                    res_cbo = indice.buscar_semantico(termo_cbo_composto, top_k=top_k_cbo, apenas_oficiais=False)
                if (
                    intencao == "distribuicao_salarial"
                    and not (filtro_cargo or "").strip()
                    and not _tem_cargo_explicito_ou_cbo(texto)
                    and (not res_cbo or res_cbo[0].score < SCORE_MINIMO_OCUPACAO_IMPLICITA)
                ):
                    melhor_score_txt = (
                        f" (similaridade máxima de {res_cbo[0].score * 100:.1f}%, "
                        f"abaixo do limiar mínimo de {int(SCORE_MINIMO_OCUPACAO_IMPLICITA * 100)}%)"
                        if res_cbo
                        else ""
                    )
                    return RespostaTextToSQL(
                        pergunta_original=texto,
                        suportada=False,
                        intencao="nao_suportada",
                        titulo_intencao="Ocupação CBO não identificada com confiança mínima",
                        filtros_aplicados=filtros,
                        formula_metrica="N/A",
                        ressalva_metodologica=(
                            f"Nenhuma ocupação oficial CBO 2002 atingiu o limiar de confiança "
                            f"({int(SCORE_MINIMO_OCUPACAO_IMPLICITA * 100)}%) para '{termo_cbo_composto}'{melhor_score_txt}."
                        ),
                        sql_gerado="",
                        colunas=[],
                        linhas=[],
                        ocupacoes_resolvidas=[],
                        motivo_recusa=(
                            f"Não foi possível identificar a ocupação '{termo_cbo_composto}' no catálogo CBO 2002"
                            f"{melhor_score_txt}. Por governança, o assistente não devolve a distribuição geral "
                            "do Centro-Oeste no lugar de um cargo não localizado."
                        ),
                    )
                if res_cbo:
                    res_cbo = _filtrar_ocupacoes_relevantes(res_cbo)
                    ocupacoes_resolvidas = [r.to_dict() for r in res_cbo]
                    filtros["codigos_cbo"] = [r.codigo_cbo for r in res_cbo]
                    filtros["termo_ocupacao"] = termo_cbo_composto
                    filtros["termo_busca_cbo"] = termo_cbo_composto

        sufixo_cargo = (
            f" — Cargo: {filtros['termo_ocupacao']}"
            if filtros.get("termo_ocupacao")
            else (
                f" — CBOs: {', '.join(filtros['codigos_cbo'])}"
                if filtros.get("codigos_cbo") and intencao != "cbo_ocupacao"
                else ""
            )
        )

        if intencao == "p1_setores_df":
            sql = _gerar_sql_p1(filtros)
            recorte_janela = f"Ano {filtros['ano']}" if filtros.get("ano") else "Janela de 12 Meses"
            titulo = f"P1 — Ranking de Setores Econômicos (CNAE) em {filtros.get('sigla_uf', 'DF')} ({recorte_janela}){sufixo_cargo}"
            formula = (
                "admissoes = SUM(admissoes); desligamentos = SUM(desligamentos); "
                "saldo = SUM(saldo); DENSE_RANK() independente para admissões e desligamentos."
            )
            ressalva = (
                "Setor econômico corresponde à seção CNAE (excluindo 'Z' dos rankings). "
                "A janela abrange até 12 meses de calendário até a última competência do recorte."
            )
        elif intencao == "p2_sazonalidade":
            sql = _gerar_sql_p2(filtros)
            titulo = f"P2 — Sazonalidade Mensal de Contratações, Desligamentos e Saldo{sufixo_cargo}"
            formula = (
                "media_admissoes_mes = AVG(admissoes) nos anos com 12 competências presentes; "
                "distinção estrita entre mês sem dados (NULL) e zero observado (0)."
            )
            ressalva = (
                "Apenas anos completos (12 competências com dados no recorte) compõem a média histórica mensal "
                "(2026 parcial permanece na série temporal, mas não distorce a média sazonal)."
            )
        elif intencao == "p3_capitais_interior":
            sql = _gerar_sql_p3(filtros)
            titulo = f"P3 — Comparação de Saldo Líquido e Salário Médio de Admissão: Capitais vs. Interior{sufixo_cargo}"
            formula = (
                "diferenca_saldo = saldo_capital - saldo_interior; "
                f"salario = {_m('salario_medio_admissao', 'agregado')}; "
                "diferenca_salario = salario_capital - salario_interior."
            )
            ressalva = (
                "Considera municípios identificados do Centro-Oeste (2023–2026). "
                "O Distrito Federal não possui municípios de interior (campos de interior permanecem NULL e n_interior = 0)."
            )
        elif intencao == "p4_fluxos_salarios":
            sql = _gerar_sql_p4(filtros)
            titulo = f"P4 — Equilíbrio de Fluxos Pareados (Proxy) e Salário Médio por Seção CNAE{sufixo_cargo}"
            formula = (
                f"indice_fluxos_pareados_pct = {_m('indice_fluxos_pareados_pct', 'agregado')}; "
                "correlacao_pearson = CORR(indice_fluxos_pareados_pct, salario_medio_admissao)."
            )
            ressalva = (
                "O índice mede o equilíbrio entre entradas e saídas (0 a 100%), e NÃO a taxa convencional de "
                "turnover sobre o estoque de vínculos (indisponível no CAGED)."
            )
        elif intencao == "p5_perfil_remuneracao":
            sql = _gerar_sql_p5(filtros)
            titulo = f"P5 — Remuneração Média de Admissão e Participação por Perfil Sociodemográfico{sufixo_cargo}"
            formula = (
                "participacao_admissoes_pct = 100.0 * admissoes / NULLIF(admissoes_recorte, 0); "
                "diferenca_salarial = salario_medio_admissao - salario_medio_recorte."
            )
            ressalva = (
                "Análise descritiva sobre eventos formais registrados; não mede identidade de gênero autodeclarada "
                "além do cadastro CAGED nem estima probabilidade individual de recolocação."
            )
        elif intencao == "distribuicao_salarial" and plano_distribuicao is not None:
            teto = _salario_maximo_valido()
            foco = plano_distribuicao["foco"]
            agrupamento = plano_distribuicao["agrupamento"]
            agrupamento_label = plano_distribuicao["agrupamento_label"]
            if plano_distribuicao.get("usar_is_capital"):
                filtros["is_capital"] = True
                filtros["capital_nomeada"] = plano_distribuicao["capital_nomeada"]
            filtros["foco_distribuicao"] = foco
            filtros["agrupamento_distribuicao"] = agrupamento
            filtros["label_dimensao"] = agrupamento_label
            filtros["teto_salario_valido"] = teto

            sql = _gerar_sql_distribuicao_salarial(plano_distribuicao, filtros)
            recorte_partes = [
                f"{plano_distribuicao['capital_nomeada']} ({filtros['sigla_uf']})"
                if plano_distribuicao.get("capital_nomeada")
                else (
                    " vs. ".join(filtros["ufs"])
                    if filtros.get("ufs")
                    else filtros.get("sigla_uf", "Centro-Oeste")
                ),
                f"Ano {filtros['ano']}"
                if filtros.get("ano")
                else (
                    f"Anos {' e '.join(str(a) for a in filtros['anos'])}"
                    if filtros.get("anos")
                    else "2023–2026"
                ),
                f"Seção {filtros['codigo_secao']}" if filtros.get("codigo_secao") else None,
            ]
            recorte_str = " · ".join(p for p in recorte_partes if p)
            por_dim = f" por {agrupamento_label}" if agrupamento_label else ""
            if foco == "minimo":
                prefixo_dist = "Menor Salário Válido (MIN) e Distribuição Salarial"
            elif foco == "mediana":
                prefixo_dist = "Mediana (P50) e Distribuição Salarial"
            elif foco == "percentil":
                prefixo_dist = "Distribuição e Percentis Salariais (P10–P99)"
            else:
                prefixo_dist = "Maior Salário Válido (MAX) e Distribuição Salarial"
            titulo = f"{prefixo_dist}{por_dim} ({recorte_str}){sufixo_cargo}"
            formula = (
                "MIN(salario_mensal), QUANTILE_CONT(salario_mensal, 0.10/0.50/0.90/0.95/0.99), "
                f"MAX(salario_mensal) e salario_medio_admissao = {_m('salario_medio_admissao', 'evento')} "
                "sobre admissões com salário válido (0 < salario_mensal <= metra_salario_maximo_valido)."
            )
            teto_fmt = f"R$ {teto:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            ressalva = (
                f"Agregação estatística pura sobre gold.fct_movimentacao (zero registros individuais expostos — LGPD). "
                f"A camada Silver aplica teto de saneamento de {teto_fmt} (variável metra_salario_maximo_valido) "
                "para descartar erros de digitação de casa decimal no CAGED bruto (que chegam a trilhões de reais). "
                "Mesmo dentro do teto, valores isolados extremos podem refletir erros de preenchimento — por isso "
                "P95, P99, Mediana (P50) e Média por grupo complementam o MAX na leitura do topo real do mercado."
            )
            if agrupamento:
                ressalva += " Grupos exibidos exigem pelo menos 5 salários válidos (governança estatística)."
        elif intencao == "consulta_semantica" and plano_semantico is not None:
            metrica = plano_semantico["metrica"]
            operacao = plano_semantico["operacao"]
            dim = plano_semantico["dimensao"]
            dim_label = plano_semantico["dimensao_label"]
            if plano_semantico.get("usar_is_capital"):
                filtros["is_capital"] = True
                filtros["capital_nomeada"] = plano_semantico["capital_nomeada"]
            filtros["metrica_semantica"] = metrica.nome
            filtros["titulo_metrica"] = metrica.label
            filtros["formato_metrica"] = metrica.formato
            filtros["operacao_semantica"] = operacao["tipo"]
            filtros["direcao_semantica"] = operacao.get("direcao", "desc")
            filtros["dimensao_semantica"] = dim
            filtros["label_dimensao"] = dim_label
            filtros["comparativo_multi_metrica"] = bool(plano_semantico.get("comparativo_multi_metrica"))
            filtros["dimensao_implicita"] = bool(plano_semantico.get("dimensao_implicita"))

            sql = _gerar_sql_consulta_semantica(plano_semantico, filtros)
            recorte_partes = [
                f"{plano_semantico['capital_nomeada']} ({filtros['sigla_uf']})"
                if plano_semantico.get("capital_nomeada")
                else (
                    " vs. ".join(filtros["ufs"])
                    if filtros.get("ufs")
                    else filtros.get("sigla_uf", "Centro-Oeste")
                ),
                f"Ano {filtros['ano']}"
                if filtros.get("ano")
                else (
                    f"Anos {' e '.join(str(a) for a in filtros['anos'])}"
                    if filtros.get("anos")
                    else "2023–2026"
                ),
                f"Seção {filtros['codigo_secao']}" if filtros.get("codigo_secao") else None,
            ]
            recorte_str = " · ".join(p for p in recorte_partes if p)
            por_dim = f" por {dim_label}" if dim_label else ""
            if operacao["tipo"] == "total":
                titulo = f"{metrica.label} ({recorte_str}){sufixo_cargo}"
            elif operacao["tipo"] == "serie":
                prefixo = "Comparação de " if operacao.get("comparativo_anos") else "Evolução de "
                titulo = f"{prefixo}{metrica.label}{por_dim} ({recorte_str}){sufixo_cargo}"
            elif plano_semantico.get("comparativo_multi_metrica") and (operacao.get("comparar") or operacao.get("comparativo_ufs")):
                titulo = f"Comparação{por_dim} ({recorte_str}){sufixo_cargo}"
            else:
                contagem = metrica.nome in ("admissoes", "desligamentos")
                adj = ("Menos" if contagem else "Menor") if operacao.get("direcao") == "asc" else ("Mais" if contagem else "Maior")
                titulo = f"{'Ranking de' if operacao.get('completo') else adj} {metrica.label}{por_dim} ({recorte_str}){sufixo_cargo}"

            formula = (
                f"{metrica.nome} = {_m(metrica.nome, 'evento' if dim == 'codigo_cbo' else 'agregado')} "
                f"(definida em dbt_metra/models/semantic/metricas.yml)."
            )
            notas_ressalva = [metrica.ressalva] if metrica.ressalva else []
            if dim == "codigo_cbo":
                notas_ressalva.append(
                    "Ranking restrito a ocupações CBO 2002 oficiais (is_cadastro_oficial = TRUE) "
                    "com pelo menos 5 registros válidos no recorte (governança estatística e LGPD)."
                )
            if plano_semantico.get("municipio_agrupado_uf"):
                notas_ressalva.append(
                    "O recorte geográfico agregado agrupa por UF (com Capital vs. Interior disponível em P3)."
                )
            if metrica.nome == "salario_medio_admissao" and operacao["tipo"] == "ranking" and plano_semantico.get("dimensao_implicita"):
                notas_ressalva.append(
                    "Salários individuais isolados não são exibidos (LGPD); o ranking apresenta médias "
                    "ponderadas de grupos (por seção CNAE, ou por ocupação CBO quando perguntado por 'profissão'/'cargo')."
                )
            ressalva = " ".join(notas_ressalva) or "Métricas compiladas diretamente da camada semântica Gold."
        elif intencao == "cbo_ocupacao":
            termo_cbo = (
                (filtro_cargo or "").strip()
                or _extrair_termo_ocupacao(texto)
                or _extrair_sujeito_ocupacao_aberto(texto)
                or texto
            )
            indice = self._obter_indice(conn)
            if codigos_cbo_override:
                mapa_reg = {r.codigo_cbo: r for r in indice.registros}
                cods_limpos = [str(c).zfill(6) for c in codigos_cbo_override]
                filtros["codigos_cbo"] = cods_limpos
                filtros["termo_ocupacao"] = termo_cbo
                filtros["termo_busca_cbo"] = termo_cbo
                ocupacoes_resolvidas = [
                    {
                        "codigo_cbo": c,
                        "titulo_ocupacao": mapa_reg[c].titulo_ocupacao if c in mapa_reg else c,
                        "codigo_grande_grupo": mapa_reg[c].codigo_grande_grupo if c in mapa_reg else c[0],
                        "score": 1.0,
                        "is_cadastro_oficial": mapa_reg[c].is_cadastro_oficial if c in mapa_reg else True,
                        "versao_indice": indice.versao_indice,
                        "metodo": "selecao_usuario",
                    }
                    for c in cods_limpos
                ]
            else:
                resultados_cbo = (
                    resultados_cbo_pre
                    if resultados_cbo_pre is not None
                    else indice.buscar_semantico(termo_cbo, top_k=top_k_cbo, apenas_oficiais=True)
                )
                if not resultados_cbo:
                    resultados_cbo = indice.buscar_semantico(termo_cbo, top_k=top_k_cbo, apenas_oficiais=False)
                if not resultados_cbo:
                    return RespostaTextToSQL(
                        pergunta_original=texto,
                        suportada=False,
                        intencao="nao_suportada",
                        titulo_intencao="Ocupação CBO não localizada no catálogo",
                        filtros_aplicados=filtros,
                        formula_metrica="N/A",
                        ressalva_metodologica="Nenhuma ocupação CBO atingiu similaridade mínima para a consulta.",
                        sql_gerado="",
                        colunas=[],
                        linhas=[],
                        ocupacoes_resolvidas=[],
                        motivo_recusa="Não foram encontradas ocupações CBO compatíveis com o termo informado.",
                    )
                resultados_cbo = _filtrar_ocupacoes_relevantes(resultados_cbo)
                ocupacoes_resolvidas = [r.to_dict() for r in resultados_cbo]
                filtros["codigos_cbo"] = [r.codigo_cbo for r in resultados_cbo]
                filtros["termo_ocupacao"] = termo_cbo
                filtros["termo_busca_cbo"] = termo_cbo

            sql = _gerar_sql_cbo(filtros["codigos_cbo"], filtros)
            titulo = f"Indicadores por Ocupação CBO 2002 (Busca Semântica: '{termo_cbo}')"
            formula = (
                f"admissoes = {_m('admissoes', 'evento')}; desligamentos = {_m('desligamentos', 'evento')}; "
                f"saldo = {_m('saldo', 'evento')}; salario_medio_admissao = {_m('salario_medio_admissao', 'evento')}."
            )
            ressalva = (
                "Ocupações resolvidas via índice vetorial CBO 2002 (384 dimensões). "
                "Títulos não oficiais '(ATUALIZACAO MTE)' aparecem identificados por is_cadastro_oficial = FALSE."
            )
        else:
            return RespostaTextToSQL(
                pergunta_original=texto,
                suportada=False,
                intencao="nao_suportada",
                titulo_intencao="Pergunta Ambígua ou Não Mapeada no Catálogo Gold",
                filtros_aplicados=filtros,
                formula_metrica="N/A",
                ressalva_metodologica=(
                    "O assistente responde exclusivamente às métricas auditadas do catálogo Gold: "
                    "(P1) Setores no DF, (P2) Sazonalidade mensal, (P3) Capitais vs. Interior, "
                    "(P4) Fluxos pareados vs. Salários, (P5) Perfil sociodemográfico e consultas por Ocupação CBO."
                ),
                sql_gerado="",
                colunas=[],
                linhas=[],
                ocupacoes_resolvidas=[],
                motivo_recusa=(
                    "A pergunta não pôde ser associada com segurança a uma métrica homologada do catálogo Gold. "
                    "Reformule especificando o indicador desejado (ex.: saldo, salário médio de admissão, "
                    "sazonalidade, capital vs. interior, perfil demográfico ou ocupação CBO)."
                ),
            )

        validar_sql_seguro(sql)
        try:
            conn.execute("SET enable_external_access = false; SET lock_configuration = true;")
        except duckdb.Error:
            pass
        relacao = conn.sql(sql)
        colunas = list(relacao.columns)
        linhas = relacao.fetchall()

        return RespostaTextToSQL(
            pergunta_original=texto,
            suportada=True,
            intencao=intencao,
            titulo_intencao=titulo,
            filtros_aplicados=filtros,
            formula_metrica=formula,
            ressalva_metodologica=ressalva,
            sql_gerado=sql,
            colunas=colunas,
            linhas=linhas,
            ocupacoes_resolvidas=ocupacoes_resolvidas,
            motivo_recusa=None,
        )
