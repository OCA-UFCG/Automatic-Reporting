import re
import unicodedata
from datetime import datetime

from utils.external.docs import CardDoPanorama
from utils.formatting import coerce_para_float, formatar_numero_ptbr
from utils.geografia import separar_cidade_uf
from utils.render.placeholders import substituir_placeholders


def formatar_data_extenso(data: datetime) -> str:
    meses = [
        "janeiro", "fevereiro", "março", "abril", "maio", "junho",
        "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
    ]
    return f"{data.day:02d} de {meses[data.month - 1]} de {data.year}"


def formatar_data_hora_extenso(data: datetime) -> str:
    return f"{formatar_data_extenso(data)}, {data.strftime('%H:%M')}"


# Catálogo dos cards do bloco "Panorama de indicadores" da capa de cada
# macrotema, lido do contexto já mesclado em services/generation.py.
#
# `relatorios_auto.vw_indicadores` guarda cada indicador como um quarteto de
# colunas com uma base comum — nm_<base> (rótulo), valor_<base>, fonte_<base>
# e unid_<base>. Rótulo, fonte e unidade vêm de lá, não daqui: antes eram
# repetidos em Python e a cópia já tinha divergido (o card de desertificação
# dizia "Índice de aridez, 2021"; a view diz "Xavier et al. (2019) e OCA").
# Quem edita a view não tem como saber que precisa editar Python também.
#
# Então este catálogo é só quais indicadores entram em cada macrotema e em que
# ordem — uma lista de bases, seguindo o catálogo de big numbers mantido pela
# equipe editorial. O conteúdo do card é todo do banco.

# Teto de casas decimais para os valores lidos da view, que chegam como string
# ("0.467", "419379", "-7305491.00"). É teto, não piso: zeros à direita são
# cortados, então 0,770 vira "0,77" e 0,467 continua "0,467".
_DECIMAIS_VIEW = 3

# Percentuais saem com 2 casas, sem cortar zeros: a revisão editorial
# padronizou duas casas, e a view já arredonda com round(..., 2). Cortar o zero
# deixava "90,8%" ao lado de "32,62%" no mesmo bloco. O que termina em ,00 sai
# inteiro ("88%", "0%"), como no texto (_formatar_valor).
_DECIMAIS_PERCENTUAL = 2

# A view é consistente no padrão nm_/valor_/fonte_/unid_ com uma exceção: o
# rótulo da população feminina é `nm_pop_feminina`, enquanto valor_, fonte_ e
# unid_ usam `pop_feminino` (compare com `pop_masculina`, regular nas quatro).
# Sem este de/para o card sai da capa em silêncio — o rótulo existe e está
# preenchido, só não no nome que o resto do quarteto anuncia. Remover quando a
# coluna for renomeada no banco.
_ROTULO_IRREGULAR = {"pop_feminino": "nm_pop_feminina"}

# Indicador que só faz sentido quando o grupo existe no município: com
# população zero, "0%" lê como ausência de alfabetização em vez de ausência do
# grupo. Chave = base na view; valor = coluna de população que precisa existir.
_CONDICAO_POR_BASE = {
    "alfabetizada_quilombola": "valor_pop_quilombola",
    "alfabetizada_indigena": "valor_pop_indigena",
}

