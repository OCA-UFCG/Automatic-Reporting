import base64
import html as html_module
import logging
import re
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import quote

from config import BASE_DIR
from utils.maps import (
    buscar_mapa_estatico,
    gerar_mapa_regiao,
    render_mapa_geografico,
)
from utils.render.links import _url_is_safe, convert_links_to_html
from utils.render.placeholders import (
    interpretar_blocos_condicionais,
    substituir_placeholders,
)
from utils.render.sections import identificar_secao_macrotema


@dataclass
class _EstadoFiguras:
    """Numeração de figuras de UM render de relatório.

    Mora num ContextVar, e não em globais de módulo: o handler zera a numeração
    e depois faz `await` (Doc, SSR) antes de renderizar, então dois relatórios
    no mesmo processo se intercalavam e somavam no mesmo contador — Recife saía
    com as figuras 1, 7…11 e São Luís com 1, 12…16. Cada task do asyncio e cada
    thread de fundo tem o próprio contexto; to_thread herda o da geração.
    """

    contador: int = 1
    proxima_referencia_inline: int = 1
    # Um marcador de gráfico que não gerou imagem (ex.: município sem comércio
    # exterior) deixava a legenda seguinte órfã no relatório, e ainda consumindo
    # um número de figura. O marcador sinaliza aqui que a próxima legenda deve ser
    # descartada. É estado do render, e não local, porque
    # render_descricao_tema_html quebra o texto em parágrafos e chama
    # texto_para_html uma vez para cada um: marcador e legenda caem em chamadas
    # diferentes sempre que há linha em branco entre eles no Doc.
    suprimir_proxima_legenda: bool = False
    # Numeração adiada das menções "(Figura X)" dentro de um macrotema. Em passada
    # única a menção é numerada antes de sabermos se o gráfico dela vai existir;
    # então, durante render_descricao_tema_html, cada menção sai como sentinela e
    # cada legenda suprimida deixa uma marca, e _resolver_referencias_adiadas casa
    # as duas coisas no fim do tema (ver a docstring dela). Fora desse escopo
    # (características, fontes, referências) a numeração continua direta.
    referencias_adiadas: bool = False


_estado_figuras: ContextVar[_EstadoFiguras] = ContextVar("estado_figuras")


def _figuras() -> _EstadoFiguras:
    # Sem default no ContextVar de propósito: um objeto default seria o mesmo
    # para todo contexto que nunca chamou reset — o compartilhamento de antes.
    try:
        return _estado_figuras.get()
    except LookupError:
        estado = _EstadoFiguras()
        _estado_figuras.set(estado)
        return estado


logger = logging.getLogger(__name__)

_SENTINELA_REF = "FIGREF"
_SENTINELA_SUPRIMIDA = "FIGSUP"
_SEPARADOR_PARTES = "PARTE"
_EVENTO_FIGURA = re.compile(
    rf"{_SENTINELA_REF}|{_SENTINELA_SUPRIMIDA}"
    r'|<p class="figure-caption">Figura (\d+) –'
)
# As três formas em que o Doc cita figura (inventário dos 9 Docs, 2026-09-23).
# Numa menção órfã (gráfico suprimido, parágrafo mantido) sai a forma inteira:
# "texto (Figura X)." vira "texto.". Outra forma qualquer não é removida.
_FORMAS_MENCAO_ORFA = (
    f" ({_SENTINELA_REF})",
    f", conforme {_SENTINELA_REF}",
    f", {_SENTINELA_REF}",
)

_PONTUACAO_FINAL_FRASE = re.compile(r"[.!?…]+(?=[\"'”’)]*(?:\s|$))")
_TERMINA_EM_FRASE = re.compile(r"[.!?…]+[\"'”’)]*$")

# Abreviações comuns cujo "." não fecha frase (ex.: "Conforme o art. 5º..."):
# sem essa lista, um "." de abreviação no meio da linha conta como um fim de
# frase a mais e _eh_frase_unica trata a linha como "mais de uma frase" —
# desligando o merge em silêncio para uma redação que o editor não vê como
# diferente de qualquer outra.
_ABREVIACOES_COMUNS = frozenset({
    "art", "arts", "etc", "sr", "sra", "srs", "dr", "dra", "drs",
    "vs", "ex", "pag", "pág", "cf", "no",
})
_PALAVRA_ANTES_DO_PONTO = re.compile(r"(\w+)\.$")


def _eh_abreviacao(texto_ate_o_ponto: str) -> bool:
    match = _PALAVRA_ANTES_DO_PONTO.search(texto_ate_o_ponto)
    return bool(match) and match.group(1).casefold() in _ABREVIACOES_COMUNS


def _eh_frase_unica(texto: str) -> bool:
    """Uma linha termina em UMA frase completa (não em ':' ou sem pontuação).

    Sem essa exigência de terminar em pontuação de frase, uma linha de
    condicionante mal reconhecida por interpretar_blocos_condicionais (ex.:
    "Para quando ...:") também "passava" como frase única e era colada no
    parágrafo anterior, misturando instrução editorial com texto visível.
    """
    texto = texto.strip()
    if not _TERMINA_EM_FRASE.search(texto):
        return False
    terminacoes = [
        match
        for match in _PONTUACAO_FINAL_FRASE.finditer(texto)
        if not (match.group() == "." and _eh_abreviacao(texto[: match.end()]))
    ]
    return len(terminacoes) == 1


# 100%: o card ocupa a mancha (~666px no A4 do relatório). Os PNGs saem a 180
# dpi com 1080px+ de largura, então esticar não pixeliza.
_LARGURA_MAXIMA_GRAFICO_PADRAO = "100%"
_MARGEM_VERTICAL_GRAFICOS_PADRAO = "32px"
# Base menor de propósito: a legenda da figura (`.figure-caption`) logo abaixo
# já traz sua própria margin-top, então repetir a margem cheia aqui somava as
# duas e deixava ~43px de respiro entre o gráfico e a legenda — demais.
_MARGEM_INFERIOR_GRAFICOS = "8px"
_CONFIG_GRAFICOS = {
    # Card mais largo (10") pros rótulos de % não se sobreporem; na mancha
    # inteira o desenho ficaria exagerado, então tem teto próprio.
    "grafico_domicilio_por_tipo_esgosto": {
        "largura_maxima": "600px",
    },
    "grafico_composicao_cor_raca": {
        "margem_vertical": "12px",
    },
    "grafico_tecnologias_acesso_agua": {
        "largura_maxima": "560px",
        "margem_vertical": "16px",
    },
    "grafico_publico_etario": {
        "margem_vertical": "12px",
    },
    "grafico_cobertura_vacinal": {
        "margem_vertical": "12px",
    },
    "grafico_taxa_mortalidade": {
        "margem_vertical": "12px",
    },
    "grafico_de_estabelecimento": {
        "margem_vertical": "12px",
    },
}


def _html_figura_grafico(
    tipo: str, chart_file: str, largura_maxima: str, estilo_flex: str
) -> str:
    return (
        f'<figure style="text-align:center; margin:0;{estilo_flex}">'
        f'<img src="/output/{html_module.escape(chart_file)}" '
        f'alt="{html_module.escape(tipo)}" '
        f'style="width:100%; max-width:{largura_maxima}; object-fit:contain;">'
        "</figure>"
    )


def reset_figura_contador(com_mapa: bool = True) -> None:
    """Começa a numeração de figuras de um render de relatório.

    `contador` guarda o último número usado. No municipal ele nasce em 1 porque a
    Figura 1 é sempre o mapa de localização (render_mapa_marker), e a primeira
    legenda de gráfico sai como Figura 2. O relatório por estado não tem mapa e
    passa com_mapa=False, para a primeira legenda sair como Figura 1 (12/11/2026).

    Ex.: reset_figura_contador(com_mapa=False)
    """
    # Objeto novo, não zerar o atual: o atual pode ser o de outro render que
    # passou o contexto adiante (asyncio.run e to_thread copiam o contexto).
    ultima_figura = 1 if com_mapa else 0
    _estado_figuras.set(
        _EstadoFiguras(contador=ultima_figura, proxima_referencia_inline=ultima_figura)
    )


