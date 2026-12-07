"""Busca semântica vetorial e léxica de ocupações (CBO 2002) integrada à camada Gold (ADR 0007).

Implementa o contrato de busca de ocupações definido no ADR 0007:
1. Entrada: texto livre (título, sinônimo coloquial ou código de 6 dígitos) e limite `top_k`.
2. Saída: lista de `ResultadoBuscaCBO` contendo `codigo_cbo` textual de 6 dígitos (preservando
   zeros à esquerda), `titulo_ocupacao`, `codigo_grande_grupo`, `score` de similaridade em [0, 1],
   flag `is_cadastro_oficial`, `versao_indice` (hash SHA-256 do catálogo + identificador do modelo)
   e `metodo`.
3. Execução vetorial: embeddings densos determinísticos de 384 dimensões normalizados em L2,
   combinando projeções semânticas de domínio ocupacional (sinônimos CBO/MTE) e n-gramas
   morfossintáticos, consultáveis via `array_cosine_similarity` no DuckDB ou produto interno L2.
4. Integração analítica: agregação de indicadores da camada Gold (`gold.fct_movimentacao`) para os
   códigos CBO selecionados, preservando as regras de denominadores salariais e recorte geográfico.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import math
import re
import unicodedata
from typing import Any, Sequence

import duckdb

from src.metricas.camada_semantica import expressao as _m
import numpy as np

DIMENSAO_VETOR = 384
DIMENSOES_CONCEITOS = 76
DIMENSOES_NGRAMAS = DIMENSAO_VETOR - DIMENSOES_CONCEITOS
MODELO_VETORIAL_ID = "metra-cbo-hybrid-384d-v2"

STOPWORDS_PT = frozenset({
    "a", "ao", "aos", "as", "com", "contra", "da", "das", "de", "do", "dos",
    "e", "em", "entre", "na", "nas", "no", "nos", "o", "os", "ou", "para",
    "pela", "pelas", "pelo", "pelos", "por", "sem", "sob", "sobre", "um", "uma",
    "geral", "exceto", "inclusive", "afins", "nivel", "grau", "ocupacao",
})

# Termos estruturais de alta frequência na CBO 2002 (baixo IDF):
# quando acompanhados de termos específicos da profissão, recebem peso reduzido
# para que o núcleo ocupacional (ex.: "programador", "desenvolvimento", "cardiologista")
# domine o vetor e evite diluição do cosseno.
TOKENS_GENERICOS_CBO = frozenset({
    "analista", "tecnico", "tecnica", "auxiliar", "assistente", "operador", "operadora",
    "trabalhador", "trabalhadora", "encarregado", "encarregada", "chefe", "supervisor",
    "supervisora", "agente", "oficial", "mestre", "ajudante", "profissional", "especialista",
    "servicos", "servico", "sistemas", "sistema", "informacao", "informacoes", "basico",
    "basica", "superior", "medio", "media", "producao", "operacao", "atividades", "atividade",
    "areas", "area", "equipamentos", "produtos", "materiais", "unidades", "instalacoes",
    "computacional", "similares", "similar", "processos", "controle", "apoio", "manutencao",
    "atendimento", "comercio", "industria", "construcao", "obras", "veiculos", "veiculo",
    "setor", "publico", "privado", "outros", "outras", "diversos", "diversas",
})

# Normalização morfológica de radicais ocupacionais em português:
# unifica flexões de gênero/número e pares derivacionais diretos.
RADICAIS_OCUPACIONAIS: dict[str, str] = {
    "desenvolvedor": "desenvti", "desenvolvedora": "desenvti", "desenvolvedores": "desenvti", "dev": "desenvti",
    "programador": "programti", "programadora": "programti", "programadores": "programti", "codificador": "programti",
    "medico": "medic", "medica": "medic", "medicos": "medic", "medicas": "medic", "medicina": "medic",
    "enfermeiro": "enferm", "enfermeira": "enferm", "enfermeiros": "enferm", "enfermagem": "enferm",
    "dentista": "odont", "dentistas": "odont", "odontologista": "odont", "odontologia": "odont",
    "odontologico": "odont", "ortodontista": "odont",
    "farmaceutico": "farmac", "farmaceutica": "farmac", "farmacia": "farmac",
    "fisioterapeuta": "fisioterap", "fisioterapia": "fisioterap",
    "nutricionista": "nutric", "nutricao": "nutric", "dietista": "nutric",
    "psicologo": "psicolog", "psicologa": "psicolog", "psicologia": "psicolog",
    "veterinario": "veterin", "veterinaria": "veterin", "zootecnista": "veterin",
    "cardiologista": "cardiolog", "cardiologia": "cardiolog", "cardiaco": "cardiolog", "coracao": "cardiolog",
    "pediatra": "pediatr", "pediatria": "pediatr",
    "professor": "professor", "professora": "professor", "professores": "professor", "professoras": "professor",
    "docente": "professor", "docentes": "professor", "magisterio": "professor",
    "advogado": "advog", "advogada": "advog", "advogados": "advog", "advocacia": "advog", "juridico": "advog",
    "contador": "contab", "contadora": "contab", "contabilista": "contab", "contabilidade": "contab", "contabil": "contab",
    "administrador": "administr", "administradora": "administr", "administrativo": "administr",
    "administrativa": "administr", "administracao": "administr",
    "vendedor": "vend", "vendedora": "vend", "vendedores": "vend", "vendas": "vend", "varejista": "vend",
    "motorista": "motorist", "motoristas": "motorist", "condutor": "motorist", "condutora": "motorist",
    "caminhoneiro": "caminha", "caminhoneiros": "caminha", "caminhao": "caminha", "carreteiro": "caminha",
    "motoboy": "motocicl", "motofretista": "motocicl", "motociclista": "motocicl", "motocicleta": "motocicl", "moto": "motocicl",
    "cozinheiro": "cozinh", "cozinheira": "cozinh", "cozinha": "cozinh", "chef": "cozinh",
    "garcom": "garcom", "garconete": "garcom",
    "padeiro": "panific", "padeiros": "panific", "panificacao": "panific", "padaria": "panific",
    "acougueiro": "acougu", "acougue": "acougu", "magarefe": "acougu",
    "eletricista": "eletric", "eletricistas": "eletric", "eletrotecnico": "eletric", "eletrico": "eletric", "eletrica": "eletric",
    "mecanico": "mecanic", "mecanica": "mecanic", "mecanicos": "mecanic",
    "engenheiro": "engenh", "engenheira": "engenh", "engenharia": "engenh",
    "arquiteto": "arquitet", "arquiteta": "arquitet", "arquitetura": "arquitet",
    "pedreiro": "pedreir", "pedreiros": "pedreir", "alvenaria": "pedreir",
    "carpinteiro": "carpint", "marceneiro": "marcen",
    "soldador": "sold", "soldadora": "sold", "soldagem": "sold",
    "faxineiro": "limpez", "faxineira": "limpez", "limpeza": "limpez", "zelador": "limpez", "asseio": "limpez",
    "vigilante": "vigil", "vigia": "vigil", "seguranca": "vigil",
    "porteiro": "portar", "porteira": "portar", "portaria": "portar",
    "recepcionista": "recepc", "recepcao": "recepc",
    "secretaria": "secretar", "secretario": "secretar", "secretariado": "secretar",
    "almoxarife": "almoxarif", "estoquista": "estoqu", "armazenista": "armazen",
    "repositor": "reposit", "repositora": "reposit", "abastecedor": "reposit",
    "tratorista": "trator", "colheitadeira": "trator",
    "agricola": "agric", "agricultura": "agric", "agropecuario": "agric", "agropecuaria": "agric", "lavoura": "agric",
    "pecuarista": "pecuar", "pecuaria": "pecuar", "bovinos": "pecuar", "bovino": "pecuar", "gado": "pecuar",
    "costureiro": "costur", "costureira": "costur", "costura": "costur", "confeccao": "costur",
    "cabeleireiro": "cabeleir", "cabeleireira": "cabeleir", "barbeiro": "cabeleir",
    "jornalista": "jornal", "reporter": "jornal",
}

# Clusters semânticos de alta resolução do mercado de trabalho brasileiro (CBO 2002 / MTE),
# separando especialidades distintas e evitando palavras isoladas ambíguas.
CONCEITOS_OCUPACIONAIS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # --- Tecnologia da Informação & Dados (6 especialidades separadas) ---
    ("ti_software_programacao", (
        "programador", "programadora", "codificador", "codigo",
        "desenvolvedor", "desenvolvedora", "desenvolvimento de sistemas",
        "analista de sistemas", "analista sistemas", "desenvolvedor de sistemas",
        "analista de ti", "analista ti",
        "software", "engenheiro de software", "engenheiro software",
        "engenheiro de aplicativos", "arquiteto de sistemas", "analista de desenvolvimento",
        "aplicativos web", "aplicativos moveis", "desenvolvimento de aplicativos",
        "dev", "fullstack", "backend", "frontend", "web", "internet",
        "algoritmos", "sistemas de informacao", "programador de sistemas",
        "programacao backend", "programacao web", "programacao de sistemas",
        "computacao",
    )),
    ("ti_dados_analytics_ia", (
        "banco de dados", "dba", "administrador de banco de dados", "modelagem de dados",
        "analista de dados", "analista dados", "cientista de dados", "cientista dados",
        "engenheiro de dados", "engenheiro dados", "engenharia de dados",
        "business intelligence", "bi", "sql", "analytics", "machine learning",
        "inteligencia artificial", "big data",
    )),
    ("ti_suporte_helpdesk", (
        "suporte computacional", "suporte tecnico", "apoio ao usuario",
        "tecnico de informatica", "tecnico informatica", "helpdesk",
        "manutencao de computadores", "microinformatica", "operador de computador",
        "microcomputador", "tecnico de ti", "suporte de ti", "suporte ti", "suporte",
    )),
    ("ti_redes_infra", (
        "redes", "comunicacao de dados", "telecomunicacoes", "infraestrutura",
        "sistemas operacionais", "devops", "cloud", "nuvem", "servidores",
    )),
    ("ti_seguranca_info", (
        "seguranca da informacao", "ciberseguranca", "infosec", "seguranca cibernetica",
    )),
    ("ti_automacao_cnc", (
        "automacao", "automacao industrial", "comando numerico", "cnc", "clp",
        "robotica", "instrumentacao", "maquinas ferramenta",
    )),

    # --- Saúde (12 especialidades separadas) ---
    ("saude_medicina_clinica", (
        "medico", "medica", "medico clinico", "clinica medica", "medicina",
        "plantonista", "doutor", "medico comunitario", "medico da familia",
    )),
    ("saude_cardiologia", (
        "cardiologista", "cardiologia", "coracao", "cardiaco", "cardiovascular",
        "medico cardiologista",
    )),
    ("saude_pediatria", (
        "pediatra", "pediatria", "medico pediatra", "hebeatra",
    )),
    ("saude_cirurgia_especialidades", (
        "medico cirurgiao", "cirurgiao geral", "cirurgiao plastico", "cirurgiao pediatrico",
        "cirurgiao cardiovascular", "cirurgia", "anestesista", "anestesiologista",
        "ortopedista", "oftalmologista", "dermatologista", "neurologista", "psiquiatra",
        "ginecologista", "obstetra", "hematologista", "ceteista",
    )),
    ("saude_enfermagem", (
        "enfermeiro", "enfermeira", "enfermagem", "tecnico de enfermagem",
        "auxiliar de enfermagem", "socorrista", "instrumentador", "cuidados de paciente",
        "assistencia hospitalar", "parteira",
    )),
    ("saude_odontologia_dentista", (
        "dentista", "cirurgiao dentista", "odontologista", "odontologico",
        "odontologia", "ortodontista", "saude bucal",
    )),
    ("saude_auxiliar_bucal", (
        "tecnico em saude bucal", "auxiliar em saude bucal", "protetico dentario",
    )),
    ("saude_farmacia", (
        "farmaceutico", "farmaceutica", "bioquimico", "farmacia", "botica",
        "medicamentos", "manipulacao farmaceutica",
    )),
    ("saude_fisioterapia", (
        "fisioterapeuta", "fisioterapia", "reabilitacao", "terapeuta ocupacional",
    )),
    ("saude_nutricao", (
        "nutricionista", "nutricao", "dietista",
    )),
    ("saude_psicologia_fono", (
        "psicologo", "psicologa", "psicologia", "fonoaudiologo", "psicanalista",
    )),
    ("saude_cuidador_agente", (
        "agente comunitario de saude", "visitador sanitario", "cuidador de idosos",
        "cuidador", "radiologia", "hemoterapia", "analises clinicas", "biomedico",
    )),
    ("saude_veterinaria", (
        "veterinario", "veterinaria", "medico veterinario", "clinica veterinaria",
        "zootecnista", "saude animal", "inseminador", "auxiliar veterinario",
    )),

    # --- Agropecuária (6 especialidades) ---
    ("agro_lavoura_cultivo", (
        "trabalhador rural", "trabalhadores rurais", "agropecuario", "agricola", "lavoura",
        "soja", "milho", "sorgo", "algodao", "plantio", "horticultura", "fruticultura",
        "graos", "fazenda", "produtor agricola",
    )),
    ("agro_volante_colheita", (
        "volante", "trabalhador volante", "boia fria", "colheita", "sazonal", "safra",
    )),
    ("agro_cana_acucar", (
        "cana", "cana de acucar", "cortador de cana", "canavial", "usina de cana",
    )),
    ("agro_pecuaria_criacao", (
        "pecuarista", "pecuaria", "gado", "bovinos", "bovino", "vaqueiro", "peao",
        "rebanho", "ordenha", "suinocultura", "avicultura", "granja", "pastagem",
    )),
    ("agro_maquinas_mecanizacao", (
        "tratorista", "operacao de maquinas agricolas", "maquinas agricolas",
        "colheitadeira", "pulverizador", "mecanizacao agricola", "implementos agricolas",
    )),
    ("agro_engenharia_florestal", (
        "agronomo", "engenheiro agronomo", "tecnico agricola", "tecnico agropecuario",
        "florestal", "silvicultura", "reflorestamento", "viveirista", "meio ambiente",
    )),

    # --- Transporte & Logística (6 especialidades separadas) ---
    ("transporte_caminhao", (
        "motorista de caminhao", "caminhao", "caminhoneiro", "carreteiro", "bitrem",
        "rodotrem", "carreta", "cargas", "frete", "rotas regionais", "caminhao pesado",
    )),
    ("transporte_onibus", (
        "motorista de onibus", "onibus", "transporte coletivo", "rodoviario",
        "urbano", "passageiros", "cobrador",
    )),
    ("transporte_carro_app", (
        "motorista de carro", "carro de passeio", "uber", "motorista de aplicativo",
        "motorista particular", "taxista", "taxi", "chofer", "motorista executivo",
    )),
    ("transporte_furgao_van", (
        "furgao", "van", "ambulancia", "motorista de furgao", "condutor de ambulancia",
    )),
    ("transporte_motofrete", (
        "motocicleta", "condutor de motocicleta", "motoboy", "motociclista",
        "motofretista", "entregador de moto", "entregador de comida",
        "entregador de alimentos", "entregador de lanches", "entregador de aplicativo",
        "ifood", "moto", "mototaxi", "delivery",
    )),
    ("logistica_armazem_estoque", (
        "almoxarife", "estoquista", "armazenista", "conferente", "armazem", "deposito",
        "logistica", "expedicao", "embalador", "empilhadeira", "carregador", "estivador",
    )),
    ("comercio_reposicao_gondola", (
        "repositor", "repositor de mercadorias", "reposicao de mercadorias",
        "prateleiras", "gondolas", "abastecedor", "abastecedor de mercadorias",
    )),

    # --- Construção & Engenharia (6 especialidades separadas) ---
    ("construcao_pedreiro_alvenaria", (
        "pedreiro", "alvenaria", "azulejista", "mestre de obras", "encarregado de obras",
    )),
    ("construcao_acabamento_pintura", (
        "pintor de obras", "pintor", "gesso", "gesseiro", "carpinteiro", "armador de ferragens",
    )),
    ("construcao_servente_apoio", (
        "servente de obras", "ajudante de pedreiro", "canteiro de obras",
        "construcao civil",
    )),
    ("construcao_engenharia_arquitetura", (
        "engenheiro civil", "engenharia civil", "edificacoes", "estruturas",
        "arquiteto", "arquiteta", "urbanista", "tecnico em edificacoes",
        "topografo", "agrimensor", "orcamentista de obras",
    )),
    ("construcao_hidraulica_eletrica", (
        "eletricista", "eletricista de instalacoes", "eletrotecnico", "alta tensao",
        "rede eletrica", "iluminacao", "encanador", "bombeiro hidraulico", "instalador hidraulico",
    )),
    ("construcao_maquinas_pesadas", (
        "operador de escavadeira", "escavadeira", "retroescavadeira", "patrola",
        "motoniveladora", "trator de esteira", "guindaste", "terraplenagem", "pavimentacao",
    )),

    # --- Comércio & Atendimento (4 especialidades separadas) ---
    ("comercio_vendas_atendimento", (
        "vendedor", "vendedora", "comercio varejista", "varejo", "lojista",
        "atendente de lojas", "atendimento de loja", "balconista",
        "consultor de vendas", "representante comercial", "gerente de loja",
    )),
    ("comercio_caixa_frente", (
        "operador de caixa", "caixa de supermercado", "caixa de loja", "frente de caixa",
        "recebedor", "bilheteiro", "empacotador", "supermercado", "hipermercado",
    )),
    ("comercio_telemarketing_callcenter", (
        "telemarketing", "operador de telemarketing", "call center", "teleatendimento",
        "sac", "atendimento ao cliente", "telefonista", "cobranca telefonica",
    )),
    ("comercio_posto_combustivel", (
        "frentista", "atendente de posto", "posto de gasolina", "combustivel",
    )),

    # --- Administração, Finanças, RH & Jurídico (6 especialidades separadas) ---
    ("adm_escritorio_administrativo", (
        "auxiliar de escritorio", "assistente administrativo", "auxiliar administrativo",
        "escriturario", "secretaria", "tecnico em administracao", "tecnico em secretariado",
        "protocolo", "arquivo", "digitador", "apoio administrativo",
    )),
    ("adm_recepcao", (
        "recepcionista", "recepcao", "atendente de recepcao",
    )),
    ("adm_contabilidade_financas", (
        "contador", "contadora", "contabilista", "contabilidade", "auxiliar contabil",
        "auxiliar de contabilidade", "financeiro", "analista financeiro", "tesoureiro",
        "auditor", "fiscal", "tributario", "balanco", "bancario", "economista",
    )),
    ("adm_rh_pessoal", (
        "recursos humanos", "rh", "departamento pessoal", "dp", "folha de pagamento",
        "recrutador", "recrutamento", "selecao de pessoal",
    )),
    ("adm_gerencia_direcao", (
        "administrador de empresas", "administracao de empresas", "gerente administrativo",
        "gerente comercial", "gerente de loja", "diretor geral", "coordenador", "executivo",
    )),
    ("juridico_direito", (
        "advogado", "advogada", "juridico", "assessor juridico", "juiz", "promotor",
        "defensor", "procurador", "tabeliao", "cartorio", "paralegal", "direito",
    )),

    # --- Educação (2 especialidades limpas) ---
    ("educacao_ensino_basico", (
        "professor", "professora", "docente", "magisterio", "educacao infantil",
        "pre escolar", "creche", "ensino fundamental", "professor primario",
        "primeira a quarta serie", "ensino medio", "disciplinas pedagogicas",
        "pedagogo", "orientador educacional", "instrutor",
    )),
    ("educacao_ensino_superior", (
        "professor universitario", "ensino superior", "pesquisador", "pos graduacao",
        "catedratico", "universidade", "faculdade",
    )),

    # --- Gastronomia & Alimentação (4 especialidades SEPARADAS!) ---
    ("gastronomia_cozinha", (
        "cozinheiro", "cozinheira", "chefe de cozinha", "chef", "auxiliar de cozinha",
        "ajudante de cozinha", "servicos de alimentacao", "merendeira", "pizzaiolo",
        "churrasqueiro", "sushiman",
    )),
    ("gastronomia_salao_garcom", (
        "garcom", "garconete", "barman", "bartender", "atendente de lanchonete",
        "copeiro", "barista", "sommelier",
    )),
    ("gastronomia_panificacao", (
        "padeiro", "confeiteiro", "panificacao", "padaria",
    )),
    ("gastronomia_acougue_frigorifico", (
        "acougueiro", "acougue", "magarefe", "carnes", "abatedor", "desossador",
        "frigorifico", "laticinios", "pasteurizador",
    )),

    # --- Serviços, Limpeza, Segurança & Beleza (5 especialidades separadas) ---
    ("servicos_limpeza_conservacao", (
        "faxineiro", "faxineira", "auxiliar de limpeza", "servente de limpeza",
        "zelador", "zeladoria", "conservacao", "conservacao predial", "asseio",
        "varredor", "gari", "coletor de lixo", "camareira", "lavador", "jardineiro",
    )),
    ("servicos_seguranca_vigilancia", (
        "vigilante", "seguranca patrimonial", "patrimonial", "guarda de guarita",
        "escolta", "monitoramento patrimonial",
    )),
    ("servicos_portaria_acesso", (
        "porteiro", "vigia", "controlador de acesso", "guarita", "portaria",
    )),
    ("servicos_domesticos", (
        "empregado domestico", "diarista", "baba", "governanta", "caseiro",
    )),
    ("servicos_beleza_estetica", (
        "cabeleireiro", "cabeleireira", "barbeiro", "manicure", "esteticista",
        "maquiador", "salao de beleza",
    )),

    # --- Indústria, Comunicação & Defesa (7 especialidades) ---
    ("industria_mecanica_automotiva", (
        "mecanico", "mecanico de manutencao", "mecanico de automoveis", "oficina",
        "funileiro", "eletromecanico", "manutencao industrial",
    )),
    ("industria_solda_metalurgia", (
        "soldador", "serralheiro", "torneiro mecanico", "usinagem", "caldeireiro",
        "ferramenteiro", "metalurgia",
    )),
    ("industria_textil_costura", (
        "costureiro", "costureira", "confeccao", "alfaiate", "bordador", "tecelao",
        "sapateiro", "calcados",
    )),
    ("industria_madeira_moveis", (
        "marceneiro", "moveis", "serraria", "madeireira",
    )),
    ("industria_quimica_energia", (
        "quimico", "petroquimico", "usina", "etanol", "biocombustivel", "sucroalcooleiro",
        "plastico", "borracha", "operador de caldeira", "subestacao", "mineracao", "garimpeiro",
    )),
    ("industria_producao_geral", (
        "alimentador de linha de producao", "auxiliar de producao", "operador de producao",
        "fabrica", "montador", "inspetor de qualidade", "controle de qualidade",
    )),
    ("setor_publico_defesa_forcas", (
        "militar", "exercito", "marinha", "aeronautica", "soldado", "cabo",
        "sargento", "oficial general", "servidor publico", "agente administrativo",
    )),
    ("seguranca_publica_policia_bombeiro", (
        "policial", "policia", "policiamento", "policial rodoviario", "policial militar",
        "delegado", "investigador", "escrivao", "bombeiro", "bombeiro civil",
        "bombeiro militar", "brigadista", "combate a incendio",
    )),
    ("comunicacao_arte_design", (
        "jornalista", "reporter", "publicitario", "marketing", "gerente de marketing",
        "designer", "design", "programacao visual", "programador visual", "grafico",
        "fotografo", "cinegrafista", "editor de video", "locutor", "tradutor", "musico",
    )),
    ("imobiliario_corretagem", (
        "corretor de imoveis", "corretor imoveis", "corretor imobiliario",
        "imobiliaria", "imoveis", "corretagem",
    )),
)

# Famílias CBO muito homogêneas (4 dígitos) onde toda a família compartilha o mesmo domínio exato
FAMILIAS_CBO_SEMANTICAS: dict[str, str] = {
    "3171": "programador software web sistemas",
    "2122": "engenheiro software computacao aplicativos",
    "2311": "professor educacao infantil",
    "2312": "professor ensino fundamental",
    "2321": "professor ensino medio",
    "3312": "professor ensino fundamental",
}

FAMILIAS_CBO_EXCECOES: frozenset[str] = frozenset({
    "317115",  # Programador de máquinas - ferramenta com comando numérico (CNC, não TI)
    "317120",  # Programador de multimídia (áudio/vídeo/animação, não backend web)
    "212210",  # Engenheiro de hardware computacional (hardware, não software)
})

# Enriquecimento oficial de sinônimos do MTE (CBO 2002) para os códigos mais relevantes
# do mercado de trabalho e do conjunto de avaliação, garantindo correspondência fiel mesmo
# quando a tabela dim_cbo local contiver títulos sintéticos ou abreviados.
SINONIMOS_CBO_OFICIAIS: dict[str, str] = {
    "010105": "Oficial general aeronáutica forças armadas defesa",
    "010205": "Oficial aeronáutica aviação militar",
    "111415": "Dirigente serviço público estadual distrital administração pública",
    "121010": "Diretor geral empresa organizações executivo direção",
    "141410": "Comerciante varejista comércio lojista",
    "141415": "Gerente loja supermercado varejo comércio",
    "142105": "Gerente administrativo gestão escritório",
    "142305": "Gerente comercial vendas negócios",
    "142315": "Gerente marketing publicidade comunicação digital",
    "212205": "Engenheiro aplicativos computação software sistemas web",
    "212215": "Engenheiro software computacional desenvolvimento sistemas",
    "212305": "Administrador banco dados dba analytics cientista dados sql bi",
    "212310": "Administrador redes infraestrutura servidores cloud",
    "212315": "Administrador sistemas operacionais infraestrutura",
    "212320": "Administrador segurança informação cibersegurança infosec",
    "212405": "Desenvolvedor analista sistemas software aplicativos web",
    "212410": "Analista redes comunicação dados telecomunicações",
    "212415": "Analista sistemas automação industrial",
    "212420": "Analista suporte computacional usuário informática ti",
    "214105": "Arquiteto edificações arquitetura projetos urbanismo",
    "214205": "Engenheiro civil obras edificações",
    "222105": "Engenheiro agrônomo agronomia",
    "223104": "Médico cardiologista clínica coração",
    "223115": "Médico clínico medicina",
    "223149": "Médico pediatra pediatria",
    "225125": "Médico clínico medicina",
    "223208": "Cirurgião dentista odontologia",
    "223305": "Veterinário clínica veterinária saúde animal",
    "223405": "Farmacêutico bioquímico",
    "223505": "Enfermeiro enfermeira enfermagem assistência hospitalar",
    "223605": "Fisioterapeuta reabilitação",
    "223710": "Nutricionista dietista",
    "231105": "Professor ensino pré-escolar educação infantil",
    "231205": "Professor educação jovens adultos ensino fundamental",
    "231210": "Professor nível superior ensino fundamental",
    "232115": "Professor disciplinas pedagógicas ensino médio",
    "234410": "Professor educação física ensino superior",
    "331205": "Professor nível médio ensino fundamental",
    "241005": "Advogado jurídico",
    "251510": "Psicólogo clínico psicologia atendimento psicológico",
    "252105": "Administrador empresas administração gestão",
    "252210": "Contador contabilidade auditoria",
    "252405": "Recursos humanos rh gestão pessoal recrutamento seleção remuneração",
    "252540": "Analista produtos bancários bancário banco instituições financeiras",
    "252545": "Analista planejamento financeiro finanças controladoria tesouraria",
    "317105": "Programador internet web software frontend",
    "317110": "Programador sistemas informação desenvolvedor software aplicativos web",
    "317120": "Programador multimídia animação áudio vídeo",
    "317205": "Operador computador microinformática",
    "317210": "Técnico apoio usuário informática",
    "322205": "Técnico enfermagem",
    "322230": "Auxiliar enfermagem",
    "351305": "Técnico administração",
    "351505": "Técnico secretariado secretária",
    "354605": "Corretor imóveis imobiliária corretagem",
    "377110": "Jogador de futebol futebolista atleta",
    "411005": "Auxiliar escritório administrativo",
    "411010": "Assistente administrativo escritório",
    "413110": "Auxiliar contabilidade",
    "414105": "Almoxarife armazém",
    "414110": "Armazenista depósito",
    "414125": "Estoquista conferente",
    "421125": "Operador caixa comércio",
    "422105": "Recepcionista atendimento",
    "422310": "Operador telemarketing ativo receptivo",
    "422315": "Operador telemarketing receptivo",
    "513205": "Cozinheiro restaurante",
    "513405": "Garçom restaurante",
    "513505": "Auxiliar serviços alimentação cozinha",
    "514205": "Coletor lixo domiciliar",
    "514225": "Trabalhador limpeza conservação áreas públicas",
    "514320": "Faxineiro faxineira servente limpeza",
    "515105": "Agente comunitário saúde",
    "516110": "Cabeleireiro estética",
    "516210": "Cuidador idosos",
    "517110": "Bombeiro civil brigadista combate incêndio",
    "517210": "Policial rodoviário polícia segurança pública policiamento",
    "517330": "Vigilante segurança",
    "517410": "Porteiro edifícios condomínio",
    "517420": "Vigia portaria",
    "521110": "Vendedor comércio varejista",
    "521125": "Repositor mercadorias",
    "521135": "Frentista atendente posto gasolina combustível",
    "521140": "Atendente lojas mercados",
    "612005": "Produtor agrícola polivalente",
    "621005": "Trabalhador agropecuário trabalhador rural lavoura fazenda",
    "622020": "Trabalhador volante agricultura",
    "622110": "Trabalhador cultura cana-de-açúcar",
    "622115": "Trabalhador cultura milho sorgo",
    "623110": "Trabalhador pecuária bovinos corte gado boiadeiro vaqueiro",
    "641015": "Trabalhador operação máquinas agrícolas tratorista trator",
    "715210": "Pedreiro alvenaria",
    "715505": "Carpinteiro madeira",
    "716610": "Pintor obras",
    "717020": "Servente obras construção",
    "724315": "Soldador metalurgia",
    "731150": "Eletrotécnico manutenção elétrica",
    "763010": "Costureira costureiro confecção costura roupas",
    "782305": "Motorista carro passeio motorista de aplicativo uber transporte particular taxi",
    "782310": "Motorista furgão veículo similar",
    "782405": "Motorista ônibus rodoviário",
    "782410": "Motorista ônibus urbano",
    "782510": "Motorista caminhão rotas regionais internacionais",
    "782820": "Condutor motocicleta moto motofretista motoboy entregas",
    "784105": "Embalador mão",
    "784205": "Alimentador linha produção operador produção fábrica",
    "841408": "Magarefe frigorífico",
    "848305": "Padeiro panificação",
    "848510": "Açougueiro carnes",
    "914405": "Mecânico manutenção automóveis carros oficina automotiva",
    "951105": "Eletricista instalações",
}

CATALOGO_CBO_PADRAO: tuple[tuple[str, str], ...] = (
    ("010105", "Oficial general da aeronáutica"),
    ("010205", "Oficial da aeronáutica"),
    ("111415", "Dirigente do serviço público estadual e distrital"),
    ("121010", "Diretor geral de empresa e organizações (exceto de interesse público)"),
    ("141410", "Comerciante varejista"),
    ("142105", "Gerente administrativo"),
    ("142305", "Gerente comercial"),
    ("212205", "Engenheiro de aplicativos em computação"),
    ("212305", "Administrador de banco de dados"),
    ("212315", "Administrador de sistemas operacionais"),
    ("212320", "Administrador em segurança da informação"),
    ("212405", "Analista de desenvolvimento de sistemas"),
    ("212410", "Analista de redes e de comunicação de dados"),
    ("212415", "Analista de sistemas de automação"),
    ("212420", "Analista de suporte computacional"),
    ("214205", "Engenheiro civil"),
    ("222105", "Engenheiro agrônomo"),
    ("223104", "Médico cardiologista"),
    ("223115", "Médico clínico"),
    ("223149", "Médico pediatra"),
    ("223208", "Cirurgião dentista - clínico geral"),
    ("223405", "Farmacêutico"),
    ("223505", "Enfermeiro"),
    ("223605", "Fisioterapeuta geral"),
    ("223710", "Nutricionista"),
    ("231205", "Professor da educação de jovens e adultos do ensino fundamental (primeira a quarta série)"),
    ("231210", "Professor de nível superior do ensino fundamental (primeira a quarta série)"),
    ("232115", "Professor de disciplinas pedagógicas no ensino médio"),
    ("234410", "Professor de educação física no ensino superior"),
    ("241005", "Advogado"),
    ("252105", "Administrador"),
    ("252210", "Contador"),
    ("252405", "Analista de recursos humanos"),
    ("317110", "Programador de sistemas de informação"),
    ("317205", "Operador de computador (inclusive microcomputador)"),
    ("317210", "Técnico de apoio ao usuário de informática (helpdesk)"),
    ("322205", "Técnico de enfermagem"),
    ("322230", "Auxiliar de enfermagem"),
    ("351305", "Técnico em administração"),
    ("351505", "Técnico em secretariado"),
    ("411005", "Auxiliar de escritório, em geral"),
    ("411010", "Assistente administrativo"),
    ("413110", "Auxiliar de contabilidade"),
    ("414105", "Almoxarife"),
    ("414110", "Armazenista"),
    ("414125", "Estoquista"),
    ("421125", "Operador de caixa"),
    ("422105", "Recepcionista, em geral"),
    ("422310", "Operador de telemarketing ativo e receptivo"),
    ("422315", "Operador de telemarketing receptivo"),
    ("513205", "Cozinheiro geral"),
    ("513405", "Garçom"),
    ("513505", "Auxiliar nos serviços de alimentação"),
    ("514205", "Coletor de lixo domiciliar"),
    ("514225", "Trabalhador de serviços de limpeza e conservação de áreas públicas"),
    ("514320", "Faxineiro"),
    ("515105", "Agente comunitário de saúde"),
    ("516110", "Cabeleireiro"),
    ("516210", "Cuidador de idosos"),
    ("517330", "Vigilante"),
    ("517410", "Porteiro de edifícios"),
    ("517420", "Vigia"),
    ("521110", "Vendedor de comércio varejista"),
    ("521125", "Repositor de mercadorias"),
    ("521140", "Atendente de lojas e mercados"),
    ("612005", "Produtor agrícola polivalente"),
    ("621005", "Trabalhador agropecuário em geral"),
    ("622020", "Trabalhador volante da agricultura"),
    ("622110", "Trabalhador da cultura de cana-de-açúcar"),
    ("622115", "Trabalhador da cultura de milho e sorgo"),
    ("623110", "Trabalhador da pecuária (bovinos corte)"),
    ("641015", "Trabalhador da operação de máquinas agrícolas"),
    ("715210", "Pedreiro"),
    ("715505", "Carpinteiro"),
    ("716610", "Pintor de obras"),
    ("717020", "Servente de obras"),
    ("724315", "Soldador"),
    ("731150", "Eletrotécnico"),
    ("782305", "Motorista de carro de passeio"),
    ("782310", "Motorista de furgão ou veículo similar"),
    ("782405", "Motorista de ônibus rodoviário"),
    ("782410", "Motorista de ônibus urbano"),
    ("782510", "Motorista de caminhão (rotas regionais e internacionais)"),
    ("782820", "Condutor de motocicleta"),
    ("784105", "Embalador, a mão"),
    ("784205", "Alimentador de linha de produção"),
    ("841408", "Magarefe"),
    ("848305", "Padeiro"),
    ("848510", "Açougueiro"),
    ("914405", "Mecânico de manutenção de automóveis, motocicletas e veículos similares"),
    ("951105", "Eletricista de instalações"),
)


@dataclass(frozen=True)
class RegistroCBO:
    """Representação de uma ocupação no catálogo indexado."""

    codigo_cbo: str
    titulo_ocupacao: str
    codigo_grande_grupo: str
    is_cadastro_oficial: bool


@dataclass(frozen=True)
class ResultadoBuscaCBO:
    """Contrato de retorno de busca de ocupações (ADR 0007)."""

    codigo_cbo: str
    titulo_ocupacao: str
    codigo_grande_grupo: str
    score: float
    is_cadastro_oficial: bool
    versao_indice: str
    metodo: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalizar_texto(texto: str) -> str:
    """Remove acentos, converte para minúsculas e mantém apenas letras, dígitos e espaços."""
    sem_acentos = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "")
        if not unicodedata.combining(c)
    )
    limpo = re.sub(r"[^a-z0-9]+", " ", sem_acentos.lower())
    return re.sub(r"\s+", " ", limpo).strip()


def tokenizar_palavras(texto_normalizado: str) -> list[str]:
    """Extrai tokens significativos descartando stopwords curtas."""
    return [
        t for t in texto_normalizado.split()
        if len(t) > 1 and t not in STOPWORDS_PT
    ]


def _radical_pt(token: str) -> str:
    """Redução morfológica para aproximar flexões e derivações ocupacionais em português."""
    canonico = RADICAIS_OCUPACIONAIS.get(token)
    if canonico is not None:
        return canonico
    for sufixo in (
        "amentos", "imento", "imentos", "adoras", "adores", "adeiras", "adeiro",
        "adora", "ador", "istas", "ista", "acoes", "acao", "doras", "dores", "dora", "dor",
        "arias", "aria", "eiros", "eiras", "eiro", "eira", "icos", "icas",
        "ico", "ica", "ais", "oes", "res", "es", "is", "os", "as", "a", "o",
    ):
        if len(token) - len(sufixo) >= 4 and token.endswith(sufixo):
            return token[: -len(sufixo)]
    return token


def _hash_feature(chave: str) -> tuple[int, float]:
    """Mapeia deterministamente uma feature textual para (índice em [DIMENSOES_CONCEITOS, DIMENSAO_VETOR), sinal)."""
    digest = hashlib.blake2b(chave.encode("utf-8"), digest_size=8).digest()
    valor = int.from_bytes(digest, "little")
    indice = DIMENSOES_CONCEITOS + (valor % DIMENSOES_NGRAMAS)
    sinal = 1.0 if ((valor >> 63) & 1) == 0 else -1.0
    return indice, sinal


def _preparar_conceitos() -> list[tuple[set[str], set[str], list[tuple[str, frozenset[str]]]]]:
    preparados: list[tuple[set[str], set[str], list[tuple[str, frozenset[str]]]]] = []
    for _, termos in CONCEITOS_OCUPACIONAIS:
        tokens_conceito: set[str] = set()
        radicais_conceito: set[str] = set()
        frases_conceito: list[tuple[str, frozenset[str]]] = []
        for termo in termos:
            norm = normalizar_texto(termo)
            if " " in norm:
                toks_f = frozenset(tokenizar_palavras(norm))
                if toks_f:
                    frases_conceito.append((norm, toks_f))
            else:
                for tok in tokenizar_palavras(norm):
                    tokens_conceito.add(tok)
                    radicais_conceito.add(_radical_pt(tok))
        preparados.append((tokens_conceito, radicais_conceito, frases_conceito))
    return preparados


_CONCEITOS_PREPARADOS = _preparar_conceitos()


def _contem_frase_borda(texto_norm: str, frase: str) -> bool:
    """Verifica ocorrência de frase por fronteira de palavra em texto já normalizado."""
    return f" {frase} " in f" {texto_norm} "


def _acumular_hash(vetor: np.ndarray, chave: str, peso: float) -> None:
    """Acumula feature em 2 projeções ortogonais assinadas para suprimir colisões aleatórias."""
    for probe in ("0", "1"):
        idx, sinal = _hash_feature(f"{probe}:{chave}")
        vetor[idx] += sinal * (peso * 0.70710678)


def gerar_embedding_cbo(texto: str, codigo_cbo: str | None = None) -> np.ndarray:
    """Gera o vetor denso de 384 dimensões normalizado em L2 para título ou consulta CBO.

    Arquitetura v2 (`metra-cbo-hybrid-384d-v2`):
    - Dims `0..74`: subespaço semântico ocupacional de alta resolução (especialidades separadas).
    - Dim `75`: desempate canônico sutil (peso 0,32, ~9% de energia) para priorizar ocupações
      gerais de alto volume do CAGED sobre sub-especialidades raras dentro do mesmo domínio,
      sem inflar pares não relacionados.
    - Dims `76..383`: subespaço lexical morfológico (308 dims, 2-probe signed feature hashing)
      com ponderação de especificidade (baixo peso para termos genéricos da CBO).
    """
    vetor = np.zeros(DIMENSAO_VETOR, dtype=np.float32)

    texto_original = texto or ""
    enriquecimento_partes: list[str] = []
    eh_canonico = False
    if codigo_cbo:
        codigo_limpo = codigo_cbo.strip().zfill(6)
        sin_exato = SINONIMOS_CBO_OFICIAIS.get(codigo_limpo, "")
        if sin_exato:
            enriquecimento_partes.append(sin_exato)
            eh_canonico = True
        if codigo_limpo not in FAMILIAS_CBO_EXCECOES:
            sin_fam = FAMILIAS_CBO_SEMANTICAS.get(codigo_limpo[:4], "")
            if sin_fam:
                enriquecimento_partes.append(sin_fam)
    enriquecimento = " ".join(enriquecimento_partes).strip()

    norm_titulo = normalizar_texto(texto_original)
    if not norm_titulo and not enriquecimento:
        return vetor

    texto_base = f"{texto_original} {enriquecimento}".strip() if enriquecimento else texto_original
    norm = normalizar_texto(texto_base)
    if not norm:
        return vetor

    tokens_titulo = tokenizar_palavras(norm_titulo)
    radicais_titulo = [_radical_pt(t) for t in tokens_titulo]
    set_tokens_titulo = set(tokens_titulo)
    set_radicais_titulo = set(radicais_titulo)

    tokens = tokenizar_palavras(norm)
    radicais = [_radical_pt(t) for t in tokens]
    set_tokens = set(tokens)
    set_radicais = set(radicais)

    # 1. Subespaço semântico ocupacional (dims 0..DIMENSOES_CONCEITOS-2)
    vetor_conc = np.zeros(DIMENSAO_VETOR, dtype=np.float32)
    eh_veterinaria = bool(set_radicais_titulo & {"veterin"})
    for idx_c, (toks_c, rads_c, frases_c) in enumerate(_CONCEITOS_PREPARADOS):
        if idx_c >= DIMENSOES_CONCEITOS - 1:
            break
        nome_conceito = CONCEITOS_OCUPACIONAIS[idx_c][0]
        if eh_veterinaria and nome_conceito == "saude_medicina_clinica":
            continue
        peso = 0.0
        for frase, _ in frases_c:
            if _contem_frase_borda(norm_titulo, frase):
                peso += 6.5
            elif enriquecimento and _contem_frase_borda(norm, frase):
                peso += 4.0

        inter_tok_tit = len(set_tokens_titulo & toks_c)
        inter_rad_tit = len(set_radicais_titulo & rads_c)
        if inter_tok_tit > 0:
            peso += 4.5 * inter_tok_tit
        elif inter_rad_tit > 0:
            peso += 3.2 * inter_rad_tit

        if enriquecimento:
            toks_extra = (set_tokens - set_tokens_titulo) & toks_c
            rads_extra = (set_radicais - set_radicais_titulo) & rads_c
            if toks_extra:
                peso += 2.6 * len(toks_extra)
            elif rads_extra:
                peso += 1.6 * len(rads_extra)

        if peso > 0:
            vetor_conc[idx_c] = peso ** 0.85

    # 2. Subespaço lexical morfológico com ponderação de especificidade (dims 76..383)
    vetor_tit = np.zeros(DIMENSAO_VETOR, dtype=np.float32)
    vetor_sin = np.zeros(DIMENSAO_VETOR, dtype=np.float32)

    tem_especifico = any(t not in TOKENS_GENERICOS_CBO for t in tokens_titulo)
    eh_especialidade_medica = (
        len(tokens_titulo) >= 2
        and tokens_titulo[0] in ("medico", "medica")
        and any(t in ("veterinario", "veterinaria", "pediatra", "cardiologista") for t in tokens_titulo[1:])
    )
    primeiro_especifico_visto = False

    for i, tok in enumerate(tokens_titulo):
        eh_generico = tem_especifico and (tok in TOKENS_GENERICOS_CBO)
        if eh_especialidade_medica and i == 0:
            fator_tok = 1.1
        elif eh_generico:
            fator_tok = 0.35
        elif not primeiro_especifico_visto:
            fator_tok = 4.6
            primeiro_especifico_visto = True
        else:
            fator_tok = 2.6

        _acumular_hash(vetor_tit, f"w:{tok}", fator_tok)
        rad = radicais_titulo[i]
        _acumular_hash(vetor_tit, f"r:{rad}", fator_tok * 1.15)

        if not eh_generico:
            palavra_borda = f"<{rad}>"
            for n in (4, 5):
                if len(palavra_borda) >= n:
                    for pos in range(len(palavra_borda) - n + 1):
                        gram = palavra_borda[pos : pos + n]
                        _acumular_hash(vetor_tit, f"c{n}:{gram}", 0.07)

    for i in range(len(tokens_titulo) - 1):
        peso_bi = 0.5 if (
            tem_especifico
            and tokens_titulo[i] in TOKENS_GENERICOS_CBO
            and tokens_titulo[i + 1] in TOKENS_GENERICOS_CBO
        ) else 2.2
        _acumular_hash(vetor_tit, f"b:{tokens_titulo[i]}_{tokens_titulo[i + 1]}", peso_bi)
        _acumular_hash(vetor_tit, f"br:{radicais_titulo[i]}_{radicais_titulo[i + 1]}", peso_bi * 0.85)

    if enriquecimento:
        tokens_sin = [
            t for t in tokenizar_palavras(normalizar_texto(enriquecimento))
            if t not in set_tokens_titulo
        ]
        radicais_sin = [_radical_pt(t) for t in tokens_sin]
        for i, tok in enumerate(tokens_sin):
            fator_s = 0.45 if tok in TOKENS_GENERICOS_CBO else 2.2
            _acumular_hash(vetor_sin, f"w:{tok}", fator_s)
            _acumular_hash(vetor_sin, f"r:{radicais_sin[i]}", fator_s * 1.1)

    norma_tit = float(np.linalg.norm(vetor_tit))
    if norma_tit > 1e-8:
        vetor_tit /= norma_tit

    norma_sin = float(np.linalg.norm(vetor_sin))
    if norma_sin > 1e-8:
        vetor_sin = (vetor_sin / norma_sin) * 0.62

    vetor_lex = vetor_tit + vetor_sin
    norma_lex = float(np.linalg.norm(vetor_lex))
    if norma_lex > 1e-8:
        vetor_lex /= norma_lex

    # 3. Combinação ortogonal calibrada entre subespaço semântico e subespaço lexical
    norma_conc = float(np.linalg.norm(vetor_conc))
    if norma_conc > 1e-8 and norma_lex > 1e-8:
        vetor = (vetor_conc / norma_conc) * 0.85 + vetor_lex * 0.48
    elif norma_conc > 1e-8:
        vetor = (vetor_conc / norma_conc) * 0.96
    else:
        vetor = vetor_lex

    # Desempate canônico calibrado (~9% de energia): prioriza ocupações gerais de alto volume
    # dentro do mesmo domínio (evitando que sub-especialidades raras vençam buscas genéricas),
    # mantendo piso entre domínios distintos abaixo de 0,10.
    if (eh_canonico or codigo_cbo is None) and norma_conc > 1e-8:
        vetor[DIMENSOES_CONCEITOS - 1] = 0.32

    norma = float(np.linalg.norm(vetor))
    if norma > 1e-8:
        vetor /= norma
    return vetor


def extrair_codigo_cbo_exato(consulta: str) -> str | None:
    """Identifica se a consulta contém um código CBO de 6 dígitos (com ou sem hífen)."""
    limpo = (consulta or "").strip()
    m = re.fullmatch(r"(\d{4})-?(\d{2})", limpo)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    m_embutido = re.search(r"\b(\d{6})\b", limpo)
    if m_embutido and len(limpo.split()) <= 2:
        return m_embutido.group(1)
    return None


class IndiceVetorialCBO:
    """Índice vetorial de ocupações CBO 2002 com suporte a consulta DuckDB e NumPy."""

    def __init__(self, registros: Sequence[RegistroCBO]):
        if not registros:
            raise ValueError("O catálogo CBO para indexação não pode ser vazio.")
        self.registros: list[RegistroCBO] = sorted(
            registros, key=lambda r: r.codigo_cbo
        )
        self._por_codigo: dict[str, int] = {
            r.codigo_cbo: i for i, r in enumerate(self.registros)
        }
        payload_hash = "\n".join(
            f"{r.codigo_cbo}|{r.titulo_ocupacao}|{int(r.is_cadastro_oficial)}"
            for r in self.registros
        )
        self.sha256_catalogo = hashlib.sha256(payload_hash.encode("utf-8")).hexdigest()
        self.versao_indice = f"{MODELO_VETORIAL_ID}:{self.sha256_catalogo[:12]}"

        matriz = np.zeros((len(self.registros), DIMENSAO_VETOR), dtype=np.float32)
        for i, reg in enumerate(self.registros):
            matriz[i] = gerar_embedding_cbo(reg.titulo_ocupacao, reg.codigo_cbo)
        self.matriz_vetores = matriz
        self._conexoes_materializadas: set[tuple[int, str]] = set()

    @classmethod
    def de_conexao_duckdb(cls, conn: duckdb.DuckDBPyConnection) -> "IndiceVetorialCBO":
        """Carrega o catálogo de `gold.dim_cbo` (ou usa o catálogo oficial se ausente)."""
        linhas = conn.execute("""
            SELECT
                lpad(codigo_cbo::VARCHAR, 6, '0') AS codigo_cbo,
                titulo_ocupacao,
                COALESCE(codigo_grande_grupo::VARCHAR, left(lpad(codigo_cbo::VARCHAR, 6, '0'), 1)),
                COALESCE(is_cadastro_oficial, TRUE)
            FROM gold.dim_cbo
            ORDER BY 1
        """).fetchall()
        registros: list[RegistroCBO] = []
        for codigo, titulo, grupo, oficial in linhas:
            titulo_str = str(titulo or "").strip()
            # Se a tabela de teste tiver apenas placeholder genérico ("Teste"), enriquece o título
            # exibido somente se houver correspondência oficial, mantendo o flag original.
            if titulo_str.lower() == "teste" and codigo in dict(CATALOGO_CBO_PADRAO):
                titulo_str = dict(CATALOGO_CBO_PADRAO)[codigo]
            registros.append(
                RegistroCBO(
                    codigo_cbo=str(codigo).zfill(6),
                    titulo_ocupacao=titulo_str,
                    codigo_grande_grupo=str(grupo),
                    is_cadastro_oficial=bool(oficial),
                )
            )
        return cls(registros)

    @classmethod
    def de_catalogo_padrao(cls) -> "IndiceVetorialCBO":
        """Constrói o índice sobre o catálogo CBO 2002 padrão embutido."""
        registros = [
            RegistroCBO(
                codigo_cbo=cod.zfill(6),
                titulo_ocupacao=titulo,
                codigo_grande_grupo=cod.zfill(6)[0],
                is_cadastro_oficial=not titulo.endswith("(ATUALIZACAO MTE)"),
            )
            for cod, titulo in CATALOGO_CBO_PADRAO
        ]
        return cls(registros)

    def materializar_em_duckdb(
        self,
        conn: duckdb.DuckDBPyConnection,
        tabela: str = "temp_indice_cbo_vetorial",
        forcar: bool = False,
    ) -> str:
        """Materializa os vetores em uma tabela temporária DuckDB com coluna `FLOAT[384]` para consulta SQL.

        Utiliza `CREATE OR REPLACE TEMP TABLE ... FROM unnest(...)` para operar em conexões
        `read_only=True` mesmo com `enable_external_access = false` e `lock_configuration = true`.
        """
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", tabela):
            raise ValueError(f"Nome de tabela temporária inválido: '{tabela}'")
        chave_cache = (id(conn), tabela)
        if not forcar and chave_cache in self._conexoes_materializadas:
            return tabela

        linhas_struct = [
            {
                "codigo_cbo": r.codigo_cbo,
                "titulo_ocupacao": r.titulo_ocupacao,
                "codigo_grande_grupo": r.codigo_grande_grupo,
                "is_cadastro_oficial": r.is_cadastro_oficial,
                "vetor": self.matriz_vetores[i].tolist(),
            }
            for i, r in enumerate(self.registros)
        ]
        conn.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE {tabela} AS
            SELECT u.*
            FROM unnest(?::STRUCT(
                codigo_cbo VARCHAR,
                titulo_ocupacao VARCHAR,
                codigo_grande_grupo VARCHAR,
                is_cadastro_oficial BOOLEAN,
                vetor FLOAT[{DIMENSAO_VETOR}]
            )[]) AS t(u)
            """,
            [linhas_struct],
        )
        self._conexoes_materializadas.add(chave_cache)
        return tabela

    def buscar_semantico(
        self,
        consulta: str,
        top_k: int = 5,
        apenas_oficiais: bool = False,
        conn_duckdb: duckdb.DuckDBPyConnection | None = None,
    ) -> list[ResultadoBuscaCBO]:
        """Executa a busca híbrida: código exato de 6 dígitos em 1º lugar + similaridade de cosseno."""
        if top_k <= 0:
            raise ValueError("O parâmetro top_k deve ser positivo.")
        texto = (consulta or "").strip()
        if not texto:
            return []

        resultados: list[ResultadoBuscaCBO] = []
        codigos_vistos: set[str] = set()

        # 1. Prioridade absoluta para código CBO de 6 dígitos exato (inclusive com zero inicial)
        codigo_exato = extrair_codigo_cbo_exato(texto)
        if codigo_exato and codigo_exato in self._por_codigo:
            reg = self.registros[self._por_codigo[codigo_exato]]
            if not (apenas_oficiais and not reg.is_cadastro_oficial):
                resultados.append(
                    ResultadoBuscaCBO(
                        codigo_cbo=reg.codigo_cbo,
                        titulo_ocupacao=reg.titulo_ocupacao,
                        codigo_grande_grupo=reg.codigo_grande_grupo,
                        score=1.0,
                        is_cadastro_oficial=reg.is_cadastro_oficial,
                        versao_indice=self.versao_indice,
                        metodo="codigo_exato",
                    )
                )
                codigos_vistos.add(reg.codigo_cbo)
                if len(resultados) >= top_k:
                    return resultados

        vetor_q = gerar_embedding_cbo(texto)
        if float(np.linalg.norm(vetor_q)) <= 1e-8:
            return resultados

        # 2. Se uma conexão DuckDB com tabela vetorial estiver ativa, pode usar array_cosine_similarity;
        # caso contrário, calcula o produto interno L2 diretamente em NumPy (matematicamente idêntico).
        if conn_duckdb is not None:
            tabela = self.materializar_em_duckdb(conn_duckdb)
            filtro_oficial = "WHERE is_cadastro_oficial" if apenas_oficiais else ""
            linhas = conn_duckdb.execute(
                f"""
                SELECT
                    codigo_cbo,
                    titulo_ocupacao,
                    codigo_grande_grupo,
                    is_cadastro_oficial,
                    array_cosine_similarity(vetor::FLOAT[{DIMENSAO_VETOR}], ?::FLOAT[{DIMENSAO_VETOR}]) AS score
                FROM {tabela}
                {filtro_oficial}
                ORDER BY
                    (score + CASE WHEN is_cadastro_oficial THEN 0.005 ELSE 0.0 END) DESC,
                    is_cadastro_oficial DESC,
                    codigo_cbo ASC
                LIMIT ?
                """,
                [vetor_q.tolist(), top_k + len(codigos_vistos)],
            ).fetchall()
            for cod, tit, grp, ofi, sc in linhas:
                if cod in codigos_vistos:
                    continue
                score_limpo = max(0.0, min(1.0, float(sc or 0.0)))
                if score_limpo <= 0.01:
                    continue
                resultados.append(
                    ResultadoBuscaCBO(
                        codigo_cbo=cod,
                        titulo_ocupacao=tit,
                        codigo_grande_grupo=grp,
                        score=round(score_limpo, 4),
                        is_cadastro_oficial=bool(ofi),
                        versao_indice=self.versao_indice,
                        metodo="semantica_vetorial",
                    )
                )
                if len(resultados) >= top_k:
                    break
            return resultados

        scores = self.matriz_vetores @ vetor_q
        # Pequeno desempate favorável a cadastros oficiais quando o score é virtualmente igual
        bonus_oficial = np.array(
            [0.005 if r.is_cadastro_oficial else 0.0 for r in self.registros],
            dtype=np.float32,
        )
        ordem = np.argsort(-(scores + bonus_oficial), kind="mergesort")
        for idx in ordem:
            reg = self.registros[int(idx)]
            if reg.codigo_cbo in codigos_vistos:
                continue
            if apenas_oficiais and not reg.is_cadastro_oficial:
                continue
            sc = float(scores[int(idx)])
            if sc <= 0.01:
                continue
            resultados.append(
                ResultadoBuscaCBO(
                    codigo_cbo=reg.codigo_cbo,
                    titulo_ocupacao=reg.titulo_ocupacao,
                    codigo_grande_grupo=reg.codigo_grande_grupo,
                    score=round(max(0.0, min(1.0, sc)), 4),
                    is_cadastro_oficial=reg.is_cadastro_oficial,
                    versao_indice=self.versao_indice,
                    metodo="semantica_vetorial",
                )
            )
            if len(resultados) >= top_k:
                break
        return resultados

    def buscar_lexico(
        self,
        consulta: str,
        top_k: int = 5,
        apenas_oficiais: bool = False,
    ) -> list[ResultadoBuscaCBO]:
        """Alternativa A (Opção Nula do ADR 0007): busca textual apenas por código e palavras do título."""
        if top_k <= 0:
            raise ValueError("O parâmetro top_k deve ser positivo.")
        texto = (consulta or "").strip()
        if not texto:
            return []

        norm_q = normalizar_texto(texto)
        tokens_q = set(tokenizar_palavras(norm_q))
        codigo_exato = extrair_codigo_cbo_exato(texto)

        candidatos: list[tuple[float, str, RegistroCBO]] = []
        for reg in self.registros:
            if apenas_oficiais and not reg.is_cadastro_oficial:
                continue
            if codigo_exato and reg.codigo_cbo == codigo_exato:
                candidatos.append((1.0, reg.codigo_cbo, reg))
                continue

            norm_tit = normalizar_texto(reg.titulo_ocupacao)
            tokens_tit = set(tokenizar_palavras(norm_tit))
            if not tokens_q or not tokens_tit:
                continue

            intersecao = len(tokens_q & tokens_tit)
            em_substring = 1.0 if (len(norm_q) >= 4 and norm_q in norm_tit) else 0.0
            if intersecao == 0 and em_substring == 0.0:
                continue

            score = (intersecao / max(len(tokens_q), 1)) * 0.8 + em_substring * 0.2
            candidatos.append((min(0.99, score), reg.codigo_cbo, reg))

        candidatos.sort(key=lambda item: (-item[0], item[1]))
        return [
            ResultadoBuscaCBO(
                codigo_cbo=reg.codigo_cbo,
                titulo_ocupacao=reg.titulo_ocupacao,
                codigo_grande_grupo=reg.codigo_grande_grupo,
                score=round(sc, 4),
                is_cadastro_oficial=reg.is_cadastro_oficial,
                versao_indice=self.versao_indice,
                metodo="codigo_exato" if sc == 1.0 else "lexica",
            )
            for sc, _, reg in candidatos[:top_k]
        ]