# Ícone dedicado por base, quando o indicador tem um mais específico do que o
# ícone genérico do macrotema. Recuperado do commit 15a9691 ("feat: new svgs
# for indicators"): aquele commit ainda usava os nomes de coluna completos da
# migração anterior (ex. "sem_instrucao_fund_incomp_per", "qtd_unidades_
# conservacao") e o merge com a reescrita da view (PR #91-like, base curta)
# descartou essas linhas por conflito de estrutura — os SVGs chegaram ao
# Brand.jsx, mas nada aqui os referenciava. Bases não listadas aqui caem no
# ícone do macrotema.
_ICONE_POR_BASE = {
    "pop_residente": "populacao_residente",
    "pop_masculina": "populacao_masculina",
    "pop_feminino": "populacao_feminina",
    "pop_indigena": "populacao_indigena",
    "pop_quilombola": "populacao_quilombola",
    "pop_rua": "situacao_rua",
    "fundamental_incom": "fundamental_incompleto",
    "fundamental_com": "fundamental_completo",
    "medio_com": "medio_completo",
    "superior_com": "superior_completo",
    "alfabetizada_indigena": "indigena_alfabetizada",
    "alfabetizada_quilombola": "quilombola_alfabetizada",
    "esgotamento": "esgoto",
    "asd": "desertificacao",
    "asd_avanço": "variacao_area_suscetivel_desertificacao",
    "cisternas": "cisternas",
    "abastecimento_humano": "cisterna_1_agua",
    "escolares": "cisterna_escolar",
    "irrigacao": "cisterna_2_agua",
    "uc": "unidades_conservacao",
    "uc_pi": "protecao_integral",
    "uc_uso": "uso_sustentavel",
    "uc_pct": "area_conservacao",
    "nascidos": "nascidos_vivos",
    "mortalidade_infantil": "mortalidade_infantil",
    "doses": "vacinas",
    "estabelecimento": "numero_estabelecimentos",
    "unidade_basica": "unidades_basicas",
    "clinica_centro_especialidade": "posto_saude",
    "exportacao": "exportacao",
    "importacao": "importacao",
    "balanca": "balanca",
    "idhm": "idhm",
    "idhm_educacao": "idhm_educacao",
    "idhm_longevidade": "idhm_longevidade",
    "idhm_renda": "idhm_renda",
    "gini": "gini",
    "pib_capita": "pib_capita",
}

INDICADORES_POR_MACROTEMA: dict[str, tuple[str, ...]] = {
    "demografia": (
        "pop_residente",
        "pop_masculina",
        "pop_feminino",
        "pop_indigena",
        "pop_quilombola",
        "pop_rua",
    ),
    # Educação guarda o valor em `per_<base>` em vez de `valor_<base>`; nm_,
    # fonte_ e unid_ seguem o mesmo padrão dos demais, então rótulo e fonte
    # também vêm da view.
    "educacao": (
        "fundamental_incom",
        "fundamental_com",
        "medio_com",
        "superior_com",
        "alfabetizada_quilombola",
        "alfabetizada_indigena",
    ),
    "saude": (
        "nascidos",
        "mortalidade_infantil",
        "doses",
        "estabelecimento",
        "unidade_basica",
        "clinica_centro_especialidade",
    ),
    # Os 6 que o Doc de economia pede (PR #126). Renda per capita e Gini saíram
    # daqui e ficam só em `desenvolvimento-social`, para não repetir o mesmo
    # número em dois macrotemas.
    #
    # A divergência de `carga_tributaria` que estava pendente aqui se resolve
    # sozinha ao ler o rótulo da view: ela diz "Receita tributária municipal",
    # que é o que o número realmente é (valor arrecadado em R$, não a razão
    # sobre o PIB que "carga tributária" sugere). O nome da base continua
    # enganoso; o card, não.
    "economia-renda": (
        "pib",
        "pib_capita",
        "carga_tributaria",
        "exportacao",
        "importacao",
        "balanca",
    ),
    "desenvolvimento-social": (
        "idhm",
        "idhm_educacao",
        "idhm_longevidade",
        "idhm_renda",
        "renda_capita",
        "gini",
    ),
    # Os cards de energia (qtd_usinas, potencia_renovavel,
    # potencia_nao_renovavel) saíram: não existe coluna correspondente em
    # vw_indicadores, então nunca tiveram valor desde a migração dela.
    "saneamento": ("esgotamento", "banheiro", "coleta_lixo"),
    # `cisternas`/`abastecimento_humano`/`irrigacao` substituem os antigos
    # `total_2025`/`primeira_agua_qtd`/`segunda_agua_qtd`, que vinham de
    # buscar_tecnologias_acesso_agua. Além de a view já trazer fonte e ano,
    # isso mata o bug do ano fixo: `total_2025` só existia quando o município
    # tinha dado exatamente de 2025 (ver _DECADAS_SERIE_HISTORICA em
    # utils/queries/hidraulica.py). O card de suscetibilidade à escassez saiu
    # junto: não há coluna para ele na view. `escolares` (cisternas da
    # atividade escolar) vem por último, na ordem do parágrafo de abertura do
    # Doc (1ª água, 2ª água, escolares), e não na das colunas da view.
    "hidraulica": ("cisternas", "abastecimento_humano", "irrigacao", "escolares"),
    # `uc_pct` (fração do território municipal em UC) substitui `uc_area`, que
    # somava a área inteira de toda UC que tocasse o município e por isso
    # passava da área do próprio município (Alcântara/MA: 2.633.545 ha de UC
    # num município de 1.168 km²). Pedido do Vini em 07/12/2026.
    "meio-ambiente": ("asd", "asd_avanço", "uc", "uc_pct", "uc_pi", "uc_uso"),
}