# Sem `(?i)` de propósito: o flag global tornaria `[A-Zx]` insensível a
# caixa e o padrão passaria a casar "figura a/e/o", corrompendo frases
# como "a figura a seguir". A caixa de "figura" é tratada à parte.
_REFERENCIA_FIGURA_INLINE = re.compile(r"\b[Ff]igura\s+\[?(?:[A-Zx]|&)\]?\b")

# O export .txt do Google Docs escreve o marcador conforme o estilo da lista:
# "* " na maioria dos Docs, mas "●" seguido de vários espaços depois que o
# Doc de Meio Ambiente recebeu um .docx colado (30/09/2026). O marcador precisa
# de espaço depois, para "-5%" ou uma frase com travessão não virarem item.
_ITEM_DE_LISTA = re.compile(r"[-*•●○◦■▪]\s+(?P<item>\S.*)")


def _substituir_referencia_figura_inline(linha: str) -> str:
    """Substitui menções inline como "(Figura X)" pelo número real da figura.

    O texto fonte referencia, no meio de um parágrafo, a figura que é
    legendada logo em seguida usando um placeholder (qualquer letra maiúscula
    isolada — ``X``, ``Y``, ``Z``… —, o ``x`` minúsculo ou ``&``, opcionalmente
    entre colchetes) em vez do número final — que só é conhecido em tempo de
    renderização. O regex exige um único caractere entre "figura" e o limite
    de palavra (não qualquer palavra curta) para não casar frases comuns como
    "a figura da variação". Aceita qualquer letra maiúscula isolada (o Doc usa
    X, Y, Z... quando há mais de uma figura pendente no texto) e o ``x``
    minúsculo (placeholder mais comum), mas não outras letras minúsculas: uma
    conjunção ou artigo de uma letra só (“e”, “a”, “o”) logo depois de
    "figura" formaria um falso positivo se qualquer minúscula fosse aceita.
    Menções que já trazem o número final, como "Figura 2", também não casam.

    Quando um parágrafo menciona mais de uma figura (ex.: "(Figura X)... e
    (Figura X)..."), cada ocorrência é contada separadamente e aponta para a
    figura seguinte na sequência, na ordem em que aparecem.
    """
    def _proxima_figura(_match: re.Match) -> str:
        estado = _figuras()
        if estado.referencias_adiadas:
            return _SENTINELA_REF
        estado.proxima_referencia_inline += 1
        return f"Figura {estado.proxima_referencia_inline}"

    return _REFERENCIA_FIGURA_INLINE.sub(_proxima_figura, linha)


def _resolver_referencias_adiadas(html: str, descricao: str = "") -> str:
    """Numera as menções adiadas de um macrotema, em ordem, com uma fila.

    - legenda N emitida: a menção pendente mais antiga vira "Figura N";
    - legenda suprimida (gráfico não gerado): a menção pendente mais antiga é
      removida com a forma que a envolve e registrada em log — melhor sumir do
      que apontar pra figura errada. A correção de fato é no Doc: o parágrafo
      não está condicionado ao mesmo dado que o gráfico;
    - legenda sem menção pendente: nada a fazer;
    - menção que sobra no fim do tema: próximo número livre (a mesma regra da
      passada única), então nunca fica pior que antes.
    """
    eventos = list(_EVENTO_FIGURA.finditer(html))
    if not any(e.group(0) == _SENTINELA_REF for e in eventos):
        return html.replace(_SENTINELA_SUPRIMIDA, "")

    destino: dict[int, str | None] = {}  # início da sentinela -> "Figura N" | None (órfã)
    pendentes: list[int] = []
    for evento in eventos:
        if evento.group(0) == _SENTINELA_REF:
            pendentes.append(evento.start())
        elif evento.group(0) == _SENTINELA_SUPRIMIDA:
            if pendentes:
                destino[pendentes.pop(0)] = None
        elif pendentes:
            destino[pendentes.pop(0)] = f"Figura {evento.group(1)}"
    for extra, inicio in enumerate(pendentes, start=1):
        destino[inicio] = f"Figura {_figuras().contador + extra}"

    saida: list[str] = []
    cursor = 0
    for inicio in sorted(destino):
        numero = destino[inicio]
        fim = inicio + len(_SENTINELA_REF)
        if numero is None:
            forma = next(
                (f for f in _FORMAS_MENCAO_ORFA
                 if html.startswith(f, inicio - f.index(_SENTINELA_REF))),
                None,
            )
            contexto_log = html[max(cursor, inicio - 80):inicio]
            if forma is not None:
                inicio_forma = inicio - forma.index(_SENTINELA_REF)
                saida.append(html[cursor:inicio_forma])
                cursor = inicio_forma + len(forma)
                logger.warning(
                    "Menção a figura de gráfico suprimido removida (%s): ...%s",
                    descricao, contexto_log,
                )
                continue
            numero = f"Figura {_figuras().contador + 1}"
            logger.warning(
                "Menção a figura de gráfico suprimido em forma desconhecida, mantida (%s): ...%s",
                descricao, contexto_log,
            )
        saida.append(html[cursor:inicio])
        saida.append(numero)
        cursor = fim
    saida.append(html[cursor:])
    return "".join(saida).replace(_SENTINELA_SUPRIMIDA, "")


def resolver_referencia_figura_do_mapa(texto: str) -> str:
    """Fixa em "Figura 1" a menção "(Figura X)" ao mapa dentro do resumo_cidade.

    Essa menção está na mesma frase que descreve o mapa de localização, cuja
    legenda é sempre "Figura 1" (ver render_mapa_marker). Se não for resolvida
    aqui, ela cai no contador genérico de _substituir_referencia_figura_inline
    e consome o número da próxima figura real do relatório, empurrando a
    numeração de todos os gráficos seguintes em uma casa.
    """
    return _REFERENCIA_FIGURA_INLINE.sub("Figura 1", texto, count=1)


__all__ = [
    "convert_links_to_html",
    "render_descricao_tema_html",
    "render_mapa_marker",
    "reset_figura_contador",
    "resolver_referencia_figura_do_mapa",
    "substituir_placeholders",
    "texto_para_html",
]


FALLBACK_DOC_TEXT = """deu erro.
"""


def _legenda_mapa_localizacao_html(legenda: str | None) -> str:
    if not legenda:
        return "Figura 1- Localização do município."
    legenda = re.sub(r"(?i)^figura\s+[^–-]*[–-]", "Figura 1 –", legenda.strip())
    return html_module.escape(legenda)


def render_mapa_marker(
    contexto: dict, safe_report: str | None = None, legenda: str | None = None
) -> str:
    legenda_html = _legenda_mapa_localizacao_html(legenda)
    mapa_estatico = buscar_mapa_estatico(
        contexto.get("nm_mun", ""), contexto.get("sigla_uf")
    )
    if mapa_estatico:
        cidade_segura = html_module.escape(str(contexto.get("nm_mun", "município")))
        return (
            '<figure class="map-block map-block--region">'
            f'<img class="region-map-image" src="/mapas/{quote(mapa_estatico)}" '
            f'alt="Mapa da região de {cidade_segura}">'
            f'<figcaption>{legenda_html}</figcaption>'
            '</figure>'
            '<!-- fonte: mapa_estatico -->'
        )

    mapa_file = gerar_mapa_regiao(contexto.get("nm_mun", ""), safe_report or "relatorio")
    if mapa_file:
        cidade_segura = html_module.escape(str(contexto.get("nm_mun", "município")))
        return (
            '<figure class="map-block map-block--region">'
            f'<img class="region-map-image" src="/output/{html_module.escape(mapa_file)}" '
            f'alt="Mapa da região de {cidade_segura}">'
            f'<figcaption>{legenda_html}</figcaption>'
            '</figure>'
            '<!-- fonte: gerado_localmente -->'
        )

    return render_mapa_geografico(contexto) + '\n<!-- fonte: svg_locator -->'


