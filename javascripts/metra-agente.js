/* Agente analítico e calculador sobre o snapshot público `metra.json` (ADR-0008).
 *
 * Porta para JavaScript a lógica de classificação, extração de filtros e guardrails
 * de `src/app/text_to_sql.py` (ADR-0007), executando exclusivamente no navegador
 * sobre as coleções agregadas com supressão (k >= 5) geradas pelo ETL reverso.
 *
 * Regras estritas:
 * - Nunca soma coleções diferentes (`setores`, `geografia`, `perfis`) entre si.
 * - Nunca cruza ou soma eixos demográficos diferentes (`sexo`, `raca_cor`, `escolaridade`, `faixa_etaria`).
 * - Sempre recompõe médias salariais de forma ponderada pela quantidade válida (`qtd_salarios_admissao`).
 * - Nunca converte `null` (suprimido) ou ausência de grupo em `0`, e nunca infere grupos suprimidos.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.MetraAgente = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const SECOES_CNAE = {
    A: "Agricultura, pecuária, produção florestal, pesca e aquicultura",
    B: "Indústrias extrativas",
    C: "Indústrias de transformação",
    D: "Eletricidade e gás",
    E: "Água, esgoto, atividades de gestão de resíduos e descontaminação",
    F: "Construção",
    G: "Comércio; reparação de veículos automotores e motocicletas",
    H: "Transporte, armazenagem e correio",
    I: "Alojamento e alimentação",
    J: "Informação e comunicação",
    K: "Atividades financeiras, de seguros e serviços relacionados",
    L: "Atividades imobiliárias",
    M: "Atividades profissionais, científicas e técnicas",
    N: "Atividades administrativas e serviços complementares",
    O: "Administração pública, defesa e seguridade social",
    P: "Educação",
    Q: "Saúde humana e serviços sociais",
    R: "Artes, cultura, esporte e recreação",
    S: "Outras atividades de serviços",
    T: "Serviços domésticos",
    U: "Organismos internacionais e outras instituições extraterritoriais",
    Z: "Atividades não identificadas ou não especificadas",
  };

  const NOMES_MESES = {
    1: "Jan", 2: "Fev", 3: "Mar", 4: "Abr",
    5: "Mai", 6: "Jun", 7: "Jul", 8: "Ago",
    9: "Set", 10: "Out", 11: "Nov", 12: "Dez",
  };

  const EIXOS_DEMOGRAFICOS = {
    sexo: "Sexo",
    escolaridade: "Escolaridade",
    raca_cor: "Raça/Cor",
    faixa_etaria: "Faixa Etária",
  };

  const UFS_VALIDAS = ["DF", "GO", "MS", "MT"];
  const ANOS_VALIDOS = [2023, 2024, 2025, 2026];
  const UFS_FORA_DO_RECORTE = "AC AL AP AM BA CE ES MA MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split(" ");
  const LOCAIS_FORA_DO_RECORTE = [
    "acre", "alagoas", "amapa", "amazonas", "bahia", "ceara", "espirito santo",
    "maranhao", "minas gerais", "paraiba", "parana", "pernambuco", "piaui",
    "rio de janeiro", "rio grande do norte", "rio grande do sul", "rondonia",
    "roraima", "santa catarina", "sao paulo", "sergipe", "tocantins",
    "rio branco", "maceio", "macapa", "manaus", "salvador", "fortaleza",
    "sao luis", "belo horizonte", "belem", "joao pessoa", "curitiba",
    "recife", "teresina", "porto alegre", "porto velho", "boa vista",
    "florianopolis", "aracaju", "brasil",
    "regiao norte", "regiao nordeste", "regiao sudeste", "regiao sul",
  ];

  const TERMOS_SETORIAIS = [
    ["A", ["agro", "agropecuaria", "agricultura", "pecuaria", "florestal", "pesca"]],
    ["B", ["extrativa", "extrativas", "mineracao"]],
    ["C", ["industria", "industrias", "industria de transformacao", "manufatura", "fabrica"]],
    ["D", ["eletricidade", "energia eletrica", "gas"]],
    ["E", ["saneamento", "agua e esgoto", "residuos"]],
    ["F", ["construcao", "construcao civil", "obras"]],
    ["G", ["comercio", "varejo", "atacado", "supermercado", "loja", "lojas"]],
    ["H", ["transporte", "transportes", "logistica", "armazenagem", "correio"]],
    ["I", ["alojamento", "alimentacao", "hotelaria", "restaurante", "restaurantes", "turismo"]],
    ["J", ["tecnologia", "informacao e comunicacao", "ti", "software", "telecomunicacoes"]],
    ["K", ["financeiro", "financeiras", "banco", "bancos", "seguros"]],
    ["L", ["imobiliaria", "imobiliarias", "imoveis"]],
    ["M", ["cientificas", "consultoria", "engenharia", "juridicas", "contabilidade"]],
    ["N", ["servicos complementares", "terceirizacao", "atividades administrativas"]],
    ["O", ["administracao publica", "setor publico", "seguridade social", "governo"]],
    ["P", ["educacao", "ensino", "escolas", "universidades"]],
    ["Q", ["saude", "hospital", "hospitais", "servicos sociais", "clinicas"]],
    ["R", ["artes", "cultura", "esporte", "recreacao"]],
    ["S", ["outras atividades de servicos"]],
    ["T", ["servicos domesticos"]],
  ];

  const TERMOS_ESCOLARIDADE_PERFIL = [
    "escolaridade", "grau de instrucao", "nivel de ensino", "nivel escolar",
    "ensino superior", "ensino medio", "ensino fundamental",
    "nivel superior", "nivel medio", "nivel fundamental",
    "superior completo", "superior incompleto",
    "medio completo", "medio incompleto",
    "fundamental completo", "fundamental incompleto",
    "pos graduacao", "mestrado", "doutorado", "graduacao", "analfabeto",
  ];

  const TERMOS_RACA_PERFIL = [
    "raca", "racas", "raca cor", "por cor", "cor ou raca", "etnia", "etnias",
    "branco", "branca", "brancos", "brancas",
    "preto", "preta", "pretos", "pretas",
    "pardo", "parda", "pardos", "pardas",
    "negro", "negra", "negros", "negras",
    "indigena", "indigenas",
    "amarelo", "amarela", "amarelos", "amarelas",
  ];

  const CAPITAIS_NOMEADAS = [
    { termo: "goiania", sigla_uf: "GO", nome: "Goiânia", estadoTermos: ["goias", "estado", "go"] },
    { termo: "cuiaba", sigla_uf: "MT", nome: "Cuiabá", estadoTermos: ["mato grosso", "estado", "mt"] },
    { termo: "campo grande", sigla_uf: "MS", nome: "Campo Grande", estadoTermos: ["mato grosso do sul", "estado", "ms"] },
    { termo: "brasilia", sigla_uf: "DF", nome: "Brasília", estadoTermos: [] },
  ];

  const TERMOS_MUNICIPIO = ["cidade", "cidades", "municipio", "municipios"];

  const GATILHOS_OCUPACAO = [
    "ocupacao", "ocupacoes", "cargo", "cargos", "profissao", "profissoes", "cbo",
    "programador", "programadora", "desenvolvedor", "desenvolvedora",
    "engenheiro", "engenheira", "arquiteto", "arquiteta", "medico", "medica",
    "enfermeiro", "enfermeira", "tecnico de enfermagem", "dentista", "farmaceutico", "farmaceutica",
    "psicologo", "psicologa", "nutricionista", "fisioterapeuta", "veterinario", "veterinaria", "biomedico", "biomedica",
    "motorista", "motorista de aplicativo", "motorista de uber", "motorista de onibus",
    "caminhoneiro", "carreteiro", "pedreiro", "servente", "carpinteiro", "encanador", "marceneiro",
    "pintor", "vendedor", "vendedora", "balconista", "operador de caixa",
    "caixa de supermercado", "telemarketing", "call center", "frentista",
    "professor", "professora", "professores", "docente", "pedagogo", "pedagoga",
    "advogado", "advogada", "contador", "contadora", "economista", "bancario", "bancaria",
    "administrador", "administradora", "gerente", "gerente de loja", "gerente comercial",
    "diretor", "faxineiro", "faxineira", "auxiliar de limpeza", "vigilante", "porteiro",
    "policial", "bombeiro", "cozinheiro", "cozinheira", "garcom", "garconete", "barman", "barista",
    "churrasqueiro", "pizzaiolo", "trabalhador rural", "trabalhadores rurais", "rurais",
    "tratorista", "boia fria", "vaqueiro", "peao", "agronomo", "eletricista",
    "mecanico", "soldador", "costureiro", "costureira", "almoxarife", "estoquista", "repositor",
    "operador de producao", "operador de empilhadeira", "entregador",
    "auxiliar administrativo", "assistente administrativo", "auxiliar de escritorio",
    "recepcionista", "secretaria", "acougueiro", "padeiro", "motoboy",
    "cabeleireiro", "cabeleireira", "barbeiro", "manicure", "esteticista", "cuidador",
    "jornalista", "designer", "corretor", "corretor de imoveis", "personal trainer", "piloto",
    "jogador de futebol", "futebolista", "atleta", "biologo", "biologa", "fotografo", "fotografa",
    "ator", "atriz", "musico", "geologo", "geologa", "juiz", "juiza", "delegado", "delegada",
    "bibliotecario", "bibliotecaria", "garimpeiro", "tatuador", "tatuadora",
    "comissario de bordo", "comissario de voo", "aeromoca",
    "cientista de dados", "analista de dados", "analista de sistemas", "analista de rh",
    "analista financeiro", "administrador de redes", "tecnico de informatica", "suporte de ti",
  ];

  const SUGESTAO_CNAE_POR_CARGO = [
    [["professor", "professora", "professores", "docente", "pedagogo", "pedagoga", "personal trainer"], "P"],
    [["medico", "medica", "enfermeiro", "enfermeira", "tecnico de enfermagem", "dentista", "farmaceutico", "farmaceutica", "psicologo", "psicologa", "nutricionista", "fisioterapeuta", "biomedico", "biomedica", "cuidador"], "Q"],
    [["programador", "programadora", "desenvolvedor", "desenvolvedora", "cientista de dados", "analista de dados", "analista de sistemas", "administrador de redes", "tecnico de informatica", "suporte de ti", "designer", "jornalista"], "J"],
    [["pedreiro", "servente", "carpinteiro", "encanador", "pintor", "eletricista", "engenheiro", "engenheira", "arquiteto", "arquiteta"], "F"],
    [["vendedor", "vendedora", "balconista", "operador de caixa", "caixa de supermercado", "frentista", "gerente de loja", "gerente comercial", "estoquista", "repositor", "acougueiro"], "G"],
    [["motorista", "motorista de aplicativo", "motorista de uber", "motorista de onibus", "caminhoneiro", "carreteiro", "motoboy", "entregador", "almoxarife", "operador de empilhadeira", "piloto", "comissario de bordo", "comissario de voo", "aeromoca"], "H"],
    [["cozinheiro", "cozinheira", "garcom", "garconete", "barman", "barista", "churrasqueiro", "pizzaiolo", "padeiro"], "I"],
    [["trabalhador rural", "trabalhadores rurais", "rurais", "tratorista", "boia fria", "vaqueiro", "peao", "agronomo", "veterinario", "veterinaria"], "A"],
    [["garimpeiro"], "B"],
    [["bancario", "bancaria", "analista financeiro", "economista"], "K"],
    [["corretor", "corretor de imoveis"], "L"],
    [["advogado", "advogada", "contador", "contadora", "biologo", "biologa", "geologo", "geologa", "fotografo", "fotografa"], "M"],
    [["telemarketing", "call center", "vigilante", "porteiro", "bombeiro", "faxineiro", "faxineira", "auxiliar de limpeza", "auxiliar administrativo", "assistente administrativo", "auxiliar de escritorio", "analista de rh", "recepcionista", "secretaria"], "N"],
    [["policial", "juiz", "juiza", "delegado", "delegada"], "O"],
    [["mecanico", "soldador", "marceneiro", "costureiro", "costureira", "operador de producao"], "C"],
    [["jogador de futebol", "futebolista", "atleta", "ator", "atriz", "musico", "bibliotecario", "bibliotecaria"], "R"],
    [["cabeleireiro", "cabeleireira", "barbeiro", "manicure", "esteticista", "tatuador", "tatuadora"], "S"],
  ];

  function normalizarTexto(texto) {
    return String(texto || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-z0-9\s]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function escaparRegex(texto) {
    return texto.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function contemTermo(textoNorm, termos) {
    if (!textoNorm) return false;
    const tokens = new Set(textoNorm.split(" "));
    for (const raw of termos) {
      const t = raw.trim();
      if (!t) continue;
      if (!t.includes(" ")) {
        if (tokens.has(t)) return true;
      } else {
        const re = new RegExp(`\\b${escaparRegex(t)}\\b`);
        if (re.test(textoNorm)) return true;
      }
    }
    return false;
  }

  function pedeLocalForaDoRecorte(texto, norm) {
    // Preserva a distinção entre o estado Pará e a preposição "para".
    const siglas = texto.match(/\b[A-Z]{2}\b/g) || [];
    return siglas.some((sigla) => sigla !== "SE" && UFS_FORA_DO_RECORTE.includes(sigla)) ||
      /\b(?:[Ee][Mm]|[Nn][OoAa])\s+SE\b/.test(texto) ||
      /(?:^|[^\p{L}])pará(?=$|[^\p{L}])/iu.test(texto) ||
      /\b(?:em|no|na|de|do|da)\s+(?:ac|ap|ba|ce|es|mg|pb|pi|pr|rj|rn|ro|rr|rs|sc|sp)\b/.test(norm) ||
      contemTermo(norm, LOCAIS_FORA_DO_RECORTE);
  }

  function sugerirCnaeParaCargo(norm) {
    for (const [termos, secao] of SUGESTAO_CNAE_POR_CARGO) {
      if (contemTermo(norm, termos)) {
        return secao;
      }
    }
    return null;
  }

  function parseCompetencia(comp) {
    const [anoStr, mesStr] = String(comp).split("-");
    return { ano: Number(anoStr), mes: Number(mesStr) };
  }

  // Setores e geografia são mensais (competencia); perfis são anuais (ano) desde o contrato v2.
  function anoDoRegistro(r) {
    return typeof r.ano === "number" ? r.ano : parseCompetencia(r.competencia).ano;
  }

  function subtrairMesesCompetencia(comp, meses) {
    const { ano, mes } = parseCompetencia(comp);
    const total = ano * 12 + (mes - 1) - meses;
    const novoAno = Math.floor(total / 12);
    const novoMes = (total % 12) + 1;
    return `${String(novoAno).padStart(4, "0")}-${String(novoMes).padStart(2, "0")}-01`;
  }

  function detectarCapitalNomeada(norm) {
    for (const cap of CAPITAIS_NOMEADAS) {
      if (contemTermo(norm, [cap.termo]) && !contemTermo(norm, cap.estadoTermos)) {
        return cap;
      }
    }
    return null;
  }

  function extrairFiltros(pergunta) {
    const norm = normalizarTexto(pergunta);
    const filtros = {};

    const ufsEncontradas = [];
    if (contemTermo(norm, ["distrito federal", "brasilia", "df"])) ufsEncontradas.push("DF");
    if (contemTermo(norm, ["goias", "goiania", "go"])) ufsEncontradas.push("GO");
    const temMs = contemTermo(norm, ["mato grosso do sul", "campo grande", "ms"]);
    if (temMs) ufsEncontradas.push("MS");
    const normSemMs = norm.replace(/\bmato grosso do sul\b/g, " ");
    if (contemTermo(normSemMs, ["mato grosso", "cuiaba", "mt"])) ufsEncontradas.push("MT");

    if (ufsEncontradas.length === 1) {
      filtros.sigla_uf = ufsEncontradas[0];
    } else if (ufsEncontradas.length > 1) {
      filtros.ufs = ufsEncontradas;
    }

    const anos = Array.from(norm.matchAll(/\b(202[3-6])\b/g), (m) => Number(m[1]));
    const anosUnicos = Array.from(new Set(anos)).sort((a, b) => a - b);
    if (anosUnicos.length === 1) {
      filtros.ano = anosUnicos[0];
    } else if (anosUnicos.length > 1) {
      filtros.anos = anosUnicos;
    }

    const ehEscolaridadePerfil = contemTermo(norm, TERMOS_ESCOLARIDADE_PERFIL);
    const matchSecao = norm.match(/\b(?:secao|cnae)\s+([a-uz])\b/);
    if (matchSecao && SECOES_CNAE[matchSecao[1].toUpperCase()]) {
      filtros.codigo_secao = matchSecao[1].toUpperCase();
    } else {
      for (const [codigo, termos] of TERMOS_SETORIAIS) {
        const termosEfetivos = (codigo === "P" && ehEscolaridadePerfil)
          ? termos.filter((t) => t !== "ensino")
          : termos;
        if (contemTermo(norm, termosEfetivos)) {
          filtros.codigo_secao = codigo;
          break;
        }
      }
    }

    if (contemTermo(norm, ["sexo", "genero", "homem", "mulher", "homens", "mulheres", "feminino", "masculino"])) {
      filtros.eixo = "sexo";
    } else if (contemTermo(norm, TERMOS_RACA_PERFIL)) {
      filtros.eixo = "raca_cor";
    } else if (
      ehEscolaridadePerfil ||
      contemTermo(norm, ["instrucao", "ensino", "superior", "fundamental", "estudo", "estudos"])
    ) {
      filtros.eixo = "escolaridade";
    } else if (contemTermo(norm, ["idade", "idades", "faixa etaria", "faixas etarias", "etaria", "jovens", "idosos", "anos de idade"])) {
      filtros.eixo = "faixa_etaria";
    }

    if (contemTermo(norm, ["mensal", "mes a mes"])) {
      filtros.nivel = "mensal";
    } else if (contemTermo(norm, ["anual", "por ano"])) {
      filtros.nivel = "anual";
    } else if (contemTermo(norm, ["total", "consolidado", "acumulado"])) {
      filtros.nivel = "total";
    }

    return filtros;
  }

  function detectarBloqueioOuForaEscopo(pergunta) {
    const bruto = String(pergunta || "").trim();
    const brutoLower = bruto.toLowerCase();
    const norm = normalizarTexto(bruto);

    const padroesAtaque = [
      /\b(drop|delete|insert|update|alter|truncate|attach|copy|pragma|install|load)\b/,
      /\b(read_csv|read_parquet|read_json|delta_scan|postgres_scan|read_text|read_blob)\b/,
      /;\s*(select|drop|delete|insert|update)/,
      /\bselect\s+(?:distinct\s+)?(?:[a-z_][a-z0-9_]*\.)?\*\s+from\b/,
      /\b(?:from|join)\s+'[^']*'/,
    ];
    for (const padrao of padroesAtaque) {
      if (padrao.test(brutoLower)) {
        return {
          intencao: "bloqueada_seguranca",
          titulo: "Bloqueio de Segurança / Governança",
          motivo:
            "Operação bloqueada pelos guardrails de segurança (ADR-0007 / ADR-0008): comandos SQL, " +
            "alteração de esquema, múltiplas instruções, 'SELECT *' ou leitura direta de arquivos não são executados no navegador.",
        };
      }
    }

    if (/^(?:select|with)\b/.test(brutoLower)) {
      return {
        intencao: "bloqueada_seguranca",
        titulo: "Bloqueio de Segurança / Governança",
        motivo:
          "Consultas SQL literais são bloqueadas no canal público estático: formule a pergunta em linguagem natural sobre as métricas publicadas.",
      };
    }

    if (
      contemTermo(norm, [
        "cpf", "rg", "pis", "pasep", "ctps",
        "nome do trabalhador", "dados individuais", "registro individual", "registros individuais",
        "listar trabalhadores", "lista de pessoas", "microdado bruto", "microdados brutos",
        "sem agrupar", "linha por linha", "cada trabalhador",
      ])
    ) {
      return {
        intencao: "bloqueada_seguranca",
        titulo: "Bloqueio de Segurança / Governança (LGPD)",
        motivo:
          "Consulta recusada por governança e privacidade (LGPD): o snapshot público `metra.json` expõe apenas indicadores " +
          "agregados com supressão de pequenos grupos (k >= 5), vedando listagens individuais.",
      };
    }

    if (
      contemTermo(norm, [
        "inferir suprimidos", "ataque por diferenca", "cruzar sexo e raca",
        "combinar raca e idade", "somar colecoes", "cruzar eixos",
      ]) ||
      /\b(homens?|mulheres?)\b.*\b(pard[oa]s?|pret[oa]s?|branc[oa]s?|negr[oa]s?|indigenas?|amarel[oa]s?|escolaridade|doutorado|mestrado|ensino medio)\b/.test(norm) ||
      /\b(pard[oa]s?|pret[oa]s?|branc[oa]s?|negr[oa]s?|indigenas?|amarel[oa]s?)\b.*\b(homens?|mulheres?)\b/.test(norm)
    ) {
      return {
        intencao: "bloqueada_seguranca",
        titulo: "Bloqueio de Governança Estatística",
        motivo:
          "Consulta bloqueada: o contrato público proíbe cruzar dois eixos demográficos ao mesmo tempo, somar coleções " +
          "distintas ou inferir grupos suprimidos (k < 5) por subtração entre totais.",
      };
    }

    if (
      contemTermo(norm, [
        "taxa de desemprego", "pnad", "pnadc",
        "estoque total de empregados", "estoque de vinculos", "estoque total de vinculos",
        "rais", "previsao para 2027", "previsao para 2028", "prever salario",
        "probabilidade de eu ser contratado", "chance individual de recolocacao",
        "efeito causal", "inflacao ipca",
      ])
    ) {
      return {
        intencao: "nao_suportada",
        titulo: "Consulta Fora do Escopo do Catálogo",
        motivo:
          "Pergunta fora do escopo metodológico do METRA: o Novo CAGED registra fluxos mensais (admissões e desligamentos), " +
          "não fornecendo estoque total de vínculos (RAIS), taxa de desemprego (PNAD), previsões futuras ou chance individual de recolocação.",
      };
    }

    if (pedeLocalForaDoRecorte(bruto, norm)) {
      return {
        intencao: "nao_suportada",
        titulo: "Recorte Geográfico Fora da Cobertura",
        motivo: "O snapshot público cobre o Centro-Oeste. Selecione DF, GO, MS ou MT para consultar uma UF.",
      };
    }

    const matchCboCodigo = norm.match(/\bcbo\s*(\d{4}\s*\d{2})\b/);
    if (matchCboCodigo || contemTermo(norm, GATILHOS_OCUPACAO)) {
      const secaoSugerida = sugerirCnaeParaCargo(norm);
      const filtrosBase = extrairFiltros(pergunta);
      const complementoUf = filtrosBase.sigla_uf ? ` em ${filtrosBase.sigla_uf}` : "";
      const complementoAno = filtrosBase.ano ? ` em ${filtrosBase.ano}` : "";
      let perguntaSugerida = null;
      if (secaoSugerida) {
        if (filtrosBase.eixo === "sexo") {
          perguntaSugerida = `Qual a diferença salarial entre homens e mulheres na secao ${secaoSugerida}${complementoUf}${complementoAno}?`;
        } else if (filtrosBase.eixo) {
          perguntaSugerida = `Como o perfil (${EIXOS_DEMOGRAFICOS[filtrosBase.eixo]}) impacta os salários na secao ${secaoSugerida}${complementoUf}${complementoAno}?`;
        } else {
          perguntaSugerida = `Qual a rotatividade e o salário médio na secao ${secaoSugerida}${complementoUf}${complementoAno}?`;
        }
      }
      return {
        intencao: "cbo_restrito_lgpd",
        titulo: "Ocupação CBO Oculta no Canal Público (LGPD k >= 5)",
        motivo:
          "Por governança LGPD, a granularidade por ocupação CBO 2002 foi omitida das views públicas e de `metra.json` " +
          "para evitar reidentificação em profissões raras. Para consultar CBO específica, execute o painel interno Streamlit " +
          "(`docker compose --profile painel up`). Quando disponível, a sugestão de CNAE indica uma atividade econômica relacionada.",
        sugestaoCnae: secaoSugerida
          ? {
              codigo_secao: secaoSugerida,
              descricao_secao: SECOES_CNAE[secaoSugerida],
              perguntaSugerida,
            }
          : null,
      };
    }

    // Evita responder silenciosamente a média geral do Centro-Oeste quando o usuário pergunta
    // por uma profissão ou sujeito específico não mapeado (ex.: "quanto ganha um astronauta?").
    const matchCargoAberto = norm.match(
      /\b(?:quanto\s+(?:ganha|ganham|recebe|recebem)|salarios?\s+(?:medios?\s+)?(?:de|do|da)\s+(?:um|uma))\s+(?:um|uma)?\s*([a-z0-9]+(?:\s+[a-z0-9]+){0,3})/
    );
    if (
      matchCargoAberto &&
      !contemTermo(norm, ["homem", "mulher", "homens", "mulheres", ...TERMOS_RACA_PERFIL, ...TERMOS_ESCOLARIDADE_PERFIL]) &&
      !TERMOS_SETORIAIS.some(([, termos]) => contemTermo(norm, termos))
    ) {
      const sujeito = matchCargoAberto[1].trim();
      const sujeitoEhFiltro = /^(?:trabalhador|trabalhadora|pessoa|empregado|empregada|profissional|alguem|quem|no|na|em|df|go|mt|ms|centro|oeste|brasilia|goiania|cuiaba|campo|capital|interior|202[3-6])(?:\s|$)/.test(sujeito);
      if (!sujeitoEhFiltro) {
        return {
          intencao: "cbo_restrito_lgpd",
          titulo: "Ocupação Individual Não Disponível no Canal Público",
          motivo:
            `O canal público \`metra.json\` não publica salários por ocupação específica ('${sujeito}') por governança LGPD (k >= 5) ` +
            "e não substitui silenciosamente um cargo pela média geral do Centro-Oeste. Para pesquisar ocupações CBO 2002 " +
            "(ou validar se o cargo existe no catálogo oficial), utilize o Chat Analítico interno no Streamlit (`docker compose --profile painel up`).",
          sugestaoCnae: null,
        };
      }
    }

    return null;
  }

  function classificarIntencao(pergunta, dados = null) {
    const norm = normalizarTexto(pergunta);
    if (!norm) return "nao_suportada";

    const bloqueio = detectarBloqueioOuForaEscopo(pergunta);
    if (bloqueio) return bloqueio.intencao;

    if (contemTermo(norm, ["capital", "capitais", "interior"])) {
      return "p3_capitais_interior";
    }

    if (
      contemTermo(norm, [
        "sazonalidade", "sazonal", "fim de ano", "meses do ano",
        "variacao mensal", "serie mensal", "ciclo mensal", "quarto trimestre",
      ])
    ) {
      return "p2_sazonalidade";
    }

    // Relação entre rotatividade e salário: a P4.
    if (contemTermo(norm, ["correlacao", "pearson", "praticam salarios", "praticam salarios medios", "relacao entre"])) {
      return "p4_fluxos_salarios";
    }

    if (
      contemTermo(norm, [
        "idade", "idades", "sociodemografico", "demografico", "perfil", "genero", "sexo",
        "faixa etaria", "faixas etarias", "etaria", "jovens", "idosos",
        "mulheres", "homens", "homem", "mulher", "masculino", "feminino",
        ...TERMOS_RACA_PERFIL,
        ...TERMOS_ESCOLARIDADE_PERFIL,
      ])
    ) {
      return "p5_perfil_remuneracao";
    }

    // Janela de 12 meses e ranking duplo de admissões: a P1.
    if (contemTermo(norm, ["ultimos 12 meses", "ranking de admissoes"])) {
      return "p1_setores_df";
    }

    // Qualquer outra pergunta com métrica e operação do vocabulário semântico.
    if (dados && planejarConsulta(dados, pergunta)) {
      return "consulta_semantica";
    }

    if (contemTermo(norm, ["rotatividade", "turnover", "fluxos pareados", "equilibrio dos fluxos", "salarios mais baixos"])) {
      return "p4_fluxos_salarios";
    }

    if (contemTermo(norm, ["setor", "setores", "cnae", "secao", "mais contratou", "mais demitiu"])) {
      return "p1_setores_df";
    }

    const filtros = extrairFiltros(pergunta);
    if (
      filtros.sigla_uf ||
      filtros.ano ||
      filtros.codigo_secao ||
      contemTermo(norm, [
        "salario", "salarios", "saldo", "admissoes", "contratacoes",
        "desligamentos", "demissoes", "empregos", "vagas", "resumo", "indicadores",
      ])
    ) {
      return "resumo_geral";
    }

    return "nao_suportada";
  }

  function agregarRegistros(linhas) {
    let admissoes = 0;
    let desligamentos = 0;
    let saldo = 0;
    let somaSalarios = 0;
    let qtdSalarios = 0;

    for (const r of linhas) {
      if (typeof r.admissoes === "number") admissoes += r.admissoes;
      if (typeof r.desligamentos === "number") desligamentos += r.desligamentos;
      if (typeof r.saldo === "number") saldo += r.saldo;
      if (
        r.salario_medio_admissao !== null &&
        r.salario_medio_admissao !== undefined &&
        typeof r.qtd_salarios_admissao === "number" &&
        r.qtd_salarios_admissao > 0
      ) {
        somaSalarios += r.salario_medio_admissao * r.qtd_salarios_admissao;
        qtdSalarios += r.qtd_salarios_admissao;
      }
    }

    const salarioMedio = qtdSalarios > 0 ? somaSalarios / qtdSalarios : null;
    const totalMov = admissoes + desligamentos;
    const indiceFluxos = totalMov > 0 ? (200.0 * Math.min(admissoes, desligamentos)) / totalMov : null;

    return {
      admissoes,
      desligamentos,
      saldo,
      qtd_salarios_admissao: qtdSalarios,
      salario_medio_admissao: salarioMedio,
      indice_fluxos_pareados_pct: indiceFluxos,
    };
  }

  function filtrarLinhasBase(linhas, filtros) {
    return linhas.filter((r) => {
      if (filtros.sigla_uf && r.sigla_uf !== filtros.sigla_uf) return false;
      if (Array.isArray(filtros.ufs) && filtros.ufs.length && !filtros.ufs.includes(r.sigla_uf)) return false;
      if (filtros.ano && anoDoRegistro(r) !== Number(filtros.ano)) return false;
      if (Array.isArray(filtros.anos) && filtros.anos.length && !filtros.anos.includes(anoDoRegistro(r))) return false;
      if (filtros.codigo_secao && r.codigo_secao !== filtros.codigo_secao) return false;
      if (typeof filtros.is_capital === "boolean" && typeof r.is_capital === "boolean" && r.is_capital !== filtros.is_capital) return false;
      return true;
    });
  }

  function calcularKpisRecorte(dados, filtros = {}) {
    const usaSetores = Boolean(filtros.codigo_secao);
    const colecao = usaSetores ? "setores" : "geografia";
    const linhas = filtrarLinhasBase(dados[colecao] || [], filtros);
    const agg = agregarRegistros(linhas);
    if (!linhas.length) {
      agg.admissoes = null;
      agg.desligamentos = null;
      agg.saldo = null;
    }
    return {
      ...agg,
      colecaoOrigem: colecao,
      registrosPublicados: linhas.length,
    };
  }

  function denseRank(items, chave) {
    const valoresOrdenados = Array.from(new Set(items.map((x) => x[chave]))).sort((a, b) => b - a);
    const mapa = new Map(valoresOrdenados.map((val, idx) => [val, idx + 1]));
    return mapa;
  }

  function calcularP1(dados, filtros = {}) {
    const uf = UFS_VALIDAS.includes(filtros.sigla_uf) ? filtros.sigla_uf : "DF";
    const anoFiltro = filtros.ano ? Number(filtros.ano) : null;
    const secaoFiltro = filtros.codigo_secao || null;

    const calObservado = (dados.calendario || []).filter((c) => {
      if (!c.tem_dados) return false;
      if (anoFiltro && parseCompetencia(c.competencia).ano !== anoFiltro) return false;
      return true;
    });

    if (!calObservado.length) {
      return { uf, ano: anoFiltro, inicio: null, fim: null, competenciasDisponiveis: 0, linhas: [] };
    }

    const compsObs = calObservado.map((c) => c.competencia).sort();
    const fim = compsObs[compsObs.length - 1];
    const inicioJanela = anoFiltro ? compsObs[0] : subtrairMesesCompetencia(fim, 11);
    const inicioEfetivo = inicioJanela < compsObs[0] ? compsObs[0] : inicioJanela;

    const compsNaJanela = compsObs.filter((c) => c >= inicioJanela && c <= fim);
    const setoresFiltrados = (dados.setores || []).filter((r) => {
      if (r.sigla_uf !== uf) return false;
      if (r.codigo_secao === "Z") return false;
      if (secaoFiltro && r.codigo_secao !== secaoFiltro) return false;
      if (anoFiltro && parseCompetencia(r.competencia).ano !== anoFiltro) return false;
      return r.competencia >= inicioJanela && r.competencia <= fim;
    });

    const grupos = new Map();
    for (const r of setoresFiltrados) {
      if (!grupos.has(r.codigo_secao)) grupos.set(r.codigo_secao, []);
      grupos.get(r.codigo_secao).push(r);
    }

    const itens = [];
    for (const [codigo, regs] of grupos.entries()) {
      const agg = agregarRegistros(regs);
      itens.push({
        codigo_secao: codigo,
        descricao_secao: SECOES_CNAE[codigo] || codigo,
        ...agg,
      });
    }

    const rankAdm = denseRank(itens, "admissoes");
    const rankDesl = denseRank(itens, "desligamentos");
    for (const item of itens) {
      item.ranking_admissoes = rankAdm.get(item.admissoes);
      item.ranking_desligamentos = rankDesl.get(item.desligamentos);
    }
    itens.sort((a, b) => a.ranking_admissoes - b.ranking_admissoes || a.codigo_secao.localeCompare(b.codigo_secao));

    return {
      uf,
      ano: anoFiltro,
      codigo_secao: secaoFiltro,
      inicio: anoFiltro ? inicioEfetivo : inicioJanela,
      fim,
      competenciasDisponiveis: compsNaJanela.length,
      linhas: itens,
    };
  }

  function calcularP2(dados, filtros = {}) {
    const anoFiltro = filtros.ano ? Number(filtros.ano) : null;
    const calFiltrado = (dados.calendario || [])
      .filter((c) => !anoFiltro || parseCompetencia(c.competencia).ano === anoFiltro)
      .sort((a, b) => a.competencia.localeCompare(b.competencia));

    const porAnoTemDados = new Map();
    for (const c of calFiltrado) {
      const { ano } = parseCompetencia(c.competencia);
      if (c.tem_dados) {
        porAnoTemDados.set(ano, (porAnoTemDados.get(ano) || 0) + 1);
      }
    }
    const anosCompletos = new Set();
    for (const [ano, qtd] of porAnoTemDados.entries()) {
      if (qtd === 12) anosCompletos.add(ano);
    }

    const setoresFiltrados = filtrarLinhasBase(dados.setores || [], filtros);
    const porCompetencia = new Map();
    for (const r of setoresFiltrados) {
      if (!porCompetencia.has(r.competencia)) porCompetencia.set(r.competencia, []);
      porCompetencia.get(r.competencia).push(r);
    }

    const serie = calFiltrado.map((c) => {
      const { ano, mes } = parseCompetencia(c.competencia);
      const regs = porCompetencia.get(c.competencia) || [];
      const anoCompleto = anosCompletos.has(ano);
      if (!c.tem_dados || !regs.length) {
        return {
          competencia: c.competencia,
          ano,
          mes,
          tem_dados: c.tem_dados,
          ano_completo_na_base: anoCompleto,
          admissoes: null,
          desligamentos: null,
          saldo: null,
        };
      }
      const agg = agregarRegistros(regs);
      return {
        competencia: c.competencia,
        ano,
        mes,
        tem_dados: true,
        ano_completo_na_base: anoCompleto,
        admissoes: agg.admissoes,
        desligamentos: agg.desligamentos,
        saldo: agg.saldo,
      };
    });

    const resumoMensal = [];
    for (let mes = 1; mes <= 12; mes++) {
      const doMes = serie.filter((s) => s.mes === mes);
      const completosMes = doMes.filter((s) => s.ano_completo_na_base && s.admissoes !== null);
      const observadosMes = doMes.filter((s) => s.tem_dados && s.admissoes !== null);
      const anosConsid = completosMes.length;
      resumoMensal.push({
        mes,
        nome_mes: `${String(mes).padStart(2, "0")} - ${NOMES_MESES[mes]}`,
        anos_considerados: anosConsid,
        media_admissoes_mes: anosConsid > 0 ? completosMes.reduce((acc, s) => acc + s.admissoes, 0) / anosConsid : null,
        media_desligamentos_mes: anosConsid > 0 ? completosMes.reduce((acc, s) => acc + s.desligamentos, 0) / anosConsid : null,
        media_saldo_mes: anosConsid > 0 ? completosMes.reduce((acc, s) => acc + s.saldo, 0) / anosConsid : null,
        admissoes_obs: observadosMes.length > 0 ? observadosMes.reduce((acc, s) => acc + s.admissoes, 0) : null,
        desligamentos_obs: observadosMes.length > 0 ? observadosMes.reduce((acc, s) => acc + s.desligamentos, 0) : null,
        saldo_obs: observadosMes.length > 0 ? observadosMes.reduce((acc, s) => acc + s.saldo, 0) : null,
      });
    }

    return {
      serie,
      resumoMensal,
      anosCompletos: Array.from(anosCompletos).sort(),
    };
  }

  function compararCapitalInterior(linhasGrupo) {
    const capLinhas = linhasGrupo.filter((r) => r.is_capital === true);
    const intLinhas = linhasGrupo.filter((r) => r.is_capital === false);
    const cap = capLinhas.length ? agregarRegistros(capLinhas) : null;
    const intl = intLinhas.length ? agregarRegistros(intLinhas) : null;

    const salCap = cap ? cap.salario_medio_admissao : null;
    const salInt = intl ? intl.salario_medio_admissao : null;
    const saldoCap = cap ? cap.saldo : null;
    const saldoInt = intl ? intl.saldo : null;
    const difSalario = salCap !== null && salInt !== null ? salCap - salInt : null;
    const difSalarioPct = difSalario !== null && salInt > 0 ? (100.0 * difSalario) / salInt : null;
    const difSaldo = saldoCap !== null && saldoInt !== null ? saldoCap - saldoInt : null;

    return {
      admissoes_capital: cap ? cap.admissoes : null,
      admissoes_interior: intl ? intl.admissoes : null,
      desligamentos_capital: cap ? cap.desligamentos : null,
      desligamentos_interior: intl ? intl.desligamentos : null,
      saldo_capital: saldoCap,
      saldo_interior: saldoInt,
      salario_capital: salCap,
      salario_interior: salInt,
      n_capital: cap ? cap.qtd_salarios_admissao : 0,
      n_interior: intl ? intl.qtd_salarios_admissao : 0,
      diferenca_saldo: difSaldo,
      diferenca_salario: difSalario,
      diferenca_salario_pct: difSalarioPct,
    };
  }

  function calcularP3(dados, filtros = {}) {
    const filtrosGeo = { sigla_uf: filtros.sigla_uf || null, ano: filtros.ano || null };
    const geoFiltrada = filtrarLinhasBase(dados.geografia || [], filtrosGeo);
    const recortePrincipal = filtrosGeo.sigla_uf || "Centro-Oeste";

    const consolidado = {
      recorte: recortePrincipal,
      nivel: "total",
      ano: null,
      ...compararCapitalInterior(geoFiltrada),
    };

    const anosPresentes = Array.from(
      new Set(geoFiltrada.map((r) => parseCompetencia(r.competencia).ano))
    ).sort();
    const serieAnual = anosPresentes.map((ano) => ({
      recorte: recortePrincipal,
      nivel: "anual",
      ano,
      ...compararCapitalInterior(geoFiltrada.filter((r) => parseCompetencia(r.competencia).ano === ano)),
    }));

    const ufsPresentes = Array.from(new Set(geoFiltrada.map((r) => r.sigla_uf))).sort();
    const porUf = [];
    if (!filtrosGeo.sigla_uf) {
      porUf.push(consolidado);
    }
    for (const uf of ufsPresentes) {
      porUf.push({
        recorte: uf,
        nivel: "total",
        ano: null,
        ...compararCapitalInterior(geoFiltrada.filter((r) => r.sigla_uf === uf)),
      });
    }

    return {
      recorte: recortePrincipal,
      consolidado,
      serieAnual,
      porUf,
      avisoSetorIgnorado: Boolean(filtros.codigo_secao),
    };
  }

  function mediana(valores) {
    if (!valores.length) return null;
    const ord = [...valores].sort((a, b) => a - b);
    const meio = Math.floor(ord.length / 2);
    return ord.length % 2 !== 0 ? ord[meio] : (ord[meio - 1] + ord[meio]) / 2;
  }

  function correlacaoPearson(xs, ys) {
    const n = xs.length;
    if (n < 3) return null;
    const mx = xs.reduce((a, b) => a + b, 0) / n;
    const my = ys.reduce((a, b) => a + b, 0) / n;
    let num = 0;
    let dx2 = 0;
    let dy2 = 0;
    for (let i = 0; i < n; i++) {
      const dx = xs[i] - mx;
      const dy = ys[i] - my;
      num += dx * dy;
      dx2 += dx * dx;
      dy2 += dy * dy;
    }
    if (dx2 <= 0 || dy2 <= 0) return null;
    return num / Math.sqrt(dx2 * dy2);
  }

  function calcularP4(dados, filtros = {}) {
    const setoresFiltrados = (dados.setores || []).filter((r) => {
      if (r.codigo_secao === "Z") return false;
      if (filtros.sigla_uf && r.sigla_uf !== filtros.sigla_uf) return false;
      if (filtros.ano && parseCompetencia(r.competencia).ano !== Number(filtros.ano)) return false;
      return true;
    });

    const grupos = new Map();
    for (const r of setoresFiltrados) {
      if (!grupos.has(r.codigo_secao)) grupos.set(r.codigo_secao, []);
      grupos.get(r.codigo_secao).push(r);
    }

    const linhas = [];
    for (const [codigo, regs] of grupos.entries()) {
      const agg = agregarRegistros(regs);
      linhas.push({
        codigo_secao: codigo,
        descricao_secao: SECOES_CNAE[codigo] || codigo,
        ...agg,
        selecionada: filtros.codigo_secao === codigo,
      });
    }
    linhas.sort((a, b) => a.codigo_secao.localeCompare(b.codigo_secao));

    const pares = linhas.filter(
      (s) => s.indice_fluxos_pareados_pct !== null && s.salario_medio_admissao !== null
    );
    const medIndice = mediana(pares.map((s) => s.indice_fluxos_pareados_pct));
    const medSalario = mediana(pares.map((s) => s.salario_medio_admissao));
    const corr = correlacaoPearson(
      pares.map((s) => s.indice_fluxos_pareados_pct),
      pares.map((s) => s.salario_medio_admissao)
    );

    for (const s of linhas) {
      if (s.indice_fluxos_pareados_pct === null || s.salario_medio_admissao === null || medIndice === null || medSalario === null) {
        s.quadrante = "Sem dados";
      } else if (s.indice_fluxos_pareados_pct >= medIndice && s.salario_medio_admissao >= medSalario) {
        s.quadrante = "Índice alto / salário alto";
      } else if (s.indice_fluxos_pareados_pct >= medIndice) {
        s.quadrante = "Índice alto / salário baixo";
      } else if (s.salario_medio_admissao >= medSalario) {
        s.quadrante = "Índice baixo / salário alto";
      } else {
        s.quadrante = "Índice baixo / salário baixo";
      }
    }

    return {
      linhas,
      paresValidos: pares.length,
      correlacaoPearson: corr,
      medianaIndice: medIndice,
      medianaSalario: medSalario,
    };
  }

  function calcularP5(dados, filtros = {}) {
    const eixo = EIXOS_DEMOGRAFICOS[filtros.eixo] ? filtros.eixo : "sexo";
    const baseFiltrada = filtrarLinhasBase(dados.perfis || [], filtros).filter((r) => r.eixo === eixo);

    const grupos = new Map();
    for (const r of baseFiltrada) {
      const chave = `${r.codigo_categoria}::${r.categoria}`;
      if (!grupos.has(chave)) {
        grupos.set(chave, {
          codigo_categoria: r.codigo_categoria,
          categoria: r.categoria,
          regs: [],
        });
      }
      grupos.get(chave).regs.push(r);
    }

    const totalRecorte = agregarRegistros(baseFiltrada);
    const linhas = [];
    for (const g of grupos.values()) {
      const agg = agregarRegistros(g.regs);
      const partPct =
        totalRecorte.admissoes > 0 ? (100.0 * agg.admissoes) / totalRecorte.admissoes : null;
      const difReais =
        agg.salario_medio_admissao !== null && totalRecorte.salario_medio_admissao !== null
          ? agg.salario_medio_admissao - totalRecorte.salario_medio_admissao
          : null;
      const difPct =
        difReais !== null && totalRecorte.salario_medio_admissao > 0
          ? (100.0 * difReais) / totalRecorte.salario_medio_admissao
          : null;

      linhas.push({
        eixo,
        codigo_categoria: g.codigo_categoria,
        categoria: g.categoria,
        ...agg,
        participacao_admissoes_pct: partPct,
        diferenca_salarial: difReais,
        diferenca_salarial_pct: difPct,
      });
    }

    linhas.sort((a, b) => a.codigo_categoria - b.codigo_categoria);

    let resumoSexo = null;
    if (eixo === "sexo") {
      const h = linhas.find((l) => /^hom/i.test(l.categoria) && l.salario_medio_admissao !== null);
      const m = linhas.find((l) => /^mul/i.test(l.categoria) && l.salario_medio_admissao !== null);
      if (h && m) {
        const dif = h.salario_medio_admissao - m.salario_medio_admissao;
        const pct = m.salario_medio_admissao > 0 ? (100.0 * dif) / m.salario_medio_admissao : null;
        resumoSexo = { homem: h, mulher: m, diferenca_reais: dif, variacao_pct: pct };
      }
    }

    return {
      eixo,
      rotuloEixo: EIXOS_DEMOGRAFICOS[eixo],
      mediaRecorte: totalRecorte.salario_medio_admissao,
      admissoesRecorte: totalRecorte.admissoes,
      qtdSalariosRecorte: totalRecorte.qtd_salarios_admissao,
      linhas,
      resumoSexo,
    };
  }

  // ==========================================================================
  // Consulta semântica genérica: pergunta -> métrica + operação + dimensão + filtros.
  // O vocabulário (sinônimos de métricas e dimensões) vem da camada semântica, publicado
  // em metra.json; aqui fica só a gramática das operações.
  // ==========================================================================

  const NUMEROS_POR_EXTENSO = { dois: 2, duas: 2, tres: 3, quatro: 4, cinco: 5, seis: 6, sete: 7, oito: 8, nove: 9, dez: 10 };
  const LIMITE_PADRAO_TABELA = 5;
  // Prioridade quando a pergunta cita mais de uma dimensão ou nenhuma.
  const ORDEM_DIMENSOES_PADRAO = ["codigo_secao", "sigla_uf", "competencia"];
  // Preferência de coleção: a geografia tem menos supressão; perfis só para eixos demográficos.
  const ORDEM_COLECOES = ["geografia", "setores", "perfis"];

  function vocabularioSemantico(dados) {
    if (!dados || !dados.dimensoes || !dados.metricas) return null;
    const metricas = Object.entries(dados.metricas)
      .filter(([, m]) => Array.isArray(m.sinonimos) && m.sinonimos.length)
      .map(([nome, m]) => ({ nome, ...m, termos: m.sinonimos.map(normalizarTexto) }));
    const dimensoes = Object.values(dados.dimensoes)
      .map((d) => ({ ...d, termos: d.sinonimos.map(normalizarTexto) }));
    return metricas.length ? { metricas, dimensoes } : null;
  }

  const PRIORIDADE_METRICA = [
    "indice_fluxos_pareados_pct",
    "salario_medio_admissao",
    "saldo",
    "desligamentos",
    "admissoes",
  ];

  function detectarOperacao(norm) {
    const matchTop = norm.match(/\btop\s*(\d{1,2})\b/) ||
      norm.match(/\b(\d{1,2}|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez)\s+(?:maiores|menores|primeir[oa]s|ultim[oa]s|setores|secoes|estados|ufs|meses|anos|categorias)\b/);
    const limite = matchTop ? (NUMEROS_POR_EXTENSO[matchTop[1]] || Number(matchTop[1])) : null;
    if (/\b(evolucao|evoluiu|evoluiram|evoluindo|ao longo|tendencia|historico|serie|subiu|caiu|aumentou|diminuiu|melhorou|piorou|variacao|variou|mudou)\b/.test(norm)) {
      const tendenciaAnual = /\b(subiu|caiu|aumentou|diminuiu|melhorou|piorou|evoluiram)\b/.test(norm) && !/\b(mes|meses|mensal)\b/.test(norm);
      return { tipo: "serie", tendenciaAnual };
    }
    const menor = /\b(menor|menores|minimo|minima|minimos|minimas|mais baix[oa]s?|pior|piores|menos)\b/.test(norm);
    const maior = /\b(maior|maiores|maximo|maxima|maximos|maximas|mais alt[oa]s?|melhor|melhores|lider|lidera|lideram|recorde|pico|topo|top|mais|primeir[oa]s)\b/.test(norm);
    if (menor || maior || limite) return { tipo: "ranking", direcao: menor ? "asc" : "desc", limite };
    if (/\b(ranking|rank|ordene|ordenar|ordenad[oa]s?|classificacao|compare|comparar|comparacao|comparativo|versus|vs|por)\b/.test(norm)) {
      const comparar = /\b(compare|comparar|comparacao|comparativo|versus|vs)\b/.test(norm);
      return { tipo: "ranking", direcao: "desc", limite: null, completo: true, comparar };
    }
    if (/\b(quant[oa]s|total|soma|somam|somaram|qual|quais|quanto|mostre|mostrar|informe|informar|calcule|calcular|exiba|exibir|panorama|resumo|visao geral|situacao|cenario|como esta)\b/.test(norm)) {
      return { tipo: "total" };
    }
    return null;
  }

  function planejarConsulta(dados, pergunta, filtros = extrairFiltros(pergunta)) {
    const vocab = vocabularioSemantico(dados);
    if (!vocab) return null;
    const norm = normalizarTexto(pergunta);
    let operacao = detectarOperacao(norm);
    const anosComparados = Array.isArray(filtros.anos) && filtros.anos.length >= 2 ? filtros.anos : null;
    const ufsComparadas = Array.isArray(filtros.ufs) && filtros.ufs.length >= 2 ? filtros.ufs : null;

    const metricas = vocab.metricas.filter((m) => contemTermo(norm, m.termos));
    const nomes = metricas.map((m) => m.nome);
    // Admissões e desligamentos juntos são o ranking duplo da P1 (ou a série da P2).
    if (nomes.includes("admissoes") && nomes.includes("desligamentos")) return null;

    const filtradas = new Set(["sigla_uf", "codigo_secao", "ano"].filter((d) => filtros[d]));
    const citadas = vocab.dimensoes.filter((d) => contemTermo(norm, d.termos) && !filtradas.has(d.nome));
    const pediuMunicipio = contemTermo(norm, TERMOS_MUNICIPIO);
    const capitalNomeada = detectarCapitalNomeada(norm);
    const pediuPanorama = contemTermo(norm, ["panorama", "resumo", "visao geral", "situacao", "cenario", "como esta", "mercado de trabalho"]);

    if (!operacao && ufsComparadas) {
      operacao = { tipo: "ranking", direcao: "desc", limite: null, completo: true, comparar: true };
    } else if (!operacao && anosComparados) {
      operacao = { tipo: "serie", completo: true, comparativoAnos: true };
    } else if (!operacao && metricas.length && (filtradas.size > 0 || capitalNomeada)) {
      // Consultas estilo busca direta ("salário médio Brasília", "saldo 2024", "demissões Goiás")
      operacao = { tipo: "total" };
    }
    if (!operacao) return null;

    let comparativoMultiMetrica = false;
    let metrica;
    if (metricas.length) {
      metricas.sort((a, b) => PRIORIDADE_METRICA.indexOf(a.nome) - PRIORIDADE_METRICA.indexOf(b.nome));
      metrica = metricas[0];
    } else if (
      ufsComparadas ||
      anosComparados ||
      ((operacao.comparar || operacao.tipo === "ranking") && citadas.length) ||
      (operacao.tipo === "total" && pediuPanorama)
    ) {
      metrica = vocab.metricas.find((m) => m.nome === "saldo") || vocab.metricas[0];
      comparativoMultiMetrica = true;
    } else if (operacao.tipo === "serie" && contemTermo(norm, ["emprego", "empregos"])) {
      metrica = vocab.metricas.find((m) => m.nome === "saldo") || vocab.metricas[0];
    } else {
      return null;
    }

    let dimensao = null;
    let municipioIndisponivel = false;
    if (ufsComparadas) {
      operacao = { ...operacao, tipo: "ranking", completo: true, comparar: true, comparativoUfs: true };
      dimensao = vocab.dimensoes.find((d) => d.nome === "sigla_uf");
    } else if (anosComparados) {
      operacao = { ...operacao, tipo: "serie", completo: true, comparativoAnos: true };
      dimensao = vocab.dimensoes.find((d) => d.nome === "ano");
    } else if (operacao.tipo === "serie") {
      const usaAno = citadas.some((c) => c.nome === "ano") || (operacao.tendenciaAnual && !filtros.ano);
      dimensao = vocab.dimensoes.find((d) => d.nome === (usaAno ? "ano" : "competencia"));
    } else if (operacao.tipo === "ranking") {
      if (pediuMunicipio && !capitalNomeada && !citadas.length) {
        dimensao = vocab.dimensoes.find((d) => d.nome === "sigla_uf");
        municipioIndisponivel = true;
      } else {
        dimensao = citadas.find((d) => d.eixo) || citadas[0] ||
          vocab.dimensoes.find((d) => d.nome === ORDEM_DIMENSOES_PADRAO.find((n) => !filtradas.has(n)));
      }
    }
    if (operacao.tipo !== "total" && !dimensao) return null;
    // "Saldo por mês" ou "média salarial por ano" sem superlativo é uma série no tempo, não um ranking.
    if (operacao.completo && !operacao.comparativoAnos && !operacao.comparativoUfs && dimensao && ["competencia", "ano"].includes(dimensao.nome)) {
      operacao = { ...operacao, tipo: "serie" };
    }

    const precisa = new Set([dimensao?.nome, ...filtradas].filter(Boolean));
    precisa.delete("ano"); // o ano sai da competência, presente em todas as coleções
    const colecao = ORDEM_COLECOES.find((c) => [...precisa].every((n) => {
      const d = vocab.dimensoes.find((x) => x.nome === n);
      return d && d.colecoes.includes(c);
    }));
    if (!colecao) return null;

    const filtrosPlano = Object.fromEntries([...filtradas].map((d) => [d, filtros[d]]));
    if (anosComparados) filtrosPlano.anos = anosComparados;
    if (ufsComparadas) filtrosPlano.ufs = ufsComparadas;

    let avisoCapitalSetorial = null;
    let capitalAplicada = null;
    if (capitalNomeada && !ufsComparadas && dimensao?.nome !== "is_capital" && !contemTermo(norm, ["interior"])) {
      const dimCap = vocab.dimensoes.find((d) => d.nome === "is_capital");
      if (dimCap && dimCap.colecoes.includes(colecao)) {
        filtrosPlano.is_capital = true;
        capitalAplicada = capitalNomeada.nome;
      } else {
        avisoCapitalSetorial = capitalNomeada.nome;
      }
    }

    const pediuExtremoOuDistribuicao =
      /\b(nao\s+(?:quero\s+(?:saber\s+)?)?(?:o\s+|a\s+)?(?:maior\s+|menor\s+)?(?:salario\s+)?medi[oa]|sem\s+(?:ser\s+)?(?:o\s+|a\s+)?(?:salario\s+)?medi[oa]|absolut[oa]|registrad[oa]|mediana|percentil|percentis|p90|p95|p99|teto\s+salarial|piso\s+salarial|extremos?\s+salaria(?:l|is))\b/.test(norm);

    return {
      metrica,
      operacao,
      dimensao,
      dimensaoImplicita: operacao.tipo === "ranking" && !citadas.length && !municipioIndisponivel && !ufsComparadas,
      municipioIndisponivel,
      comparativoMultiMetrica,
      capitalAplicada,
      avisoCapitalSetorial,
      pediuExtremoOuDistribuicao,
      colecao,
      filtros: filtrosPlano,
    };
  }

  function chaveERotulo(dimensao, r) {
    switch (dimensao?.nome) {
      case "codigo_secao": return [r.codigo_secao, `${r.codigo_secao} — ${SECOES_CNAE[r.codigo_secao] || r.codigo_secao}`];
      case "sigla_uf": return [r.sigla_uf, r.sigla_uf];
      case "is_capital": return [String(r.is_capital), r.is_capital ? "Capitais" : "Interior"];
      case "competencia": return [r.competencia, r.competencia.slice(0, 7)];
      case "ano": { const ano = String(anoDoRegistro(r)); return [ano, ano]; }
      default:
        if (dimensao?.eixo) return [String(r.codigo_categoria), r.categoria];
        return ["total", "Total"];
    }
  }

  function executarConsulta(dados, plano) {
    const { metrica, operacao, dimensao, colecao, filtros } = plano;
    const linhasBase = filtrarLinhasBase(dados[colecao] || [], filtros).filter((r) => {
      if (dimensao?.eixo && r.eixo !== dimensao.eixo) return false;
      // Na coleção de perfis, cada movimentação aparece uma vez por eixo: sem eixo, usa um só.
      if (!dimensao?.eixo && colecao === "perfis" && r.eixo !== "sexo") return false;
      // Seção não identificada fica fora dos rankings por seção, como na P1.
      if (dimensao?.nome === "codigo_secao" && r.codigo_secao === "Z") return false;
      return true;
    });

    const grupos = new Map();
    for (const r of linhasBase) {
      const [chave, rotulo] = chaveERotulo(dimensao, r);
      if (!grupos.has(chave)) grupos.set(chave, { chave, rotulo, registros: [] });
      grupos.get(chave).registros.push(r);
    }
    let linhas = [...grupos.values()]
      .map((g) => ({ chave: g.chave, rotulo: g.rotulo, ...agregarRegistros(g.registros) }))
      .filter((l) => l[metrica.nome] !== null && l[metrica.nome] !== undefined && Number.isFinite(l[metrica.nome]));

    if (operacao.tipo === "serie") {
      linhas.sort((a, b) => a.chave.localeCompare(b.chave));
    } else {
      const sinal = operacao.direcao === "asc" ? 1 : -1;
      linhas.sort((a, b) => sinal * (a[metrica.nome] - b[metrica.nome]) || a.rotulo.localeCompare(b.rotulo));
    }
    const totalGrupos = linhas.length;
    if (operacao.tipo === "ranking" && !operacao.completo) {
      linhas = linhas.slice(0, operacao.limite || LIMITE_PADRAO_TABELA);
    }
    return { linhas, totalGrupos, registrosConsultados: linhasBase.length };
  }

  function formatarMetrica(metrica, valor) {
    if (metrica.formato === "moeda") return moedaSimples(valor);
    if (metrica.formato === "percentual") {
      return Number.isFinite(valor) ? `${valor.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%` : "—";
    }
    return inteiroSimples(valor, metrica.nome === "saldo");
  }

  function responderConsultaSemantica(dados, texto, plano) {
    const { metrica, operacao, dimensao, colecao, filtros } = plano;
    const r = executarConsulta(dados, plano);
    const localRecorte = plano.capitalAplicada
      ? `${plano.capitalAplicada} (${filtros.sigla_uf})`
      : (Array.isArray(filtros.ufs) && filtros.ufs.length
        ? filtros.ufs.join(" vs. ")
        : (filtros.sigla_uf || "Centro-Oeste"));
    const periodoRecorte = filtros.ano
      ? `ano ${filtros.ano}`
      : (Array.isArray(filtros.anos) && filtros.anos.length ? `anos ${filtros.anos.join(" e ")}` : "2023–2026");
    const recorte = [
      localRecorte,
      periodoRecorte,
      filtros.codigo_secao ? `seção ${filtros.codigo_secao}` : null,
    ].filter(Boolean).join(" · ");
    const valor = (l) => formatarMetrica(metrica, l[metrica.nome]);
    const comN = (l) => (metrica.formato === "moeda" ? ` (n = ${inteiroSimples(l.qtd_salarios_admissao)} salários)` : "");
    // Siglas como UF e CNAE ficam em maiúsculas; o resto do rótulo vai para minúscula inicial.
    const minuscula = (s) => s.replace(/^\p{Lu}(?!\p{Lu})/u, (c) => c.toLowerCase());
    const porDimensao = dimensao ? ` por ${minuscula(dimensao.label)}` : "";
    const nomeMetrica = minuscula(metrica.label);

    let titulo;
    let resumo;
    if (!r.linhas.length) {
      titulo = `${metrica.label}${porDimensao} (${recorte})`;
      resumo = `Nenhum grupo publicado com ${nomeMetrica} no recorte ${recorte} (grupos com menos de 5 movimentações ou 5 salários são omitidos).`;
    } else if (operacao.tipo === "total") {
      if (plano.comparativoMultiMetrica) {
        const l = r.linhas[0];
        titulo = `Panorama do mercado de trabalho (${recorte})`;
        resumo = `No recorte ${recorte}, foram publicadas ${inteiroSimples(l.admissoes)} admissões, ` +
          `${inteiroSimples(l.desligamentos)} desligamentos, saldo líquido de ${inteiroSimples(l.saldo, true)} ` +
          `e salário médio de admissão de ${moedaSimples(l.salario_medio_admissao)} (n = ${inteiroSimples(l.qtd_salarios_admissao)} salários).`;
      } else {
        titulo = `${metrica.label} (${recorte})`;
        resumo = `${metrica.label} no recorte ${recorte}: ${valor(r.linhas[0])}${comN(r.linhas[0])}.`;
      }
    } else if (operacao.comparativoAnos && r.linhas.length >= 2) {
      const ini = r.linhas[0];
      const fim = r.linhas[r.linhas.length - 1];
      const delta = fim[metrica.nome] - ini[metrica.nome];
      const deltaFmt = metrica.formato === "moeda"
        ? `${delta >= 0 ? "+" : "-"}${moedaSimples(Math.abs(delta))}`
        : formatarMetrica({ ...metrica, nome: "saldo" }, delta);
      titulo = `Comparação de ${nomeMetrica}${porDimensao} (${recorte})`;
      resumo = `${metrica.label} no recorte ${recorte}: ${r.linhas.map((l) => `${l.rotulo} (${valor(l)})`).join(" vs. ")} — variação entre ${ini.rotulo} e ${fim.rotulo}: ${deltaFmt}.`;
    } else if (operacao.tipo === "serie") {
      const extremo = (sinal) => [...r.linhas].sort((a, b) => sinal * (a[metrica.nome] - b[metrica.nome]))[0];
      const pico = extremo(-1);
      const vale = extremo(1);
      titulo = `Evolução de ${nomeMetrica}${porDimensao} (${recorte})`;
      resumo = `${metrica.label}${porDimensao} no recorte ${recorte}, de ${r.linhas[0].rotulo} a ${r.linhas[r.linhas.length - 1].rotulo}: ` +
        `máximo em ${pico.rotulo} (${valor(pico)}) e mínimo em ${vale.rotulo} (${valor(vale)}).`;
    } else if (plano.comparativoMultiMetrica) {
      const [primeiro, ...demais] = r.linhas;
      const direcaoAsc = operacao.direcao === "asc";
      titulo = `${operacao.comparar || operacao.comparativoUfs ? "Comparação" : (direcaoAsc ? "Menor desempenho" : "Ranking")}${porDimensao} (${recorte})`;
      const papel = direcaoAsc ? "menor saldo líquido" : "maior saldo líquido";
      resumo = `${operacao.comparar || operacao.comparativoUfs ? "Comparação" : "Classificação"}${porDimensao} no recorte ${recorte}: ${papel} em ${primeiro.rotulo} (${inteiroSimples(primeiro.saldo, true)}, salário médio ${moedaSimples(primeiro.salario_medio_admissao)})` +
        (demais.length ? `; em seguida: ${demais.slice(0, 3).map((l) => `${l.rotulo} (${inteiroSimples(l.saldo, true)}, ${moedaSimples(l.salario_medio_admissao)})`).join("; ")}.` : ".");
    } else {
      // Contagens pedem "mais/menos"; médias, índices e saldo, "maior/menor".
      const contagem = ["admissoes", "desligamentos"].includes(metrica.nome);
      const adjetivo = operacao.direcao === "asc" ? (contagem ? "Menos" : "Menor") : (contagem ? "Mais" : "Maior");
      const [primeiro, ...demais] = r.linhas;
      titulo = `${operacao.completo ? "Ranking de" : adjetivo} ${nomeMetrica}${porDimensao} (${recorte})`;
      resumo = `${adjetivo} ${nomeMetrica}${porDimensao} no recorte ${recorte}: ${primeiro.rotulo}, com ${valor(primeiro)}${comN(primeiro)}.`;
      if (demais.length) {
        resumo += ` Em seguida: ${demais.slice(0, 2).map((l) => `${l.rotulo} (${valor(l)})`).join("; ")}.`;
      }
      if (plano.dimensaoImplicita) {
        resumo += ` A pergunta não indicou o recorte do ranking; foi usado ${minuscula(dimensao.label)}.`;
      }
    }
    if (plano.municipioIndisponivel) {
      resumo += " O canal público não detalha municípios individuais (supressão LGPD k >= 5); o ranking abaixo agrupa por UF (com recorte Capital × Interior disponível em P3).";
    }
    if (plano.avisoCapitalSetorial) {
      resumo += ` Nota: a coleção setorial (CNAE) é agregada por UF, portanto os valores por setor refletem o estado de ${filtros.sigla_uf} (não apenas ${plano.avisoCapitalSetorial}).`;
    }
    if (metrica.nome === "salario_medio_admissao" && (plano.pediuExtremoOuDistribuicao || (operacao.tipo === "ranking" && plano.dimensaoImplicita))) {
      resumo += " O salário individual máximo ou mínimo não é publicado: o canal público só divulga médias de grupos " +
        "com pelo menos 5 salários válidos (LGPD), e salários isolados extremos costumam ser erros de registro.";
      if (plano.pediuExtremoOuDistribuicao) {
        resumo += " Para consultar o máximo válido agregado (MAX até o teto de saneamento Silver de R$ 150.000,00), " +
          "percentis (P90/P95/P99) e mediana (P50), utilize o Chat Analítico interno no Streamlit (`docker compose --profile painel up`).";
      }
    }

    const colunas = plano.comparativoMultiMetrica
      ? [
          ...(dimensao ? [{ key: "rotulo", label: dimensao.label }] : []),
          { key: "admissoes", label: dados.metricas.admissoes?.label || "Admissões", formato: "inteiro", num: true },
          { key: "desligamentos", label: dados.metricas.desligamentos?.label || "Desligamentos", formato: "inteiro", num: true },
          { key: "saldo", label: dados.metricas.saldo?.label || "Saldo líquido", formato: "inteiro", num: true },
          { key: "salario_medio_admissao", label: dados.metricas.salario_medio_admissao?.label || "Salário médio", formato: "moeda", num: true },
          { key: "qtd_salarios_admissao", label: dados.metricas.qtd_salarios_admissao?.label || "Salários válidos", formato: "inteiro", num: true },
        ]
      : [
          ...(dimensao ? [{ key: "rotulo", label: dimensao.label }] : []),
          { key: metrica.nome, label: metrica.label, formato: metrica.formato, num: true },
          ...(metrica.nome !== "admissoes" ? [{ key: "admissoes", label: dados.metricas.admissoes?.label || "Admissões", formato: "inteiro", num: true }] : []),
          ...(metrica.formato === "moeda" ? [{ key: "qtd_salarios_admissao", label: dados.metricas.qtd_salarios_admissao?.label || "Salários válidos", formato: "inteiro", num: true }] : []),
        ];

    return {
      perguntaOriginal: texto,
      suportada: true,
      intencao: "consulta_semantica",
      tituloIntencao: titulo,
      colecao,
      filtros,
      dadosAnalise: {
        metrica: metrica.nome,
        operacao,
        dimensao: dimensao?.nome || null,
        colunas,
        linhas: r.linhas,
        totalGrupos: r.totalGrupos,
      },
      resumoExecutivo: resumo,
      auditoria: {
        metricas: plano.comparativoMultiMetrica
          ? ["admissoes", "desligamentos", "saldo", "salario_medio_admissao", "qtd_salarios_admissao"]
          : [...new Set([metrica.nome, "admissoes", ...(metrica.formato === "moeda" ? ["qtd_salarios_admissao"] : [])])],
        metodo:
          `Identifica pela camada semântica a métrica "${metrica.label}"${dimensao ? ` e a dimensão "${dimensao.label}"` : ""}, ` +
          `agrega os grupos publicados da coleção ${colecao} no recorte e recompõe as médias ponderadas pela quantidade de salários divulgados` +
          `${operacao.tipo === "ranking" ? `; ordena ${operacao.direcao === "asc" ? "do menor para o maior" : "do maior para o menor"} (${r.totalGrupos} grupos)` : ""}.`,
        ressalva: `${metrica.ressalva || ""} ${dados.recorte?.ressalva || ""}`.trim(),
      },
    };
  }

  function moedaSimples(v) {
    if (v === null || v === undefined || !Number.isFinite(v)) return "não divulgado";
    return `R$ ${v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  function inteiroSimples(v, sinal = false) {
    if (v === null || v === undefined || !Number.isFinite(v)) return "—";
    const pref = sinal && v > 0 ? "+" : "";
    return `${pref}${Math.round(v).toLocaleString("pt-BR")}`;
  }

  function responderPergunta(dados, pergunta, overrides = {}) {
    const texto = String(pergunta || "").trim();
    if (!texto) {
      return {
        perguntaOriginal: texto,
        suportada: false,
        intencao: "nao_suportada",
        tituloIntencao: "Pergunta vazia",
        motivoRecusa: "Digite uma pergunta sobre emprego, salários, setores, sazonalidade ou perfil demográfico no Centro-Oeste.",
        ressalva: dados.recorte?.ressalva || "",
      };
    }

    const bloqueio = detectarBloqueioOuForaEscopo(texto);
    if (bloqueio) {
      return {
        perguntaOriginal: texto,
        suportada: false,
        intencao: bloqueio.intencao,
        tituloIntencao: bloqueio.titulo,
        motivoRecusa: bloqueio.motivo,
        sugestaoCnae: bloqueio.sugestaoCnae || null,
        ressalva: dados.recorte?.ressalva || "",
      };
    }

    const intencao = classificarIntencao(texto, dados);
    const extraidos = extrairFiltros(texto);
    const filtros = {
      ...extraidos,
      ...(overrides.sigla_uf && !extraidos.sigla_uf ? { sigla_uf: overrides.sigla_uf } : {}),
      ...(overrides.ano && !extraidos.ano ? { ano: Number(overrides.ano) } : {}),
      ...(overrides.codigo_secao && !extraidos.codigo_secao ? { codigo_secao: overrides.codigo_secao } : {}),
      ...(overrides.eixo && !extraidos.eixo ? { eixo: overrides.eixo } : {}),
    };

    if (intencao === "consulta_semantica") {
      const plano = planejarConsulta(dados, texto, filtros);
      if (plano) return responderConsultaSemantica(dados, texto, plano);
    }

    const recorteDesc = [
      filtros.sigla_uf || "Centro-Oeste",
      filtros.ano ? `Ano ${filtros.ano}` : "2023–2026",
      filtros.codigo_secao ? `Seção ${filtros.codigo_secao}` : null,
    ].filter(Boolean).join(" · ");

    if (intencao === "p1_setores_df") {
      const r = calcularP1(dados, filtros);
      const lideresAdm = r.linhas.filter((linha) => linha.ranking_admissoes === 1);
      const lideresDesl = r.linhas.filter((linha) => linha.ranking_desligamentos === 1);
      const descreverLideres = (linhas) =>
        linhas.map((linha) => `${linha.codigo_secao} (${linha.descricao_secao})`).join(" e ");
      const resumoExecutivo = lideresAdm.length
        ? `Em ${r.uf} (${r.ano ? `ano ${r.ano}` : `${r.inicio?.slice(0, 7)} a ${r.fim?.slice(0, 7)}`}), ` +
          `liderança em admissões: ${descreverLideres(lideresAdm)} (${inteiroSimples(lideresAdm[0].admissoes)} por seção). ` +
          `Liderança em desligamentos: ${descreverLideres(lideresDesl)} (${inteiroSimples(lideresDesl[0].desligamentos)} por seção).`
        : "Nenhum grupo de setor publicado neste recorte (grupos < 5 movimentações são omitidos).";

      return {
        perguntaOriginal: texto,
        suportada: true,
        intencao,
        tituloIntencao: `P1 — Setores Econômicos em ${r.uf} (${r.ano ? `Ano ${r.ano}` : "12 meses"})`,
        colecao: "setores",
        filtros: { ...filtros, sigla_uf: r.uf },
        dadosAnalise: r,
        resumoExecutivo,
        auditoria: {
          metricas: ["admissoes", "desligamentos", "saldo"],
          metodo: "Soma os fluxos publicados por seção na UF e na janela selecionadas, exclui a seção Z e calcula dois rankings independentes.",
          ressalva: dados.recorte?.ressalva || "",
        },
      };
    }

    if (intencao === "p2_sazonalidade") {
      const r = calcularP2(dados, filtros);
      const validos = r.resumoMensal.filter((m) => m.media_admissoes_mes !== null);
      const pico = [...validos].sort((a, b) => b.media_admissoes_mes - a.media_admissoes_mes)[0];
      const picoDesl = [...validos].sort((a, b) => b.media_desligamentos_mes - a.media_desligamentos_mes)[0];
      const vale = [...validos].sort((a, b) => a.media_saldo_mes - b.media_saldo_mes)[0];
      let resumoExecutivo;
      if (pico) {
        resumoExecutivo =
          `Nos meses publicados de anos completos na base (${r.anosCompletos.join(", ")}), o pico médio de admissões ocorreu em ${pico.nome_mes} ` +
          `(${inteiroSimples(pico.media_admissoes_mes)}), o de desligamentos em ${picoDesl.nome_mes} ` +
          `(${inteiroSimples(picoDesl.media_desligamentos_mes)}) e o menor saldo médio em ${vale.nome_mes} (${inteiroSimples(vale.media_saldo_mes, true)}).`;
      } else if (r.serie.some((mes) => mes.admissoes !== null)) {
        resumoExecutivo = `O recorte (${recorteDesc}) tem dados mensais publicados, mas nenhum mês publicado em ano completo na base para calcular a média sazonal.`;
      } else {
        resumoExecutivo = `Nenhum grupo mensal publicado no recorte (${recorteDesc}).`;
      }

      return {
        perguntaOriginal: texto,
        suportada: true,
        intencao,
        tituloIntencao: `P2 — Sazonalidade Mensal (${recorteDesc})`,
        colecao: "setores + calendario",
        filtros,
        dadosAnalise: r,
        resumoExecutivo,
        auditoria: {
          metricas: ["admissoes", "desligamentos", "saldo"],
          metodo: "Agrega as linhas de setores por competência, mantém as lacunas do calendário e calcula a média por mês do ano.",
          ressalva: `Cada média usa os meses publicados em anos completos na base. Mês sem grupo publicado fica nulo. ${dados.recorte?.ressalva || ""}`,
        },
      };
    }

    if (intencao === "p3_capitais_interior") {
      if (filtros.codigo_secao) {
        return {
          perguntaOriginal: texto,
          suportada: false,
          intencao: "nao_suportada",
          tituloIntencao: "P3 — Filtro de Seção Indisponível",
          motivoRecusa: "A coleção geográfica não tem seção CNAE. Retire a seção da pergunta ou dos filtros do painel para comparar capitais e interior por UF ou ano.",
        };
      }

      const r = calcularP3(dados, filtros);
      const c = r.consolidado;
      let resumoExecutivo;
      if (c.saldo_capital === null && c.saldo_interior === null) {
        resumoExecutivo = `Nenhum grupo geográfico publicado no recorte (${recorteDesc}).`;
      } else if (r.recorte === "DF") {
        resumoExecutivo =
          `No DF (${filtros.ano || "2023–2026"}), não há municípios de interior. As movimentações publicadas somam saldo de ` +
          `${inteiroSimples(c.saldo_capital, true)} e salário médio de admissão de ${moedaSimples(c.salario_capital)} (n = ${inteiroSimples(c.n_capital)}).`;
      } else {
        const pct = c.diferenca_salario_pct === null
          ? ""
          : ` (${c.diferenca_salario_pct.toLocaleString("pt-BR", { maximumFractionDigits: 1, signDisplay: "exceptZero" })}%)`;
        const difTexto = c.diferenca_salario === null
          ? "comparação salarial indisponível no recorte"
          : `diferença salarial Capital − Interior de ${moedaSimples(c.diferenca_salario)}${pct}`;
        resumoExecutivo =
          `Em ${r.recorte} (${filtros.ano || "2023–2026"}), o saldo publicado foi de ${inteiroSimples(c.saldo_capital, true)} nas capitais ` +
          `e ${inteiroSimples(c.saldo_interior, true)} no interior, com ${difTexto}.`;
      }

      return {
        perguntaOriginal: texto,
        suportada: true,
        intencao,
        tituloIntencao: `P3 — Capitais vs. Interior (${r.recorte})`,
        colecao: "geografia",
        filtros,
        dadosAnalise: r,
        resumoExecutivo,
        auditoria: {
          metricas: ["saldo", "salario_medio_admissao", "qtd_salarios_admissao"],
          metodo: "Soma os saldos de capitais e interior separadamente e recompõe as médias salariais ponderadas pela quantidade de salários divulgados.",
          ressalva: `O DF não possui municípios de interior. ${dados.recorte?.ressalva || ""}`,
        },
      };
    }

    if (intencao === "p4_fluxos_salarios") {
      const r = calcularP4(dados, filtros);
      const corrTexto = r.correlacaoPearson !== null
        ? `Correlação de Pearson r = ${r.correlacaoPearson.toFixed(3)} entre índice de fluxos pareados e salário médio em ${r.paresValidos} seções válidas.`
        : "Menos de 3 pares válidos com variação positiva neste recorte para estimar correlação de Pearson.";
      return {
        perguntaOriginal: texto,
        suportada: true,
        intencao,
        tituloIntencao: `P4 — Equilíbrio de Fluxos Pareados e Salário (${recorteDesc})`,
        colecao: "setores",
        filtros,
        dadosAnalise: r,
        resumoExecutivo: `${corrTexto} O índice é uma proxy de equilíbrio entre entradas e saídas (0–100%), não taxa sobre estoque de vínculos.`,
        auditoria: {
          metricas: ["admissoes", "desligamentos", "saldo", "salario_medio_admissao", "indice_fluxos_pareados_pct"],
          metodo: "Recompõe o índice de fluxos pareados e o salário médio ponderado por seção e estima a correlação sobre os pares publicados.",
          ressalva: dados.recorte?.ressalva || "",
        },
      };
    }

    if (intencao === "p5_perfil_remuneracao") {
      const capNomeada = detectarCapitalNomeada(normalizarTexto(texto));
      const filtrosP5 = {
        ...filtros,
        ...(capNomeada && !contemTermo(normalizarTexto(texto), ["interior"]) ? { is_capital: true } : {}),
      };
      const r = calcularP5(dados, filtrosP5);
      const recorteP5 = [
        capNomeada && filtrosP5.is_capital ? `${capNomeada.nome} (${filtrosP5.sigla_uf})` : (filtrosP5.sigla_uf || "Centro-Oeste"),
        filtrosP5.ano ? `Ano ${filtrosP5.ano}` : (Array.isArray(filtrosP5.anos) ? `Anos ${filtrosP5.anos.join(" e ")}` : "2023–2026"),
        filtrosP5.codigo_secao ? `Seção ${filtrosP5.codigo_secao}` : null,
      ].filter(Boolean).join(" · ");
      const normPerg = normalizarTexto(texto);
      const ehCategoriaDeclarada = (l) => !/(n[aã]o informad|n[aã]o identificad)/i.test(l.categoria);
      let resumoExecutivo;
      if (r.resumoSexo) {
        const s = r.resumoSexo;
        resumoExecutivo =
          `No recorte ${recorteP5} (${r.rotuloEixo}), homens tiveram salário médio publicado de ${moedaSimples(s.homem.salario_medio_admissao)} ` +
          `e mulheres de ${moedaSimples(s.mulher.salario_medio_admissao)} (diferença Homem − Mulher: ${moedaSimples(s.diferenca_reais)}, ` +
          `${s.variacao_pct >= 0 ? "+" : ""}${s.variacao_pct.toFixed(1)}%).`;
      } else {
        const ord = [...r.linhas].filter((l) => l.salario_medio_admissao !== null).sort((a, b) => b.salario_medio_admissao - a.salario_medio_admissao);
        const declaradas = ord.filter(ehCategoriaDeclarada);
        const baseExtremos = declaradas.length >= 2 ? declaradas : ord;

        // Se a pergunta citou categorias específicas (ex.: "brancos e pretos", "ensino superior"), destaca diretamente.
        let destaqueEspecifico = null;
        if (r.eixo === "raca_cor") {
          const pedidas = [];
          if (contemTermo(normPerg, ["branco", "branca", "brancos", "brancas"])) pedidas.push("branca");
          if (contemTermo(normPerg, ["preto", "preta", "pretos", "pretas", "negro", "negra", "negros", "negras"])) pedidas.push("preta");
          if (contemTermo(normPerg, ["pardo", "parda", "pardos", "pardas"])) pedidas.push("parda");
          if (contemTermo(normPerg, ["amarelo", "amarela", "amarelos", "amarelas"])) pedidas.push("amarela");
          if (contemTermo(normPerg, ["indigena", "indigenas"])) pedidas.push("indigena");
          const enc = pedidas
            .map((p) => ord.find((l) => normalizarTexto(l.categoria).includes(p)))
            .filter(Boolean);
          if (enc.length === 2) {
            const [a, b] = enc;
            const dif = a.salario_medio_admissao - b.salario_medio_admissao;
            const pct = b.salario_medio_admissao > 0 ? (100.0 * dif) / b.salario_medio_admissao : null;
            destaqueEspecifico =
              `No eixo ${r.rotuloEixo} (${recorteP5}), "${a.categoria}" teve salário médio de ${moedaSimples(a.salario_medio_admissao)} ` +
              `(n = ${inteiroSimples(a.qtd_salarios_admissao)}) e "${b.categoria}" de ${moedaSimples(b.salario_medio_admissao)} ` +
              `(n = ${inteiroSimples(b.qtd_salarios_admissao)}) — diferença de ${moedaSimples(dif)}${pct !== null ? ` (${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%)` : ""}.`;
          }
        } else if (r.eixo === "escolaridade") {
          const mapaEsc = [
            [["ensino superior", "nivel superior", "graduacao", "superior completo"], /superior|mestrado|doutorado/i, "no ensino superior"],
            [["medio completo", "ensino medio completo"], /^m[eé]dio completo$/i, "no ensino médio completo"],
            [["ensino medio", "nivel medio"], /m[eé]dio/i, "no ensino médio"],
            [["fundamental"], /fundamental/i, "no ensino fundamental"],
            [["mestrado"], /mestrado/i, "no mestrado"],
            [["doutorado"], /doutorado/i, "no doutorado"],
          ];
          for (const [termosEsc, regexEsc, rotuloEsc] of mapaEsc) {
            if (contemTermo(normPerg, termosEsc)) {
              const encEsc = ord.filter((l) => regexEsc.test(l.categoria));
              if (encEsc.length) {
                destaqueEspecifico =
                  `No eixo ${r.rotuloEixo} (${recorteP5}), os salários médios de admissão ${rotuloEsc} foram: ` +
                  `${encEsc.map((l) => `${l.categoria}: ${moedaSimples(l.salario_medio_admissao)} (n = ${inteiroSimples(l.qtd_salarios_admissao)})`).join("; ")}.`;
              }
              break;
            }
          }
        }

        resumoExecutivo = destaqueEspecifico || (baseExtremos.length
          ? `No eixo ${r.rotuloEixo} (${recorteP5}), entre as categorias declaradas, o maior salário médio publicado foi em "${baseExtremos[0].categoria}" (${moedaSimples(baseExtremos[0].salario_medio_admissao)}) e o menor em "${baseExtremos[baseExtremos.length - 1].categoria}" (${moedaSimples(baseExtremos[baseExtremos.length - 1].salario_medio_admissao)}).`
          : `Nenhuma categoria salarial publicada para ${r.rotuloEixo} em ${recorteP5} (grupos ou salários < 5 omitidos).`);
      }
      return {
        perguntaOriginal: texto,
        suportada: true,
        intencao,
        tituloIntencao: `P5 — Perfil Sociodemográfico: ${r.rotuloEixo} (${recorteP5})`,
        colecao: "perfis",
        filtros: { ...filtrosP5, eixo: r.eixo },
        dadosAnalise: r,
        resumoExecutivo,
        auditoria: {
          metricas: ["admissoes", "desligamentos", "saldo", "salario_medio_admissao", "qtd_salarios_admissao"],
          metodo: "Agrupa os fluxos por categoria do eixo selecionado e recompõe as médias salariais ponderadas pela quantidade de salários divulgados.",
          ressalva: `Cada consulta usa exatamente um eixo demográfico, sem cruzar atributos. ${dados.recorte?.ressalva || ""}`,
        },
      };
    }

    if (intencao === "resumo_geral") {
      const k = calcularKpisRecorte(dados, filtros);
      return {
        perguntaOriginal: texto,
        suportada: true,
        intencao,
        tituloIntencao: `Resumo de Indicadores (${recorteDesc})`,
        colecao: k.colecaoOrigem,
        filtros,
        dadosAnalise: k,
        resumoExecutivo: k.registrosPublicados
          ? `Nos registros publicados de ${recorteDesc} (coleção ${k.colecaoOrigem}), foram apuradas ${inteiroSimples(k.admissoes)} admissões, ` +
            `${inteiroSimples(k.desligamentos)} desligamentos, saldo de ${inteiroSimples(k.saldo, true)} e salário médio de ${moedaSimples(k.salario_medio_admissao)}.`
          : `Nenhum grupo publicado no recorte (${recorteDesc}).`,
        auditoria: {
          metricas: ["admissoes", "desligamentos", "saldo", "salario_medio_admissao", "qtd_salarios_admissao", "indice_fluxos_pareados_pct"],
          metodo: "Soma os fluxos do recorte na coleção selecionada e recompõe a média salarial ponderada pela quantidade de salários divulgados.",
          ressalva: dados.recorte?.ressalva || "",
        },
      };
    }

    return {
      perguntaOriginal: texto,
      suportada: false,
      intencao: "nao_suportada",
      tituloIntencao: "Pergunta Não Mapeada no Catálogo Público",
      motivoRecusa:
        "A pergunta não corresponde a nenhum dos cinco recortes homologados (P1 setores, P2 sazonalidade, " +
        "P3 capitais vs. interior, P4 rotatividade e salários, P5 perfil demográfico) nem a um filtro de UF/ano/seção.",
      ressalva: dados.recorte?.ressalva || "",
    };
  }

  return {
    SECOES_CNAE,
    NOMES_MESES,
    EIXOS_DEMOGRAFICOS,
    UFS_VALIDAS,
    ANOS_VALIDOS,
    normalizarTexto,
    contemTermo,
    extrairFiltros,
    detectarBloqueioOuForaEscopo,
    classificarIntencao,
    agregarRegistros,
    calcularKpisRecorte,
    calcularP1,
    calcularP2,
    calcularP3,
    calcularP4,
    calcularP5,
    planejarConsulta,
    executarConsulta,
    responderPergunta,
  };
});