def _tem_numero(texto: str) -> bool:
    return any(c.isdigit() for c in texto)


def _sem_zeros_inteiros(texto: str) -> str:
    return texto.removesuffix(",00")


def _formatar_valor_indicador(
    valor: object,
    decimais: int,
    prefixo: str = "",
    sufixo: str = "",
    cortar_zeros: bool = True,
) -> str | None:
    """Formata o valor de um indicador em pt-BR, cortando zeros à direita.

    `decimais` é um teto, não um piso: 0.770 vira "0,77" e 0.443 vira "0,443".
    Isso evita tanto a precisão falsa ("0,770") quanto o arredondamento que
    achataria índices vizinhos. Com `cortar_zeros=False`, `decimais` vira casas
    fixas (percentuais: 90.80 continua "90,80"), menos o ,00 (88.00 vira "88"). Retorna None quando não há valor a exibir — o
    card é omitido em vez de mostrar "N/D".
    """
    if valor is None:
        return None

    texto_bruto = str(valor).strip()
    if not texto_bruto:
        return None

    texto = formatar_numero_ptbr(valor, decimais=decimais)
    if not _tem_numero(texto):
        return texto
    if cortar_zeros and decimais and "," in texto:
        texto = texto.rstrip("0").rstrip(",")
    else:
        texto = _sem_zeros_inteiros(texto)

    return f"{prefixo}{texto}{sufixo}"


def _afixos_da_unidade(unidade: str) -> tuple[str, str]:
    """Deriva prefixo/sufixo do card a partir de `unid_<base>` da view.

    A coluna é texto livre e mistura unidade ("km²", "R$") com descrição
    ("Pessoas residentes", "Óbitos infantis por mil nascidos vivos"). Só as
    formas monetárias e de área/percentual viram marca no número; o resto fica
    apenas no rodapé. Sem isso, "0,05" (domicílios sem banheiro) e "630,03"
    (renda per capita) sairiam sem % e sem R$ — números que enganam.

    ponytail: casamento por texto livre. Se a view ganhar uma coluna de
    unidade padronizada (código em vez de rótulo), trocar por um de/para.
    """
    unidade = unidade.strip()
    if "(%)" in unidade or unidade == "%" or unidade.startswith("Percentual"):
        return "", "%"
    if unidade.startswith("R$"):
        return "R$ ", ""
    if unidade.startswith("US$"):
        return "US$ ", ""
    if unidade.endswith("km²"):
        return "", " km²"
    if "(ha)" in unidade:
        return "", " ha"
    return "", ""


def _card_da_view(
    base: str, contexto: dict, macrotema_icone: str
) -> dict[str, str] | None:
    """Monta um card a partir do quarteto nm_/valor_/fonte_/unid_ da view."""
    condicao = _CONDICAO_POR_BASE.get(base)
    if condicao and not coerce_para_float(contexto.get(condicao), default=0.0):
        return None

    prefixo, sufixo = _afixos_da_unidade(str(contexto.get(f"unid_{base}") or ""))
    # Os indicadores de educação guardam o valor em `per_<base>` em vez de
    # `valor_<base>`; o resto do quarteto (nm_/fonte_/unid_) é idêntico.
    valor_bruto = contexto.get(f"valor_{base}")
    if valor_bruto is None:
        valor_bruto = contexto.get(f"per_{base}")
    percentual = sufixo == "%"
    valor = _formatar_valor_indicador(
        valor_bruto,
        decimais=_DECIMAIS_PERCENTUAL if percentual else _DECIMAIS_VIEW,
        prefixo=prefixo,
        sufixo=sufixo,
        cortar_zeros=not percentual,
    )
    if valor is None:
        return None

    # Sem rótulo não há card: o texto vem da view ou não existe. Preencher
    # daqui esconderia um buraco no banco em vez de corrigi-lo — a ausência do
    # card na capa é o sinal de que falta dado.
    nome = str(contexto.get(_ROTULO_IRREGULAR.get(base, f"nm_{base}")) or "").strip()
    if not nome:
        return None

    return {
        "nome": nome,
        "fonte": str(contexto.get(f"fonte_{base}") or "").strip(),
        "valor": valor,
        "rodape": str(contexto.get(f"unid_{base}") or "").strip(),
        "icone": _ICONE_POR_BASE.get(base, macrotema_icone),
    }