_SECOES_TITULO_ESPECIAL = {
    "síntese", "sintese",
    "conteúdos relacionados", "conteudos relacionados",
    "fontes", "referências", "referencias",
}
_SECOES_CAIXA_FONTES = {"fontes", "conteúdos relacionados", "conteudos relacionados"}
# Títulos que também valem quando aparecem soltos no meio de um bloco (sem
# "#!" e sem linha em branco antes). Fora os da caixa de fontes, que têm
# tratamento próprio e não podem virar um <h2> solto no meio do texto.
_TITULOS_SECAO_NA_LINHA = _SECOES_TITULO_ESPECIAL - _SECOES_CAIXA_FONTES

# Ex.: "[Painel: Terceira Idade](https://...)" ou "[Boletim: X](https://...)".
_BADGE_LINK = re.compile(
    r"(?i)^\[\s*(painel de dados|painel|narrativa de dados|boletim)\s*:\s*"
    r"([^\]]*?)\s*\]\((\S+)\)$"
)

_ROTULOS_BADGE = {
    "boletim": "Boletim",
    "narrativa de dados": "Narrativa de dados",
    "painel": "Painel",
    "painel de dados": "Painel de dados",
}

# Ex.: "demografia.“$nm_painel1” = https://...", a forma que os Docs usam nas
# seções "Fontes"/"Conteúdos relacionados".
_LINHA_FONTE = re.compile(
    r"(?i)^([a-z][\w-]*\.\s*.+?)\s*=\s*(https?://\S+|\[[^\]]*\]\(https?://[^\s)]+\))$"
)

# Fonte com o nome escrito à mão, sem `tema.$campo` (Doc de área de Demografia,
# 16/11/2026: os area_nm_* estão vazios, então o Doc traz "Perfil demográfico =
# url"). Só vale para link do portal: o tipo do badge sai da rota (_ROTULO_POR_URL),
# e um "IBGE = https://www.ibge.gov.br" continua frase comum.
_LINHA_FONTE_NOME_FIXO = re.compile(
    r"^(.+?)\s*=\s*(https://datanordeste\.sudene\.gov\.br/\S+)$"
)
# "Boletim: Terceira idade" — o tipo já vai em negrito no badge; sem tirar daqui,
# sairia "Boletim: Boletim: Terceira idade".
_TIPO_ANTES_DO_NOME = re.compile(r"(?i)^(?:painel de dados|painel|narrativa de dados|boletim)\s*:\s*")

# O tipo do conteúdo vive no nome do campo ($nm_boletim1, $nm_datastory2,
# $painel3), e não em nada que sobre depois de substituir_placeholders — daí
# rotular a linha antes da substituição, em _rotular_linhas_de_fonte.
_ROTULO_POR_CAMPO = (
    (re.compile(r"(?i)\$\s*(?:nm[_-]?)?boletim"), "Boletim"),
    (re.compile(r"(?i)\$\s*(?:nm[_-]?)?data[_-]?stor"), "Narrativa de dados"),
    (re.compile(r"(?i)\$\s*(?:nm[_-]?)?painel"), "Painel de dados"),
)

# A rota do portal tem prioridade: alguns Docs usam nm_datastory também
# para boletins. O nome do campo serve de fallback para outras URLs.
_ROTULO_POR_URL = (
    ("/boletim/", "Boletim"),
    ("/data-stories/", "Narrativa de dados"),
    ("/data-panel/", "Painel de dados"),
)


_LINK_DATA_NORDESTE = "https://datanordeste.sudene.gov.br"
_QR_CODES_DIR = BASE_DIR / "report" / "src" / "assets" / "qr_codes"
_QR_DATA_NORDESTE_PATH_PADRAO = BASE_DIR / "report" / "src" / "assets" / "qr-code-datanordeste.png"

# Um QR code por macrotema (aponta para o conteúdo do tema no portal); o
# arquivo já é a imagem do QR pronta, não é gerado a partir de um link daqui.
_QR_POR_MACROTEMA = {
    "demografia": _QR_CODES_DIR / "qr-demografia.jpg",
    "educacao": _QR_CODES_DIR / "qr-educacao.jpg",
    "saude": _QR_CODES_DIR / "qr-saude.jpg",
    "economia-renda": _QR_CODES_DIR / "qr-economia-renda.jpg",
    "hidraulica": _QR_CODES_DIR / "qr-hidraulica.jpg",
    "desenvolvimento-social": _QR_CODES_DIR / "qr-desenvolvimento-social.jpg",
    "meio-ambiente": _QR_CODES_DIR / "qr-meio-ambiente.jpg",
    "saneamento": _QR_CODES_DIR / "qr-saneamento.jpg",
}

# O link por trás do QR code (o href clicável), por macrotema — o shortlink
# genérico antigo (qr.codes/Bw7u3I) expirou, então cada tema aponta direto
# para a página do macrotema no portal.
_LINK_POR_MACROTEMA = {
    "demografia": "https://datanordeste.sudene.gov.br/macrothemes/demografia",
    "educacao": "https://datanordeste.sudene.gov.br/macrothemes/educacao",
    "saude": "https://datanordeste.sudene.gov.br/macrothemes/saude",
    "economia-renda": "https://datanordeste.sudene.gov.br/macrothemes/economia-e-renda",
    "hidraulica": "https://datanordeste.sudene.gov.br/macrothemes/seguranca-hidrica",
    "desenvolvimento-social": "https://datanordeste.sudene.gov.br/macrothemes/desenvolvimento-social",
    "meio-ambiente": "https://datanordeste.sudene.gov.br/macrothemes/meio-ambiente",
    "saneamento": "https://datanordeste.sudene.gov.br/macrothemes/infraestrutura-e-saneamento",
    "instrumentos-sudene": "https://datanordeste.sudene.gov.br/macrothemes/instrumentos-sudene",
}


def _carregar_qr(caminho) -> str:
    try:
        dados = caminho.read_bytes()
    except OSError:
        return ""
    mime = "image/jpeg" if caminho.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    return f"data:{mime};base64," + base64.b64encode(dados).decode("ascii")


# Carregado uma vez por processo: os arquivos não mudam em runtime.
_QR_DATA_NORDESTE_PADRAO = _carregar_qr(_QR_DATA_NORDESTE_PATH_PADRAO)
_QR_DATA_NORDESTE_POR_MACROTEMA = {
    slug: _carregar_qr(caminho) for slug, caminho in _QR_POR_MACROTEMA.items()
}


def _montar_fontes_box_intro_html(namespace: str) -> str:
    qr = _QR_DATA_NORDESTE_POR_MACROTEMA.get(namespace) or _QR_DATA_NORDESTE_PADRAO
    link = _LINK_POR_MACROTEMA.get(namespace, _LINK_DATA_NORDESTE)
    return (
        '<div class="fontes-box-intro">'
        '<div class="fontes-box-intro-text">'
        '<p class="fontes-box-intro-title">Continue explorando o tema</p>'
        '<p class="fontes-box-intro-body">Escaneie ou clique no QR code ao lado para '
        "conhecer mais conteúdos do Data Nordeste sobre este tema.</p>"
        "</div>"
        f'<a class="fontes-box-intro-qr" href="{html_module.escape(link)}" '
        'aria-label="Conheça mais conteúdos do Data Nordeste">'
        f'<img src="{qr}" alt="QR code do Data Nordeste" width="96" height="96">'
        "</a>"
        "</div>"
    )