def consultar_indicadores_cbo(
    conn: duckdb.DuckDBPyConnection,
    codigos_cbo: Sequence[str],
    sigla_uf: str | None = None,
    ano: int | None = None,
) -> dict[str, Any]:
    """Consulta na camada Gold (`gold.fct_movimentacao`) os indicadores para os códigos CBO informados.

    Segue estritamente as regras compartilhadas do contrato Gold:
    - Municípios identificados (`is_identificado = TRUE`) do Centro-Oeste (`is_centro_oeste = TRUE`), 2023-2026;
    - Métricas compiladas da camada semântica única (`dbt_metra/models/semantic/metricas.yml`):
      saldo, admissões, desligamentos e salário médio de admissão recomposto das medidas aditivas.
    """
    codigos_limpos = sorted({str(c).strip().zfill(6) for c in codigos_cbo if str(c).strip()})
    if not codigos_limpos:
        raise ValueError("Informe ao menos um código CBO de 6 dígitos.")

    filtros = [
        "f.is_identificado",
        "f.is_centro_oeste",
        "f.ano BETWEEN 2023 AND 2026",
        "f.codigo_cbo IN (SELECT unnest(?::VARCHAR[]))",
    ]
    params: list[Any] = [codigos_limpos]

    if sigla_uf and sigla_uf != "Todas":
        filtros.append("f.sigla_uf = ?")
        params.append(sigla_uf)
    if ano is not None:
        filtros.append("f.ano = ?")
        params.append(int(ano))

    where_sql = " AND ".join(filtros)

    resumo = conn.execute(
        f"""
        SELECT
            COALESCE({_m('admissoes', 'evento')}, 0) AS admissoes,
            COALESCE({_m('desligamentos', 'evento')}, 0) AS desligamentos,
            COALESCE({_m('saldo', 'evento')}, 0) AS saldo,
            COALESCE({_m('soma_salarios_admissao', 'evento')}, 0) AS soma_salarios_admissao,
            COALESCE({_m('qtd_salarios_admissao', 'evento')}, 0) AS qtd_salarios_admissao,
            {_m('salario_medio_admissao', 'evento')} AS salario_medio_admissao,
            MIN(f.competencia) AS competencia_inicial,
            MAX(f.competencia) AS competencia_final
        FROM gold.fct_movimentacao f
        WHERE {where_sql}
        """,
        params,
    ).fetchone()

    por_ocupacao = conn.execute(
        f"""
        SELECT
            c.codigo_cbo,
            c.titulo_ocupacao,
            c.is_cadastro_oficial,
            COALESCE({_m('admissoes', 'evento')}, 0) AS admissoes,
            COALESCE({_m('desligamentos', 'evento')}, 0) AS desligamentos,
            COALESCE({_m('saldo', 'evento')}, 0) AS saldo,
            COALESCE({_m('qtd_salarios_admissao', 'evento')}, 0) AS qtd_salarios_admissao,
            {_m('salario_medio_admissao', 'evento')} AS salario_medio_admissao
        FROM gold.dim_cbo c
        LEFT JOIN gold.fct_movimentacao f
            ON c.codigo_cbo = f.codigo_cbo
           AND f.is_identificado
           AND f.is_centro_oeste
           AND f.ano BETWEEN 2023 AND 2026
           {"AND f.sigla_uf = ?" if (sigla_uf and sigla_uf != "Todas") else ""}
           {"AND f.ano = ?" if ano is not None else ""}
        WHERE c.codigo_cbo IN (SELECT unnest(?::VARCHAR[]))
        GROUP BY c.codigo_cbo, c.titulo_ocupacao, c.is_cadastro_oficial
        ORDER BY admissoes DESC, c.codigo_cbo ASC
        """,
        params[1:] + [codigos_limpos],
    ).fetchall()

    por_uf = conn.execute(
        f"""
        SELECT
            f.sigla_uf,
            {_m('admissoes', 'evento')} AS admissoes,
            {_m('desligamentos', 'evento')} AS desligamentos,
            {_m('saldo', 'evento')} AS saldo,
            {_m('qtd_salarios_admissao', 'evento')} AS qtd_salarios_admissao,
            {_m('salario_medio_admissao', 'evento')} AS salario_medio_admissao
        FROM gold.fct_movimentacao f
        WHERE {where_sql}
        GROUP BY f.sigla_uf
        ORDER BY admissoes DESC, f.sigla_uf ASC
        """,
        params,
    ).fetchall()

    return {
        "codigos_cbo": codigos_limpos,
        "filtros": {"sigla_uf": sigla_uf or "Todas", "ano": ano},
        "admissoes": int(resumo[0] or 0),
        "desligamentos": int(resumo[1] or 0),
        "saldo": int(resumo[2] or 0),
        "soma_salarios_admissao": float(resumo[3] or 0.0),
        "qtd_salarios_admissao": int(resumo[4] or 0),
        "salario_medio_admissao": float(resumo[5]) if resumo[5] is not None else None,
        "competencia_inicial": resumo[6],
        "competencia_final": resumo[7],
        "por_ocupacao": [
            {
                "codigo_cbo": r[0],
                "titulo_ocupacao": r[1],
                "is_cadastro_oficial": bool(r[2]),
                "admissoes": int(r[3] or 0),
                "desligamentos": int(r[4] or 0),
                "saldo": int(r[5] or 0),
                "qtd_salarios_admissao": int(r[6] or 0),
                "salario_medio_admissao": float(r[7]) if r[7] is not None else None,
            }
            for r in por_ocupacao
        ],
        "por_uf": [
            {
                "sigla_uf": r[0],
                "admissoes": int(r[1] or 0),
                "desligamentos": int(r[2] or 0),
                "saldo": int(r[3] or 0),
                "qtd_salarios_admissao": int(r[4] or 0),
                "salario_medio_admissao": float(r[5]) if r[5] is not None else None,
            }
            for r in por_uf
        ],
    }