def montar_indicadores_macrotema(
    macrotema_slug: str,
    linha: dict | None = None,
    macrotema_icone: str = "chart",
) -> list[dict[str, str]]:
    """Monta os cards de indicador de um macrotema a partir do contexto.

    `linha` é o contexto já mesclado do relatório, que inclui as colunas de
    `relatorios_auto.vw_indicadores`. Indicadores sem valor no banco são
    omitidos: um card a menos é preferível a um número inventado.
    """
    contexto = linha or {}
    cards: list[dict[str, str]] = []

    for base in INDICADORES_POR_MACROTEMA.get(macrotema_slug, ()):
        card = _card_da_view(base, contexto, macrotema_icone)
        if card is not None:
            cards.append(card)

    return cards


# Ícone dos cards declarados no Doc (bloco "Panorama de indicadores", só no Doc
# estadual por enquanto), pelo campo do valor sem o prefixo `uf_` da matview
# estadual. _ICONE_POR_BASE não serve: é chaveado pelas bases da vw_indicadores, que
# o Doc não cita. Campo fora da lista cai no ícone do macrotema.
_ICONE_POR_CAMPO_DO_DOC = {
    "pop_total_2022": "populacao_residente",
    "pop_homem": "populacao_masculina",
    "pop_mulher": "populacao_feminina",
    "pop_ind_2022": "populacao_indigena",
    "pop_qui": "populacao_quilombola",
    "pop_rua_2026": "situacao_rua",
    # Educação (Doc estadual de 11/11/2026). A taxa de alfabetização usa o ícone laranja
    # de Educação que não tinha uso (16/11/2026): com o ícone do tema ("book", traço em
    # currentColor e sem a cor do tema), ela era o único card preto do Panorama.
    "alfabetizado_per": "reducao_alfabetizados",
    "sem_instr_per_2022": "fundamental_incompleto",
    "fund_comp_per": "fundamental_completo",
    # O Doc usa o 2º nível mais frequente para "Médio completo": nos 9 estados ele é o
    # médio, mas a matview não tem coluna própria do médio. Se ganhar, trocar aqui.
    "seg_nivel_per": "medio_completo",
    "sup_comp_per": "superior_completo",
    # Ainda não existem na est_educacao (o Doc avisa); o ícone fica pronto para quando vierem.
    "alfab_qui_per_2022": "quilombola_alfabetizada",
    "alfab_ind_per_2022": "indigena_alfabetizada",
    # O Doc de área junta indígena e quilombola num card só, em texto (17/11/2026).
    "alfab_ind_qui_txt": "indigena_alfabetizada",
    # O Doc de área passou a usar a versão curta, "80,80% e 77,22%" (23/11/2026). Sem esta
    # entrada, o card caía no ícone do tema e saía preto.
    "alfab_ind_qui_curto_txt": "indigena_alfabetizada",
    # Saúde (Doc estadual de 11/11/2026): os mesmos ícones das bases municipais
    # equivalentes em _ICONE_POR_BASE.
    "nascidos": "nascidos_vivos",
    "mortalidade_2025": "mortalidade_infantil",
    "dose_aplicada": "vacinas",
    "estabelecimento_2025": "numero_estabelecimentos",
    "ubs_total": "unidades_basicas",
    # Ainda não existe na est_saude (o Doc avisa); o ícone fica pronto para quando vier.
    "clinicas_total_2025": "posto_saude",
    # Economia e Renda (Doc estadual de 11/11/2026). PIB e VAB do maior setor não têm
    # ícone próprio e ficam com o do tema, como o PIB no municipal.
    "pibcapita_2023": "pib_capita",
    "fob_exportado_ultimo": "exportacao",
    "fob_importado_ultimo": "importacao",
    "valor_balanca1_dado": "balanca",
    # O Doc estadual escreve `$uf_valor_balança1`, com ç (é o nome da coluna na matview);
    # _icone_do_card_do_doc tira o acento antes de procurar aqui. O de área usa o _abs.
    "valor_balanca1": "balanca",
    "valor_balanca1_abs": "balanca",
    # Infraestrutura e Saneamento (Doc estadual de 11/11/2026). Banheiro e coleta de
    # lixo não têm ícone próprio e ficam com o do tema, como no municipal.
    "esgoto_rede_2022": "esgoto",
    # Segurança Hídrica (Doc estadual de 11/11/2026): os ícones das cisternas do municipal.
    "total_2025": "cisternas",
    "primeira_agua_qtd": "cisterna_1_agua",
    "segunda_agua_qtd": "cisterna_2_agua",
    "escolares_qtd": "cisterna_escolar",
    # Meio Ambiente (Doc estadual de 11/11/2026): os mesmos ícones das bases municipais.
    "asd_2021": "desertificacao",
    "asd_variacao_pp_txt": "variacao_area_suscetivel_desertificacao",
    "n_uc": "unidades_conservacao",
    "area_uc_uf_ha": "area_conservacao",
    # O Doc de área usa `$area_area_uc_ha`, sem o `_uf` (17/11/2026).
    "area_uc_ha": "area_conservacao",
    "n_protecao_pi": "protecao_integral",
    "n_protecao_us": "uso_sustentavel",
}