def _normalizar_quebras_de_link(paragrafo: str) -> str:
    return re.sub(r"\]\s*\(", "](", paragrafo)


def _rotulo_da_fonte(campo: str, url: str) -> str:
    url_normalizada = url.casefold()
    for trecho, rotulo in _ROTULO_POR_URL:
        if trecho in url_normalizada:
            return rotulo
    for padrao, rotulo in _ROTULO_POR_CAMPO:
        if padrao.search(campo):
            return rotulo
    return "Narrativa de dados"


def _rotular_linhas_de_fonte(texto: str) -> str:
    """Reescreve "tema.“$nm_painel1” = https://..." como
    "[Painel de dados: tema.$nm_painel1](https://...)", a forma de badge que
    _renderizar_conteudo_caixa_fontes já entende. Tem que rodar antes de
    substituir_placeholders: é o nome do campo que diz se o conteúdo é boletim,
    narrativa de dados ou painel, e ele não sobrevive à substituição.
    """
    linhas = []
    for linha in texto.splitlines():
        linha_normalizada = linha.strip().replace("\\_", "_")
        if re.fullmatch(r"\*\*#!\s*(?:Fontes|Conteúdos relacionados|Conteudos relacionados)\*\*", linha_normalizada, re.IGNORECASE):
            linhas.append(linha_normalizada[2:-2])
            continue
        fonte = _LINHA_FONTE.match(linha_normalizada)
        if not fonte:
            linhas.append(_badge_de_fonte_com_nome_fixo(linha_normalizada) or linha)
            continue
        campo, url = fonte.group(1), fonte.group(2)
        link = re.fullmatch(r"\[[^\]]*\]\((https?://[^\s)]+)\)", url)
        if link:
            url = link.group(1)
        campo_limpo = campo.replace("“", "").replace("”", "").replace('"', "").strip()
        linhas.append(f"[{_rotulo_da_fonte(campo, url)}: {campo_limpo}]({url})")
    return "\n".join(linhas)


def _badge_de_fonte_com_nome_fixo(linha: str) -> str | None:
    """"Perfil demográfico = https://datanordeste…/data-panel/populacao" na forma
    de badge, ou None se a linha não é fonte do portal com nome fixo.

    Ex.: "Boletim: Terceira idade = https://datanordeste.sudene.gov.br/boletim/x"
    → "[Boletim: Terceira idade](https://datanordeste.sudene.gov.br/boletim/x)"
    """
    fonte = _LINHA_FONTE_NOME_FIXO.match(linha)
    if not fonte:
        return None
    nome, url = _TIPO_ANTES_DO_NOME.sub("", fonte.group(1)).strip(), fonte.group(2)
    return f"[{_rotulo_da_fonte('', url)}: {nome}]({url})"


def _renderizar_badge_fonte(rotulo: str, nome: str, url: str) -> str | None:
    if not _url_is_safe(url):
        return None
    rotulo_normalizado = _ROTULOS_BADGE.get(rotulo.casefold(), "Painel")
    nome_limpo = re.sub(r"\s+", " ", nome).strip().strip("\"'“”").strip()
    nome_normalizado = html_module.escape(nome_limpo)
    # Painel sai só com o nome: o texto da caixa já diz que é um painel de dados.
    prefixo = "" if rotulo_normalizado == "Painel de dados" else f"<strong>{rotulo_normalizado}:</strong> "
    return (
        f'<a class="fonte-badge" href="{html_module.escape(url)}">'
        f"{prefixo}{nome_normalizado}</a>"
    )


# INTENTIONAL: exceção à regra "link fora do Data Nordeste não vira badge"
# (test_fontes_nome_fixo). Vale só para a lista de instituições da caixa de
# Fontes, no formato "* Nome: https://...": a Sudene pediu o link do BNB no
# Doc do FNE clicável e cinza como os painéis (04/12/2026).
# Ex.: "* Banco do Nordeste do Brasil (BNB): https://www.bnb.gov.br/fne".
_INSTITUICAO_COM_LINK = re.compile(r"^[*\-•]\s+(.+?)\s*:\s*(https?://\S+)$")


def _renderizar_badge_instituicao(linha: str) -> str | None:
    """Badge cinza com o nome da instituição, ou None se a linha não é
    "* Nome: link" ou o link não é seguro.

    Ex.: "* Banco do Nordeste do Brasil (BNB): https://www.bnb.gov.br/fne"
    → '<a class="fonte-badge" href="https://www.bnb.gov.br/fne">Banco do Nordeste do Brasil (BNB)</a>'
    """
    instituicao = _INSTITUICAO_COM_LINK.match(linha)
    if not instituicao:
        return None
    nome, url = instituicao.groups()
    if not _url_is_safe(url):
        return None
    return (
        f'<a class="fonte-badge" href="{html_module.escape(url)}">'
        f"{html_module.escape(nome.strip())}</a>"
    )


def _renderizar_conteudo_caixa_fontes(
    paragrafo: str,
    contexto: dict,
    namespace: str,
    safe_report: str | None,
    graficos_por_placeholder: dict[str, str] | None,
) -> list[str]:
    paragrafo = _normalizar_quebras_de_link(paragrafo)
    fragmentos: list[str] = []
    buffer_texto: list[str] = []

    def descarregar_texto() -> None:
        if not buffer_texto:
            return
        html = texto_para_html(
            "\n".join(buffer_texto),
            contexto,
            namespace=namespace,
            graficos_por_placeholder=graficos_por_placeholder,
            safe_report=safe_report,
            classe_paragrafo="theme-detail-text",
            blocos_condicionais_ja_interpretados=True,
        )
        if html:
            fragmentos.append(html)
        buffer_texto.clear()

    for linha in paragrafo.splitlines():
        linha_limpa = linha.strip()
        if not linha_limpa:
            continue

        badge_link = _BADGE_LINK.match(linha_limpa)
        if badge_link:
            rotulo, nome, url = badge_link.groups()
            # Placeholder sem valor no contexto: a linha inteira sai da caixa,
            # em vez de imprimir "$nm_boletim1" cru como rótulo do link.
            if "$" not in nome:
                badge = _renderizar_badge_fonte(rotulo, nome, url)
                if badge:
                    descarregar_texto()
                    fragmentos.append(badge)
            continue

        badge_instituicao = _renderizar_badge_instituicao(linha_limpa)
        if badge_instituicao:
            descarregar_texto()
            fragmentos.append(badge_instituicao)
            continue

        buffer_texto.append(linha)

    descarregar_texto()
    return fragmentos


# A caixa sempre mostra "Fontes" antes de "Conteúdos relacionados",
# independentemente da ordem em que os cabeçalhos aparecem no Doc.
_ORDEM_SECOES_CAIXA = ("fontes", "relacionados")


def _chave_secao_caixa(titulo_casefold: str) -> str:
    if titulo_casefold in {"conteúdos relacionados", "conteudos relacionados"}:
        return "relacionados"
    return "fontes"


def _montar_caixa_fontes(
    secoes: dict[str, list[str]], incluir_intro: bool, namespace: str = ""
) -> str:
    if not secoes:
        return ""
    corpo = "".join(
        "".join(secoes[chave]) for chave in _ORDEM_SECOES_CAIXA if chave in secoes
    )
    intro = _montar_fontes_box_intro_html(namespace) if incluir_intro else ""
    # padding-top em ".fontes-box-wrap" (não margin em ".fontes-box"): margem
    # de quem começa uma página nova é descartada pelo WeasyPrint.
    return (
        '<div class="fontes-box-wrap"><div class="fontes-box">'
        + intro + corpo +
        "</div></div>"
    )