# Ícone pelo rótulo, para card com valor fixo no Doc e sem `$campo` (o Doc de
# Desenvolvimento Social da área digita as medianas, 17/11/2026). Os mesmos ícones das
# bases municipais em _ICONE_POR_BASE. A ordem importa: "idhm" casa com os componentes,
# então vem depois deles. Renda per capita não tem ícone próprio, como no municipal.
_ICONE_POR_ROTULO_DO_DOC = (
    ("idhm educa", "idhm_educacao"),
    ("idhm longevidade", "idhm_longevidade"),
    ("idhm renda", "idhm_renda"),
    ("idhm", "idhm"),
    ("gini", "gini"),
)

# `\w` e não `[A-Za-z0-9_]`: a coluna `valor_balança1` tem ç, e a classe ASCII cortava
# o nome em `valor_balan`, que não está no mapa (17/11/2026).
_CAMPO_DO_VALOR = re.compile(r"\$(\w+)")
# `$campo` que sobrou sem valor depois de substituir_placeholders: `$` seguido do
# começo de um nome de campo, com ou sem espaço (o Doc de Educação tem
# "educacao.$ uf_seg_nivel_per"). Um `$` qualquer não serve: os cards de Economia
# são moeda ("R$ 96,96 bilhões", "US$ -17.551.669") e sumiam todos (11/11/2026).
_CAMPO_SEM_VALOR = re.compile(r"\$\s?[A-Za-z_]")


def montar_indicadores_do_doc(
    cards_do_doc: list[CardDoPanorama],
    contexto: dict,
    macrotema_slug: str,
    macrotema_icone: str = "chart",
) -> list[dict[str, str]]:
    """Cards do bloco "Panorama de indicadores" do Doc: o rótulo do Doc, o valor
    resolvido contra o contexto e, quando o Doc traz a legenda "fonte • unidade", a
    fonte e o rodapé. Valor vazio ou com `$campo` sem resolver omite o card, como em
    montar_indicadores_macrotema: um card a menos é preferível a um placeholder cru.

    Ex.: montar_indicadores_do_doc(
        [CardDoPanorama("População residente", "demografia.$uf_pop_total_2022")],
        {"uf_pop_total_2022": 3974687}, "demografia",
    )[0]["valor"] == "3.974.687"
    """
    cards: list[dict[str, str]] = []
    for card_do_doc in cards_do_doc:
        card = _card_do_doc(card_do_doc, contexto, macrotema_slug, macrotema_icone)
        if card is not None:
            cards.append(card)
    return cards


def _card_do_doc(
    card_do_doc: CardDoPanorama, contexto: dict, macrotema_slug: str, macrotema_icone: str
) -> dict[str, str] | None:
    valor = substituir_placeholders(card_do_doc.valor, contexto, macrotema_slug).strip()
    if not valor or _CAMPO_SEM_VALOR.search(valor):
        return None
    fonte, _, rodape = card_do_doc.legenda.partition("•")
    return {
        "nome": card_do_doc.rotulo,
        "fonte": _fonte_do_card(fonte.strip(), contexto, macrotema_slug),
        "valor": valor,
        "rodape": rodape.strip(),
        "icone": _icone_do_card_do_doc(card_do_doc, macrotema_icone),
    }


def _fonte_do_card(fonte: str, contexto: dict, macrotema_slug: str) -> str:
    """A fonte da legenda do card. Com `$campo` (Doc de economia de área, 23/11/2026:
    "SECEX (economia.$area_balanca_mes_final de economia.$area_balanca_ano)"), passa
    pelos placeholders; campo sem valor deixa a fonte vazia, e o card fica. Sem `$`, a
    fonte sai como está no Doc.

    Ex.: _fonte_do_card("SECEX ($uf_balanca_mes_final de $uf_balanca_ano)",
                        {"uf_balanca_mes_final": "agosto", "uf_balanca_ano": 2026}, "economia-renda")
         == "SECEX (agosto de 2026)"
    """
    if "$" not in fonte:
        return fonte
    resolvida = substituir_placeholders(fonte, contexto, macrotema_slug).strip()
    return "" if _CAMPO_SEM_VALOR.search(resolvida) else resolvida


def _icone_do_card_do_doc(card_do_doc: CardDoPanorama, macrotema_icone: str) -> str:
    """Ícone pelo campo do valor; sem campo no mapa, pelo rótulo; senão, o do tema.

    Ex.: _icone_do_card_do_doc(CardDoPanorama("Saldo", "US$ $uf_valor_balança1"), "dollar")
         == "balanca"
    """
    icone = _icone_pelo_campo(card_do_doc.valor) or _icone_pelo_rotulo(card_do_doc.rotulo)
    return icone or macrotema_icone


def _icone_pelo_campo(modelo: str) -> str | None:
    campo = _CAMPO_DO_VALOR.search(modelo)
    if campo is None:
        return None
    # O mapa é pelo nome municipal da coluna: tira o prefixo do estado (`uf_`) ou da área
    # de interesse (`area_`, 12/11/2026), que têm as mesmas colunas.
    nome = re.sub(r"^(?:uf|area)_", "", _sem_acento(campo.group(1)))
    return _ICONE_POR_CAMPO_DO_DOC.get(nome)


def _icone_pelo_rotulo(rotulo: str) -> str | None:
    rotulo_normalizado = _sem_acento(rotulo).lower()
    for trecho, icone in _ICONE_POR_ROTULO_DO_DOC:
        if trecho in rotulo_normalizado:
            return icone
    return None


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def montar_score_macrotema(linha: dict) -> dict[str, str]:
    def primeiro_valor(*chaves: str, fallback: str = "N/D") -> str:
        for chave in chaves:
            valor = linha.get(chave)
            if valor is not None and str(valor).strip():
                return str(valor)
        return fallback

    return {
        "valor": primeiro_valor("score_geral", "score", fallback="3,66"),
        "maximo": primeiro_valor("score_maximo", fallback="5"),
        "status": primeiro_valor(
            "score_status",
            fallback="Acima da média nacional",
        ),
        "descricao": (
            "Score calculado a partir dos indicadores presentes em cada um "
            "dos temas e sua relação com média nacional."
        ),
        "texto_apoio": primeiro_valor(
            "score_texto_apoio", "texto_score", fallback=""
        ),
    }