def _renderizar_secao_caixa_fontes(
    texto_da_secao: str,
    contexto: dict,
    namespace: str,
    safe_report: str | None,
    graficos_por_placeholder: dict[str, str] | None,
) -> str:
    """Monta a caixa a partir de um trecho já iniciado em "#!Fontes"/"#!Conteúdos
    relacionados". Usado quando esse conteúdo sobra para texto_para_html em vez
    de vir pelo fluxo por parágrafos de render_descricao_tema_html.
    """
    secoes: dict[str, list[str]] = {}
    secao_atual: list[str] | None = None

    for paragrafo in re.split(r"\n\s*\n", texto_da_secao):
        paragrafo = paragrafo.strip("\n\r")
        if not paragrafo:
            continue

        if paragrafo.startswith("#!"):
            titulo = paragrafo[2:].strip()
            secao_atual = secoes.setdefault(_chave_secao_caixa(titulo.casefold()), [])
            if titulo:
                secao_atual.append(
                    f'<h3 class="fontes-box-heading">{convert_links_to_html(titulo)}</h3>'
                )
            continue

        if secao_atual is None:
            secao_atual = secoes.setdefault("fontes", [])
        secao_atual.extend(
            _renderizar_conteudo_caixa_fontes(
                paragrafo, contexto, namespace, safe_report, graficos_por_placeholder
            )
        )

    return _montar_caixa_fontes(secoes, incluir_intro=True, namespace=namespace)


_CABECALHO_TITULO = re.compile(r"(?i)^#!\s*(.*)$")


def _dividir_em_segmentos_caixa_fontes(texto: str) -> list[tuple[bool, str]]:
    """Divide o texto em trechos dentro/fora de uma seção "Fontes"/"Conteúdos
    relacionados" (duas em sequência caem no mesmo trecho)."""
    segmentos: list[tuple[bool, str]] = []
    buffer: list[str] = []
    em_caixa = False

    def descarregar() -> None:
        if buffer:
            segmentos.append((em_caixa, "\n".join(buffer)))
            buffer.clear()

    for linha in texto.splitlines():
        cabecalho = _CABECALHO_TITULO.match(linha.strip())
        if cabecalho:
            novo_em_caixa = cabecalho.group(1).strip().casefold() in _SECOES_CAIXA_FONTES
            if novo_em_caixa != em_caixa:
                descarregar()
                em_caixa = novo_em_caixa
        buffer.append(linha)

    descarregar()
    return segmentos


def render_descricao_tema_html(
    descricao_tema: str,
    contexto: dict,
    namespace: str = "demografia",
    safe_report: str | None = None,
    graficos_por_placeholder: dict[str, str] | None = None,
) -> list[str]:
    # A flag de supressão é estado do render e sobrevive entre chamadas de
    # texto_para_html (necessário porque marcador e legenda caem em parágrafos
    # separados). Zeramos no início de cada macrotema para que uma flag deixada
    # True por um marcador órfão no fim do tema anterior não descarte, por
    # engano, a primeira legenda deste tema.
    estado = _figuras()
    estado.suprimir_proxima_legenda = False
    estado.referencias_adiadas = True
    try:
        partes = _render_descricao_tema_partes(
            descricao_tema, contexto, namespace, safe_report, graficos_por_placeholder
        )
    finally:
        estado.referencias_adiadas = False
    resolvido = _resolver_referencias_adiadas(
        _SEPARADOR_PARTES.join(partes),
        descricao=f"{namespace} / {contexto.get('nm_mun', '?')}",
    )
    resolvido = _unir_grafico_e_legenda(resolvido)
    # Depois do filtro de partes vazias: uma seção cujo único conteúdo era um
    # gráfico não gerado só fica vazia quando a marca da legenda suprimida sai.
    return _sem_titulos_vazios(
        [parte for parte in resolvido.split(_SEPARADOR_PARTES) if parte.strip()]
    )


# Bloco do gráfico (sem <div> aninhada: só <figure>s) seguido da legenda dele,
# ainda que em partes diferentes do tema.
_GRAFICO_SEGUIDO_DE_LEGENDA = re.compile(
    # `(?:(?!</div>).)*`, e não `.*?`: o lazy ainda estica por cima do primeiro
    # </div> até achar uma legenda mais à frente — um gráfico sem legenda
    # engoliria a prosa até o próximo gráfico num bloco inquebrável.
    r'(<div class="grafico-bloco"[^>]*>(?:(?!</div>).)*</div>)'
    rf"(?:\s|{_SEPARADOR_PARTES})*"
    r'(<p class="figure-caption">(?:(?!</p>).)*</p>)',
    re.DOTALL,
)


def _unir_grafico_e_legenda(html: str) -> str:
    """Põe gráfico e legenda num bloco só, que o PDF não quebra entre páginas.

    Gráfico e legenda vêm de parágrafos diferentes do Doc e viram partes
    separadas (cada uma num <div> próprio no ThemeDetail.jsx); `break-after:
    avoid` entre eles dependeria de como o WeasyPrint propaga a quebra por esses
    wrappers. Um bloco único com `break-inside: avoid` (.grafico-com-legenda,
    report/src/styles/content.css) é a garantia direta. Só o par é unido — prosa
    na mesma parte continua quebrando normalmente.
    """
    return _GRAFICO_SEGUIDO_DE_LEGENDA.sub(
        r'<div class="grafico-com-legenda">\1\2</div>', html
    )


_MARCADOR_GRAFICO_LINHA = re.compile(r"(?:%%|\*)\w+(?:\+\w+)*")
_LEGENDA_LINHA = re.compile(r"(?i)^figura\s+([A-Za-z])\s*[–-]")
# Namespaces em que o gráfico só sai se o texto renderizado o cita.
_NAMESPACES_GRAFICO_SO_COM_MENCAO = frozenset({"saude"})


def remover_graficos_sem_mencao(texto: str) -> str:
    """Tira marcador e legenda de gráfico que nenhuma linha do texto cita.

    Roda depois de interpretar_blocos_condicionais: o marcador sobrevive a
    qualquer condição (ele pertence à seção inteira), então, quando a condição
    escolhe um parágrafo sem "(Figura Z)", o gráfico aparecia sem citação. A
    legenda "Figura Z - ..." casa com a menção pela letra. Marcador sem legenda
    de uma letra fica como está, pois não há com o que casar.
    """
    linhas = texto.splitlines()
    remover: set[int] = set()

    for i, linha in enumerate(linhas):
        if not _MARCADOR_GRAFICO_LINHA.fullmatch(linha.strip()):
            continue
        j = i + 1
        while j < len(linhas) and not linhas[j].strip():
            j += 1
        legenda = _LEGENDA_LINHA.match(linhas[j].strip()) if j < len(linhas) else None
        if not legenda:
            continue
        mencao = re.compile(rf"(?i)\bfigura\s+\[?{legenda.group(1)}\]?\b")
        citado = any(
            mencao.search(outra)
            for k, outra in enumerate(linhas)
            if k != j and not _LEGENDA_LINHA.match(outra.strip())
        )
        if not citado:
            remover.update(range(i, j + 1))

    if not remover:
        return texto
    return "\n".join(l for k, l in enumerate(linhas) if k not in remover) + (
        "\n" if texto.endswith("\n") else ""
    )


_TITULOS_SINTESE = frozenset({"síntese", "sintese"})