def montar_capa_relatorio(
    linha: dict,
    gerado_em: datetime,
    macrotema_nome: str = "Saúde",
    macrotema_slug: str = "",
) -> dict[str, object]:
    cidade_nome, uf = separar_cidade_uf(linha.get("nm_mun", ""))
    if not uf:
        uf = str(
            linha.get("sigla_uf")
            or linha.get("uf")
            or linha.get("sg_uf")
            or ""
        ).strip().upper()
    macrotema_normalizado = macrotema_nome.casefold()
    macrotema_icone = "chart"
    macrotema_cor = ""
    if macrotema_slug:
        from utils.data.macrotemas import MACROTEMAS
        dados_macrotema = MACROTEMAS.get(macrotema_slug, {})
        macrotema_icone = dados_macrotema.get("icone", "chart")
        macrotema_cor = dados_macrotema.get("cor", "")
    else:
        if "saúde" in macrotema_normalizado or "saude" in macrotema_normalizado:
            macrotema_icone = "health"
            macrotema_cor = "#E5333F"
        elif "educa" in macrotema_normalizado:
            macrotema_icone = "book"
            macrotema_cor = "#FFD65A"
        elif "demo" in macrotema_normalizado:
            macrotema_icone = "people"
            macrotema_cor = "#D65384"
        elif "desenvolvimento" in macrotema_normalizado or "social" in macrotema_normalizado:
            macrotema_icone = "social"
            macrotema_cor = "#7C46E1"
        elif "economia" in macrotema_normalizado or "renda" in macrotema_normalizado:
            macrotema_icone = "dollar"
            macrotema_cor = "#F79339"
        elif "saneamento" in macrotema_normalizado or "infraestrutura" in macrotema_normalizado:
            macrotema_icone = "wrench"
            macrotema_cor = "#001A72"
        elif "meio" in macrotema_normalizado or "ambiente" in macrotema_normalizado:
            macrotema_icone = "leaf"
            macrotema_cor = "#B0CC41"
        elif "hídrica" in macrotema_normalizado or "hidrica" in macrotema_normalizado or "segurança" in macrotema_normalizado:
            macrotema_icone = "water"
            macrotema_cor = "#35B2DB"
        elif "instrumentos" in macrotema_normalizado or "sudene" in macrotema_normalizado:
            macrotema_icone = "chart"
            macrotema_cor = "#018F39"

    def primeiro_valor(*chaves: str, fallback: str = "N/D") -> str:
        for chave in chaves:
            valor = linha.get(chave)
            if valor is not None and str(valor).strip():
                return str(valor)
        return fallback

    def numero_formatado(*chaves: str, decimais: int = 0, fallback: str = "N/D") -> str:
        for chave in chaves:
            valor = linha.get(chave)
            if valor is None or not str(valor).strip():
                continue
            return formatar_numero_ptbr(valor, decimais=decimais)
        return fallback

    area = _sem_zeros_inteiros(
        numero_formatado("valor_area_municipio", "area_territorial", decimais=2)
    )

    return {
        "data_extenso": formatar_data_extenso(gerado_em),
        "data_hora_extenso": formatar_data_hora_extenso(gerado_em),
        "cidade_nome": cidade_nome,
        "uf": uf,
        "inicio_relatorio": "Dados municipais reunidos em uma única plataforma",
        "inicio_relatorio_subtitulo": "",
        "introducao": "",
        "introducao_html": [],
        "relatorio_geral": "",
        "relatorio_geral_html": [],
        "resumo_relatorio": "",
        "resumo_relatorio_html": [],
        "resumo_cidade": "",
        "resumo_cidade_html": [],
        "diagnostico_cidade": "",
        "diagnostico_cidade_html": [],
        "mapa_principal": "",
        "macrotema": {
            "nome": macrotema_nome,
            "icone": macrotema_icone,
            "status": primeiro_valor(
                "macrotema_status",
                "status_macrotema",
                fallback="Muito acima da média nacional",
            ),
         "resumo": primeiro_valor("resumo_tema", fallback=""),
         "cor": macrotema_cor,
         "score": montar_score_macrotema(linha),
         "descricao": "",
            "descricao_paragrafos": [],
        },
        "score": montar_score_macrotema(linha),
        # Rótulo, fonte e legenda dos cards de Características Gerais vêm do
        # quarteto nm_/valor_/fonte_/unid_ de vw_indicadores, como os cards de
        # macrotema. Os fallbacks cobrem o município ausente da view.
        "metricas": [
            {
                "rotulo": primeiro_valor("nm_area_municipio", fallback="Área territorial"),
                # 2 casas, igual ao placeholder $area do texto narrativo.
                "valor": area,
                # unid_area_municipio é legenda ("Extensão territorial"), não
                # unidade: a view não diz km².
                "sufixo": "km²" if _tem_numero(area) else "",
                "fonte": primeiro_valor("fonte_area_municipio", fallback=""),
                "caption": primeiro_valor("unid_area_municipio", fallback=""),
                "icone": "area",
            },
            {
                "rotulo": primeiro_valor("nm_pop_residente", fallback="População"),
                "valor": numero_formatado("valor_pop_residente", "pop_total"),
                "sufixo": "",
                "fonte": primeiro_valor("fonte_pop_residente", fallback=""),
                "caption": primeiro_valor("unid_pop_residente", fallback=""),
                "icone": "populacao",
            },
        ],
    }