def unir_paragrafos_da_sintese(texto: str) -> str:
    """Junta num parágrafo só a prosa que vem depois do título "Síntese".

    Roda depois de interpretar_blocos_condicionais. No Doc, cada versão
    condicional da Síntese fica separada por linha em branco, e mais de uma
    pode valer ao mesmo tempo — em Segurança Hídrica, a frase do acumulado
    (sol_predom_per > 0) e a da expansão (acrescimo_qtd > 0) saíam como dois
    parágrafos, e a Síntese é sempre um parágrafo (revisão editorial,
    06/10/2026). Vai até o próximo título, marcador "#!" ou de gráfico. Só cola
    prosa que fecha frase nos dois lados (mesma regra de
    _anexar_ao_ultimo_paragrafo): legenda, item de lista ou fragmento ficam
    como estão.
    """
    saida: list[str] = []
    na_sintese = False
    # Índice em `saida` da última linha de prosa da Síntese, onde a próxima
    # é colada; None quando não há onde colar.
    indice_prosa: int | None = None

    for linha in texto.splitlines():
        limpa = linha.strip()
        titulo = limpa[2:].strip() if limpa.startswith("#!") else limpa
        if (
            limpa.startswith("#!")
            or titulo.casefold() in _SECOES_TITULO_ESPECIAL
            or _MARCADOR_GRAFICO_LINHA.fullmatch(limpa)
        ):
            na_sintese = titulo.casefold() in _TITULOS_SINTESE
            indice_prosa = None
            saida.append(linha)
            continue

        if not na_sintese or not limpa:
            saida.append(linha)
            continue

        eh_prosa = (
            _TERMINA_EM_FRASE.search(limpa)
            and not _LEGENDA_LINHA.match(limpa)
            and not limpa.startswith(("-", "*", "•"))
        )
        if eh_prosa and indice_prosa is not None:
            del saida[indice_prosa + 1 :]
            saida[indice_prosa] = f"{saida[indice_prosa].rstrip()} {limpa}"
            continue

        saida.append(linha)
        indice_prosa = len(saida) - 1 if eh_prosa else None

    return "\n".join(saida) + ("\n" if texto.endswith("\n") else "")


def paragrafos_do_tema(descricao_tema: str, contexto: dict, namespace: str) -> list[str]:
    """Parágrafos da seção já interpretados (condições, gráficos sem menção, placeholders)."""
    descricao_tema = interpretar_blocos_condicionais(descricao_tema, contexto)
    if namespace in _NAMESPACES_GRAFICO_SO_COM_MENCAO:
        descricao_tema = remover_graficos_sem_mencao(descricao_tema)
    descricao_tema = unir_paragrafos_da_sintese(descricao_tema)
    descricao_tema = _rotular_linhas_de_fonte(descricao_tema)
    paragrafos = []
    for paragrafo in re.split(r"\n\s*\n", descricao_tema):
        paragrafo = paragrafo.strip("\n\r")
        if not paragrafo:
            continue
        paragrafos.append(substituir_placeholders(paragrafo, contexto, namespace))
    return paragrafos


class _HtmlParaTexto(HTMLParser):
    """Texto plano de uma parte do HTML do tema: um bloco por linha, item de lista
    com "- " e gráfico como "[gráfico: nome]" (o nome vem do alt da <img>)."""

    _FIM_DE_BLOCO = frozenset({"p", "h2", "h3", "li", "figure", "div", "br"})

    def __init__(self) -> None:
        super().__init__()
        self.pedacos: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.pedacos.append("\n- ")
        elif tag == "img":
            self.pedacos.append(f"[gráfico: {dict(attrs).get('alt', '')}]")
        elif tag == "br":
            self.pedacos.append("\n")

    def handle_endtag(self, tag):
        if tag in self._FIM_DE_BLOCO:
            self.pedacos.append("\n")

    def handle_data(self, data):
        self.pedacos.append(data)


def html_para_texto(html: str) -> str:
    leitor = _HtmlParaTexto()
    leitor.feed(html)
    linhas = (re.sub(r"[ \t]+", " ", linha).strip() for linha in "".join(leitor.pedacos).splitlines())
    return "\n".join(linha for linha in linhas if linha)


def html_do_tema(
    descricao_tema: str,
    contexto: dict,
    namespace: str,
    graficos: dict[str, str] | None = None,
    com_mapa: bool = True,
) -> list[str]:
    """O tema como sai no relatório, em HTML, uma parte por item (título, parágrafo,
    lista, gráfico). É o laboratório quem usa: o painel de texto pronto mostra o HTML,
    e a conferência converte em texto (texto_final_do_tema).

    `graficos` é {placeholder: arquivo} dos gráficos gerados de verdade para o
    município (generation.gerar_graficos_do_tema): gráfico sem dado não está nele e
    some junto com a menção "(Figura X)", como no relatório.

    ponytail: sem `graficos`, supõe que todo gráfico citado no texto é gerado. É o
    caminho da conferência dos 2.074 municípios, em que gerar os gráficos de todos
    custaria demais; ali a menção ao gráfico sem dado fica e a numeração pode diferir.

    `descricao_tema` tem que ser a que separar_secoes_do_tema devolve: é ela que
    insere os marcadores de gráfico (GRAFICOS_AUTO_MARCADOR); o texto cru do Doc
    sai sem gráficos e com outra numeração.

    Roda num contexto copiado com a numeração zerada, como num relatório de um
    tema só, para não mexer na numeração de um relatório em andamento. `com_mapa`
    vai para reset_figura_contador: estado e área não têm mapa e começam na Figura 1.
    """
    if graficos is None:
        graficos = {
            nome: f"{nome}.png"
            for linha in descricao_tema.splitlines()
            if _MARCADOR_GRAFICO_LINHA.fullmatch(linha.strip())
            for nome in linha.strip().lstrip("%*").split("+")
        }

    def renderizar() -> list[str]:
        reset_figura_contador(com_mapa=com_mapa)
        return render_descricao_tema_html(
            descricao_tema, contexto, namespace, graficos_por_placeholder=graficos
        )

    return copy_context().run(renderizar)


def texto_final_do_tema(
    descricao_tema: str, contexto: dict, namespace: str, graficos: dict[str, str] | None = None
) -> list[str]:
    """O texto do tema como sai no relatório, em texto plano: o html_do_tema
    convertido. Passa pelo mesmo render_descricao_tema_html do relatório, e não por
    paragrafos_do_tema: título órfão, numeração e supressão de "Figura X" e
    marcadores só se resolvem no HTML (review do #234, achado 2)."""
    return [texto for texto in map(html_para_texto, html_do_tema(descricao_tema, contexto, namespace, graficos)) if texto]


def _render_descricao_tema_partes(
    descricao_tema: str,
    contexto: dict,
    namespace: str,
    safe_report: str | None,
    graficos_por_placeholder: dict[str, str] | None,
) -> list[str]:
    partes = []
    intro_ja_inserida = False
    secoes_caixa: dict[str, list[str]] | None = None
    secao_atual: list[str] | None = None

    def abrir_secao_caixa(titulo: str) -> None:
        nonlocal secoes_caixa, secao_atual
        if secoes_caixa is None:
            secoes_caixa = {}
        secao_atual = secoes_caixa.setdefault(_chave_secao_caixa(titulo.casefold()), [])
        secao_atual.append(f'<h3 class="fontes-box-heading">{convert_links_to_html(titulo)}</h3>')

    def fechar_caixa_fontes() -> None:
        nonlocal secoes_caixa, secao_atual, intro_ja_inserida
        if secoes_caixa:
            partes.append(
                _montar_caixa_fontes(
                    secoes_caixa, incluir_intro=not intro_ja_inserida, namespace=namespace
                )
            )
            intro_ja_inserida = True
        secoes_caixa = None
        secao_atual = None

    for paragrafo in paragrafos_do_tema(descricao_tema, contexto, namespace):
        if paragrafo.startswith("#!"):
            titulo = paragrafo[2:].strip()
            if titulo.casefold() in _SECOES_CAIXA_FONTES:
                abrir_secao_caixa(titulo)
            else:
                fechar_caixa_fontes()
                if titulo:
                    partes.append(
                        f'<h2 class="theme-detail-heading">{convert_links_to_html(titulo)}</h2>'
                    )
            continue

        if paragrafo.casefold() in _SECOES_TITULO_ESPECIAL:
            if paragrafo.casefold() in _SECOES_CAIXA_FONTES:
                abrir_secao_caixa(paragrafo)
            else:
                fechar_caixa_fontes()
                partes.append(
                    f'<h2 class="theme-detail-heading">{convert_links_to_html(paragrafo)}</h2>'
                )
            continue

        if secao_atual is not None:
            secao_atual.extend(
                _renderizar_conteudo_caixa_fontes(
                    paragrafo, contexto, namespace, safe_report, graficos_por_placeholder
                )
            )
            continue

        html = texto_para_html(
            paragrafo,
            contexto,
            namespace=namespace,
            graficos_por_placeholder=graficos_por_placeholder,
            safe_report=safe_report,
            classe_paragrafo="theme-detail-text",
            blocos_condicionais_ja_interpretados=True,
        )
        if html:
            partes.append(html)

    fechar_caixa_fontes()
    return partes


_PARTE_SO_TITULO = re.compile(r'<h2 class="theme-detail-heading">(?:(?!</h2>).)*</h2>', re.DOTALL)


def _sem_titulos_vazios(partes: list[str]) -> list[str]:
    """Tira o título de seção que não tem conteúdo até a caixa de Fontes ou o fim
    do tema. Quando nenhuma versão condicional de uma seção vale (ex.: a Síntese
    de Meio Ambiente em Fernando de Noronha, sem dado de aridez), sobrava o título
    sozinho (revisão editorial de Meio Ambiente, 25/09/2026).

    Título seguido de outro título fica: pode ser título pai de um subtítulo, e
    os dois saem com o mesmo <h2>. Só vale para título que é uma parte inteira;
    título solto no meio de um parágrafo (ver _TITULOS_SECAO_NA_LINHA) tem
    conteúdo em volta."""
    mantidas: list[str] = []
    for parte in reversed(partes):
        seguinte = mantidas[-1] if mantidas else None
        encerra_secao = seguinte is None or seguinte.startswith('<div class="fontes-box-wrap">')
        if encerra_secao and _PARTE_SO_TITULO.fullmatch(parte.strip()):
            continue
        mantidas.append(parte)
    return mantidas[::-1]


def texto_para_html(
    texto: str,
    contexto: dict,
    namespace: str = "demografia",
    graficos_por_placeholder: dict[str, str] | None = None,
    componentes_html: dict[str, str] | None = None,
    safe_report: str | None = None,
    classe_paragrafo: str = "",
    blocos_condicionais_ja_interpretados: bool = False,
) -> str:

    graficos_por_placeholder = graficos_por_placeholder or {}
    componentes_html = componentes_html or {}

    if not blocos_condicionais_ja_interpretados:
        texto = interpretar_blocos_condicionais(texto, contexto)
    # Idempotente: a linha já reescrita por render_descricao_tema_html deixa de
    # casar com _LINHA_FONTE (passa a começar com "[").
    texto = _rotular_linhas_de_fonte(texto)
    texto_renderizado = substituir_placeholders(texto, contexto, namespace)

    # Seções "#!Fontes"/"#!Conteúdos relacionados" (quando sobram aqui em vez
    # de já virem isoladas por render_descricao_tema_html) são renderizadas à
    # parte, como uma caixa única, e substituídas por um marcador de linha
    # que o loop abaixo simplesmente devolve no lugar.
    caixas_por_marcador: dict[str, str] = {}
    trechos_texto: list[str] = []
    for indice, (em_caixa, texto_segmento) in enumerate(
        _dividir_em_segmentos_caixa_fontes(texto_renderizado)
    ):
        if not em_caixa:
            trechos_texto.append(texto_segmento)
            continue
        caixa_html = _renderizar_secao_caixa_fontes(
            texto_segmento, contexto, namespace, safe_report, graficos_por_placeholder
        )
        if caixa_html:
            marcador = f"\x00FONTES_BOX_{indice}\x00"
            caixas_por_marcador[marcador] = caixa_html
            trechos_texto.append(marcador)
    texto_renderizado = "\n".join(trechos_texto)

    linhas = [linha.rstrip() for linha in texto_renderizado.splitlines()]

    html_lines = []

    em_lista = False
    em_metadado_docs = False
    metadado_visivel: list[str] | None = None

    # Uma quebra de linha "solta" (Shift+Enter no Doc, sem linha em branco
    # antes) que deixa só uma frase na linha seguinte não deve virar um <p>
    # próprio — fica visualmente como um parágrafo quebrado ao meio. Rastreia
    # se o último <p> emitido foi um parágrafo comum (não título/lista/legenda
    # de figura) e o texto-fonte que ele contém, os únicos casos em que faz
    # sentido colar a frase nele. `ultimo_foi_paragrafo_plano` só é True logo
    # após esse mesmo bloco rodar, então ela já garante que a linha anterior
    # não era vazia nem pertencia a outro tipo de linha — sem precisar de uma
    # flag extra pra isso.
    ultimo_foi_paragrafo_plano = False
    ultimo_texto_paragrafo_plano = ""

    estado = _figuras()

    for linha in linhas:

        linha_sem_bom = linha.lstrip("\ufeff")
        sem_tabs = linha_sem_bom.lstrip("\t")
        n_tabs = len(linha_sem_bom) - len(sem_tabs)
        sem_espacos = sem_tabs.lstrip(" ")
        n_espacos = len(sem_tabs) - len(sem_espacos)
        nivel_indentacao = n_tabs + n_espacos // 4
        linha_limpa = linha_sem_bom.strip()

        veio_de_paragrafo_plano = ultimo_foi_paragrafo_plano
        ultimo_foi_paragrafo_plano = False

        if linha_limpa in caixas_por_marcador:
            if em_lista:
                html_lines.append("</ul>")
                em_lista = False
            html_lines.append(caixas_por_marcador[linha_limpa])
            continue

        if metadado_visivel is not None:
            terminou = "@@" in linha_limpa
            conteudo = linha_limpa.split("@@", 1)[0].strip()
            if conteudo:
                metadado_visivel.append(conteudo)
            if terminou:
                texto_metadado = " ".join(metadado_visivel).strip().strip('"“”')
                if texto_metadado:
                    html_lines.append(f"<p>{convert_links_to_html(texto_metadado)}</p>")
                metadado_visivel = None
            continue

        if em_metadado_docs:
            if "@@" in linha_limpa:
                em_metadado_docs = False
            continue

        metadado_match = re.match(r"^([A-Za-z_][\w]*)\s*=", linha_limpa)
        if metadado_match:
            marcador_metadado = metadado_match.group(1).lower()
            if marcador_metadado in {"referencia", "hyperlink"}:
                valor = linha_limpa.split("=", 1)[1].strip()
                terminou = "@@" in valor
                valor = valor.split("@@", 1)[0].strip()
                metadado_visivel = [valor] if valor else []
                if terminou:
                    texto_metadado = " ".join(metadado_visivel).strip().strip('"“”')
                    if texto_metadado:
                        html_lines.append(f"<p>{convert_links_to_html(texto_metadado)}</p>")
                    metadado_visivel = None
                continue
            if "@@" not in linha_limpa and marcador_metadado != "descricao_tema":
                em_metadado_docs = True
            continue

        # LINHA VAZIA
        if not linha_limpa:
            if em_lista:
                html_lines.append("</ul>")
                em_lista = False

            continue

        # GRÁFICOS
        marcador_grafico = re.fullmatch(
            r"(?:%%|\*)(\w+(?:\+\w+)*)",
            linha_limpa,
        )

        if marcador_grafico:

            if em_lista:
                html_lines.append("</ul>")
                em_lista = False

            tipos = [
                tipo.strip()
                for tipo in marcador_grafico.group(1).split("+")
            ]

            desenhaveis = [
                (
                    tipo,
                    graficos_por_placeholder[tipo],
                    _CONFIG_GRAFICOS.get(tipo, {}).get(
                        "largura_maxima", _LARGURA_MAXIMA_GRAFICO_PADRAO
                    ),
                )
                for tipo in tipos
                if graficos_por_placeholder.get(tipo)
            ]

            # Gráfico sozinho não vira item flex (PR #128): o WeasyPrint não
            # resolve `width:100%` sob `flex-basis:auto` e a imagem colapsa no
            # `min-width` no PDF. Com duas ou mais, `flex:1` (base 0) funciona.
            estilo_flex = "" if len(desenhaveis) == 1 else " flex:1; min-width:280px;"
            figuras = [
                _html_figura_grafico(tipo, chart_file, largura_maxima, estilo_flex)
                for tipo, chart_file, largura_maxima in desenhaveis
            ]

            if figuras:

                # `.get`: uma entrada de _CONFIG_GRAFICOS pode configurar só
                # a largura e herdar a margem padrão — indexar direto quebrava
                # a renderização inteira com KeyError nesse caso.
                margem_vertical = next(
                    (
                        _CONFIG_GRAFICOS[tipo]["margem_vertical"]
                        for tipo in tipos
                        if _CONFIG_GRAFICOS.get(tipo, {}).get("margem_vertical")
                    ),
                    _MARGEM_VERTICAL_GRAFICOS_PADRAO,
                )
                if len(figuras) == 1:
                    envoltorio = (
                        '<div class="grafico-bloco" style="text-align:center; '
                        f"margin:{margem_vertical} 0 {_MARGEM_INFERIOR_GRAFICOS};\">"
                    )
                else:
                    envoltorio = (
                        '<div class="grafico-bloco" style="display:flex; gap:24px; justify-content:center; '
                        "align-items:flex-start; "
                        f"margin:{margem_vertical} 0 {_MARGEM_INFERIOR_GRAFICOS}; "
                        'flex-wrap:wrap;">'
                    )
                html_lines.append(envoltorio + "".join(figuras) + "</div>")

            estado.suprimir_proxima_legenda = not figuras

            continue

        # TÍTULO PRINCIPAL
        if linha_limpa.startswith("#!"):

            if em_lista:
                html_lines.append("</ul>")
                em_lista = False

            estado.suprimir_proxima_legenda = False
            titulo = linha_limpa[2:].strip()

            if titulo:
                html_lines.append(
                    f"<h1>{html_module.escape(titulo)}</h1>"
                )

            continue

        # LISTAS
        item_de_lista = _ITEM_DE_LISTA.fullmatch(linha_limpa)
        if item_de_lista:

            estado.suprimir_proxima_legenda = False

            if not em_lista:
                html_lines.append("<ul>")
                em_lista = True

            item = convert_links_to_html(
                _substituir_referencia_figura_inline(item_de_lista.group("item"))
            )

            html_lines.append(f"<li>{item}</li>")

            continue

        if em_lista:
            html_lines.append("</ul>")
            em_lista = False

        # SEÇÕES
        secao_macrotema = identificar_secao_macrotema(
            linha_limpa,
            namespace,
        )

        if secao_macrotema:
            continue

        elif (
            re.match(r"^\d+\.\s+", linha_limpa)
            or linha_limpa.lower()
            in {"apresentação", "demografia"}
        ):

            estado.suprimir_proxima_legenda = False
            html_lines.append(
                f"<h2>{html_module.escape(linha_limpa)}</h2>"
            )

        elif re.match(
            r"^figura\s+(?:[&a-z]|\d+)\s*[–-]",
            linha_limpa,
            flags=re.IGNORECASE,
        ):

            # Toda legenda (emitida ou suprimida) ressincroniza o contador das
            # menções inline "(Figura X)" com o das legendas: a próxima menção
            # aponta sempre pra próxima legenda que de fato sair. Antes os dois
            # andavam soltos — legenda sem menção no texto (ex.: "Dinâmica
            # populacional") ou gráfico suprimido sem menção (ex.: importações
            # numa cidade sem comércio exterior, onde o `-= 1` do #163
            # descontava uma reserva que nem existia) deslocavam todas as menções
            # seguintes do relatório. Limite conhecido: menção a um gráfico que
            # foi suprimido (parágrafo mantido) aponta pra figura seguinte.

            # O gráfico desta legenda não existe para este município: descarta
            # a legenda sem consumir número, para a numeração seguir contínua.
            if estado.suprimir_proxima_legenda:
                estado.suprimir_proxima_legenda = False
                estado.proxima_referencia_inline = estado.contador
                if estado.referencias_adiadas:
                    html_lines.append(_SENTINELA_SUPRIMIDA)
                continue

            estado.contador += 1
            estado.proxima_referencia_inline = estado.contador

            legenda = re.sub(
                r"\[[A-Za-z0-9]{1,3}\]",
                "",
                linha_limpa,
            ).replace("&", "")

            legenda = re.sub(
                r"^figura\s+[^–-]*[–-]",
                f"Figura {estado.contador} –",
                legenda,
                flags=re.IGNORECASE,
            )

            html_lines.append(
                f'<p class="figure-caption">'
                f"{html_module.escape(legenda.strip())}"
                f"</p>"
            )

        elif linha_limpa.casefold() in _TITULOS_SECAO_NA_LINHA:
            # Título de seção escrito no Doc sem o marcador "#!" e sem linha
            # em branco antes — aí ele chega colado no parágrafo anterior e
            # escapa da checagem por bloco em render_descricao_tema_html,
            # saindo como texto corrido. Ex.: o "Síntese" do Doc de
            # Infraestrutura e Saneamento, que precisa ficar verde como
            # "Apresentação" e "Características Gerais".
            estado.suprimir_proxima_legenda = False
            html_lines.append(
                f'<h2 class="theme-detail-heading">'
                f"{html_module.escape(linha_limpa)}"
                f"</h2>"
            )

        else:

            estado.suprimir_proxima_legenda = False

            linha_limpa = re.sub(
                r"\[[A-Za-z0-9]{1,3}\]",
                "",
                linha_limpa,
            )
            linha_limpa = _substituir_referencia_figura_inline(linha_limpa)

            texto_html = convert_links_to_html(linha_limpa)

            # Frase órfã: linha colada na anterior no Doc (sem linha em
            # branco entre elas) e que sozinha não passa de uma frase. Em vez
            # de virar um <p> isolado, ela continua o parágrafo anterior — mas
            # só quando os dois lados realmente parecem prosa contínua: nem a
            # linha de entrada nem o parágrafo que já estava lá podem ser um
            # fragmento sem pontuação de frase (ex.: uma linha de condicionante
            # "Para quando ...:" que escapou de interpretar_blocos_condicionais
            # não deve ser colada em nada, nos dois sentidos), e uma indentação
            # explícita na linha de entrada é sinal editorial (ver
            # utils/external/docs.py:_remover_separador_apos_marcador), não
            # continuação solta.
            pode_mesclar = (
                veio_de_paragrafo_plano
                and nivel_indentacao == 0
                and _eh_frase_unica(linha_limpa)
                and _TERMINA_EM_FRASE.search(ultimo_texto_paragrafo_plano)
            )

            if pode_mesclar:
                html_lines[-1] = (
                    html_lines[-1][: -len("</p>")] + " " + texto_html + "</p>"
                )
                ultimo_texto_paragrafo_plano = (
                    f"{ultimo_texto_paragrafo_plano} {linha_limpa}"
                )
            else:
                classe = f' class="{classe_paragrafo}"' if classe_paragrafo else ""

                estilo = (
                    f' style="text-indent: {round(nivel_indentacao * 32, 2)}px;"'
                    if nivel_indentacao
                    else ""
                )

                html_lines.append(
                    f"<p{classe}{estilo}>"
                    f"{texto_html}"
                    f"</p>"
                )
                ultimo_texto_paragrafo_plano = linha_limpa

            ultimo_foi_paragrafo_plano = True

    if em_lista:
        html_lines.append("</ul>")

    return "\n".join(html_lines)
