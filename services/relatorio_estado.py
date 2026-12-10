"""Relatório de uma unidade além do município (estado ou área de interesse): o mesmo produto do
relatório municipal, com a linha da unidade na matview do tema e o Doc do tema na
unidade.

Uma unidade nova entra em UNIDADES_DO_RELATORIO com o jeito de achar o nome e a linha
dela, sem um handler novo (assim entrou a área de interesse, em 12/11/2026).

Pedido de 05/11/2026: a busca do portal (data-nordeste-frontend) passa a achar os 9
estados do Nordeste ao lado dos municípios. Um handler à parte, e não um `unidade`
costurado em gerar_relatorio_handler, para não arriscar o relatório municipal: o
estado divide com ele só o gate de cache, a fila de geração, o SSR e o PDF
(responder_sem_gerar e gravar_relatorio em services/generation.py).

Gráficos desde 12/11/2026: GRAFICOS_ESTADO_POR_TEMA (services/graficos_estado.py)
alimenta as funções de plotting/ com a linha da matview. Tema sem entrada lá sai sem
gráficos, e a menção "(Figura X)" do Doc some como num gráfico sem dado.

Primeira página do estado desde 13/11/2026 (Apresentação, cards de área e população,
Características Gerais): Doc próprio, services/primeira_pagina_estado.py.

Mapa de localização desde 17/11/2026, primeiro só no modo congelado (beta). Desde
10/12/2026 vem do repositório, com ou sem modo congelado: um PNG por unidade em
config.MAPAS_UNIDADE_DIR (mapa_da_unidade). Os mapas municipais vêm de outro lugar
(MAPAS_DIR, volume da VM).

Os cards do tema ("Panorama de indicadores") vêm do próprio Doc estadual desde
11/11/2026: pares rótulo / `$campo` resolvidos contra a linha da matview
(montar_indicadores_do_doc em utils/cover.py).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from fastapi.responses import HTMLResponse

import config
from config import OUTPUT_DIR
from services import relatorio_congelado
from services.cache import (
    adquirir_geracao,
    invalidar_query_cache_se_dados_mudaram,
    liberar_geracao,
)
from services.generation import (
    SecoesTema,
    gravar_relatorio,
    html_das_referencias,
    montar_safe_report,
    paragrafos_com_valores,
    responder_sem_gerar,
    separar_secoes_do_tema,
)
from services.graficos_area import gerar_graficos_da_area
from services.graficos_estado import gerar_graficos_do_estado
from services.macrotemas import (
    docs_url,
    get_macrotema,
    get_macrotema_slugs_para_relatorio,
)
from services.primeira_pagina_estado import primeira_pagina_da_unidade
from utils.cover import montar_capa_relatorio, montar_indicadores_do_doc
from utils.data.areas import resolver_area
from utils.data.estados import resolver_estado
from utils.data.macrotemas import TODOS_MACROTEMAS_ORDEM
from utils.external.docs import carregar_texto_do_docs, extrair_panorama_indicadores
from utils.queries.area import buscar_contexto_area
from utils.queries.estado import buscar_contexto_estado
from utils.render.placeholders import (
    isolar_paragrafo_de_cada_condicao,
    substituir_placeholders,
)
from utils.render.renderer import (
    render_descricao_tema_html,
    reset_figura_contador,
    texto_para_html,
)
from utils.ssr import render_react_ssr

logger = logging.getLogger(__name__)

# Os blocos do Doc do primeiro tema que o relatório municipal leva para a capa
# (generation.py, `eh_primeiro`). No Doc estadual, `resumo_cidade` é o resumo do estado:
# o nome do bloco é o do template, compartilhado com o Doc municipal.
_BLOCOS_DA_CAPA = ("relatorio_geral", "resumo_cidade", "diagnostico_cidade")


@dataclass(frozen=True)
class UnidadeDoRelatorio:
    """O que muda de uma unidade para outra; o resto do handler é comum.

    `nao_encontrado` é a mensagem do 404, com `{}` no lugar do nome. `buscar` recebe (slug, nome canônico) e devolve a linha da matview do tema, ou
    None. `coluna_sigla` é a coluna que vai ao lado do nome no título da capa
    ("Paraíba - PB"); None quando a unidade não tem sigla.
    """

    nao_encontrado: str
    resolver: Callable[[str], str | None]
    buscar: Callable[[str, str], dict | None]
    coluna_sigla: str | None


UNIDADES_DO_RELATORIO: dict[str, UnidadeDoRelatorio] = {
    # `buscar` chama buscar_contexto_estado pelo nome do módulo na hora, e não guarda a
    # função: os testes trocam essa costura com monkeypatch. O mesmo vale para a área.
    "estado": UnidadeDoRelatorio(
        nao_encontrado="Estado '{}' não encontrado.",
        resolver=resolver_estado,
        buscar=lambda slug, nome: buscar_contexto_estado(slug, nome),
        coluna_sigla="uf_sigla_uf",
    ),
    # Área de interesse (12/11/2026): sem sigla; o título da capa é só o nome.
    "area": UnidadeDoRelatorio(
        nao_encontrado="Área de interesse '{}' não encontrada.",
        resolver=resolver_area,
        buscar=lambda slug, nome: buscar_contexto_area(slug, nome),
        coluna_sigla=None,
    ),
}


@dataclass(frozen=True)
class TemaDoEstado:
    """Um tema pronto para o SSR: o item de `cover.macrotemas`, o contexto que
    resolveu os placeholders e o Doc fatiado (a capa e as Referências leem dele)."""

    item: dict[str, object]
    contexto: dict
    secoes: SecoesTema


def mapa_da_unidade(unidade: str, nome: str) -> str | None:
    """O mapa de localização da unidade copiado para OUTPUT_DIR (`mapa_<sufixo>.png`), ou
    None se não há PNG: aí o relatório sai sem mapa, como antes de 17/11/2026.

    Ex.: mapa_da_unidade("estado", "Paraíba") == "mapa_estado_para_ba.png"
    """
    png = config.MAPAS_UNIDADE_DIR / unidade / f"{relatorio_congelado.nome_de_arquivo(nome)}.png"
    if not png.is_file():
        return None
    destino = f"mapa_{nome_de_arquivo_da_unidade(unidade, nome)}.png"
    return relatorio_congelado.copiar_atomico(png, OUTPUT_DIR, destino)


def nome_da_unidade_ou_404(unidade: str, nome: str) -> str:
    """Nome canônico da unidade pedida, ou 404 com o nome recebido."""
    config = UNIDADES_DO_RELATORIO[unidade]
    nome_canonico = config.resolver(nome)
    if nome_canonico is None:
        raise HTTPException(status_code=404, detail=config.nao_encontrado.format(nome))
    return nome_canonico


def slugs_em_ordem_ou_400(macrotema: str) -> list[str]:
    """Os temas pedidos na ordem canônica do relatório (a mesma de
    gerar_relatorio_handler, que é o que torna a chave de cache verdadeira)."""
    try:
        slugs = get_macrotema_slugs_para_relatorio(macrotema)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    return sorted(slugs, key=TODOS_MACROTEMAS_ORDEM.index)


async def gerar_relatorio_estado_handler(
    estado: str, macrotema: str = "demografia", aguardar: bool = True
) -> HTMLResponse:
    """Relatório do estado. Ex.: `await gerar_relatorio_estado_handler("Paraíba", "demografia,saude")`"""
    return await gerar_relatorio_unidade_handler("estado", estado, macrotema, aguardar)


async def gerar_relatorio_unidade_handler(
    unidade: str,
    nome: str,
    macrotema: str = "demografia",
    aguardar: bool = True,
    _sentinela_ja_adquirida: bool = False,
) -> HTMLResponse:
    """Relatório da unidade nos temas pedidos, com o mesmo contrato HTTP do municipal
    (cache, 202 com aguardar=False, headers do artefato).

    Ex.: `await gerar_relatorio_unidade_handler("estado", "Paraíba", "demografia,saude")`
    """
    invalidar_query_cache_se_dados_mudaram()
    nome_canonico = nome_da_unidade_ou_404(unidade, nome)
    slugs = slugs_em_ordem_ou_400(macrotema)
    _, safe_report = montar_safe_report(nome_canonico, macrotema, slugs)
    resposta_sem_gerar = responder_sem_gerar(
        safe_report,
        aguardar,
        lambda: gerar_relatorio_unidade_handler(
            unidade, nome_canonico, macrotema, aguardar=True, _sentinela_ja_adquirida=True
        ),
    )
    if resposta_sem_gerar is not None:
        return resposta_sem_gerar

    dono_da_sentinela = False if _sentinela_ja_adquirida else adquirir_geracao(safe_report)
    try:
        return await _gerar(unidade, nome_canonico, slugs, safe_report)
    finally:
        if dono_da_sentinela:
            liberar_geracao(safe_report)


async def _gerar(unidade: str, nome: str, slugs: list[str], safe_report: str) -> HTMLResponse:
    # Escopo de render, como no municipal: o contador de figuras vive num ContextVar.
    # Com mapa, ele é a Figura 1; sem mapa, a Figura 1 é o primeiro gráfico do Doc.
    mapa = mapa_da_unidade(unidade, nome)
    reset_figura_contador(com_mapa=mapa is not None)
    # Fuso fixo: o container roda em UTC (ver gerar_relatorio_handler).
    gerado_em = datetime.now(ZoneInfo("America/Fortaleza"))
    temas = [
        tema
        for slug in slugs
        if (tema := await tema_da_unidade(unidade, slug, nome, gerado_em, safe_report)) is not None
    ]
    # Sem nenhum tema, o PDF sairia só com a capa e ficaria no cache pelo TTL. Melhor
    # um erro honesto: quase sempre é o banco fora do ar ou um Doc não configurado.
    if not temas:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Sem dados de '{nome}' para '{','.join(slugs)}': esperava "
                + (
                    "o texto e a linha na pasta congelada (RELATORIO_CONGELADO_DIR)."
                    if relatorio_congelado.ativo()
                    else f"a linha na matview do tema e o <TEMA>_{unidade.upper()}_DOCS_URL configurado."
                )
            ),
        )
    referencias = [ref for tema in temas for ref in tema.secoes.referencias]
    primeira_pagina = await primeira_pagina_da_unidade(unidade, nome, safe_report, mapa)
    html_content = await render_react_ssr({
        "cover": capa_da_unidade(unidade, nome, temas, gerado_em, safe_report, primeira_pagina),
        "docsHtml": html_das_referencias(referencias, safe_report) or "",
        "dados": [temas[0].contexto],
    })
    return await gravar_relatorio(html_content, safe_report)


async def tema_da_unidade(
    unidade: str, slug: str, nome: str, gerado_em: datetime, safe_report: str
) -> TemaDoEstado | None:
    """O tema pronto para o SSR, ou None (com aviso no log) quando falta o Doc do
    tema na unidade ou a linha da unidade na matview: o tema some do relatório, como
    um tema sem Doc no municipal. Com o modo congelado ligado (beta), texto, linha e
    gráficos vêm da pasta congelada (services/relatorio_congelado.py)."""
    if relatorio_congelado.ativo():
        fontes = await _fontes_congeladas(unidade, slug, nome)
    else:
        fontes = await _fontes_do_banco(unidade, slug, nome)
    if fontes is None:
        return None
    texto_do_doc, linha, graficos = fontes
    contexto = {
        **linha,
        "data_relatorio": gerado_em.strftime("%d/%m/%Y"),
        "hora_relatorio": gerado_em.strftime("%H:%M"),
    }
    # No Doc estadual cada condição vale só para a linha seguinte (ver
    # isolar_paragrafo_de_cada_condicao), e o mesmo vale para as outras unidades; o
    # Laboratório faz o mesmo com unidade=estado.
    secoes, _ = separar_secoes_do_tema(isolar_paragrafo_de_cada_condicao(texto_do_doc), slug)
    return TemaDoEstado(item_do_tema(slug, secoes, contexto, safe_report, graficos), contexto, secoes)


def _avisar_sem_doc(unidade: str, slug: str, nome: str) -> None:
    logger.warning("Relatório de %s: tema '%s' sem Doc de %s configurado. Pulando.", nome, slug, unidade)


async def _texto_do_doc(url_do_doc: str) -> str:
    try:
        return await carregar_texto_do_docs(url_do_doc)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


async def _fontes_do_banco(unidade: str, slug: str, nome: str) -> tuple[str, dict, dict[str, str]] | None:
    """(texto do Doc, linha da matview, gráficos gerados), como sempre foi."""
    url_do_doc = docs_url(slug, unidade)
    if not url_do_doc:
        _avisar_sem_doc(unidade, slug, nome)
        return None
    linha = UNIDADES_DO_RELATORIO[unidade].buscar(slug, nome)
    if linha is None:
        logger.warning("Relatório de %s: tema '%s' sem linha na matview de %s. Pulando.", nome, slug, unidade)
        return None
    return await _texto_do_doc(url_do_doc), linha, graficos_da_unidade(unidade, slug, nome, linha)


async def _fontes_congeladas(unidade: str, slug: str, nome: str) -> tuple[str, dict, dict[str, str]] | None:
    """(texto, linha, gráficos) da pasta congelada, sem banco. O texto estático tem
    precedência; sem ele (DS de área, Doc fixo da Rayane), vale o Doc de sempre com a
    linha congelada. Sem linha congelada, o tema some."""
    linha = relatorio_congelado.linha_do_tema(unidade, slug, nome)
    if linha is None:
        logger.warning("Relatório de %s: tema '%s' sem linha congelada de %s. Pulando.", nome, slug, unidade)
        return None
    texto = relatorio_congelado.texto_do_tema(unidade, slug, nome)
    if texto is None:
        url_do_doc = docs_url(slug, unidade)
        if not url_do_doc:
            _avisar_sem_doc(unidade, slug, nome)
            return None
        texto = await _texto_do_doc(url_do_doc)
    sufixo = nome_de_arquivo_da_unidade(unidade, nome)
    return texto, linha, relatorio_congelado.graficos_do_tema(unidade, slug, nome, OUTPUT_DIR, sufixo)


def graficos_da_unidade(unidade: str, slug: str, nome: str, linha: dict) -> dict[str, str]:
    """{marcador: PNG} do tema na unidade. O estado monta os gráficos das colunas
    `uf_*`; a área (services/graficos_area.py) troca `area_` por `uf_` e usa os
    mesmos adaptadores, com complementos próprios.

    Ex.: graficos_da_unidade("area", "desenvolvimento-social", "Nordeste", linha)
         == {"grafico_idhm_componentes": "grafico_idhm_componentes_area_nordeste.png"}
    """
    sufixo = nome_de_arquivo_da_unidade(unidade, nome)
    if unidade == "estado":
        return gerar_graficos_do_estado(slug, linha, OUTPUT_DIR, sufixo)
    if unidade == "area":
        return gerar_graficos_da_area(slug, nome, linha, OUTPUT_DIR, sufixo)

    return {}


def nome_de_arquivo_da_unidade(unidade: str, nome: str) -> str:
    """Sufixo dos PNGs da unidade. O prefixo com a unidade impede que o gráfico de
    um estado reaproveite o de um município de mesmo nome (reusar_grafico olha só o
    nome do arquivo).

    Ex.: nome_de_arquivo_da_unidade("estado", "Paraíba") == "estado_para_ba"
    """
    safe_nome, _ = montar_safe_report(nome, "", [])
    return f"{unidade}_{safe_nome}"


def item_do_tema(
    slug: str,
    secoes: SecoesTema,
    contexto: dict,
    safe_report: str,
    graficos: dict[str, str] | None = None,
) -> dict[str, object]:
    """O item de `cover.macrotemas` com as mesmas chaves do municipal. `graficos` é
    {placeholder: PNG} de gerar_graficos_do_estado; os cards de indicadores vêm do
    bloco "Panorama de indicadores" do Doc, que sai do resto para não ir parar na
    caixa de Fontes."""
    graficos = graficos or {}
    dados_do_tema = get_macrotema(slug)
    descricao = secoes.descricao_tema or ""
    panorama, resto = extrair_panorama_indicadores(secoes.resto)
    return {
        "nome": dados_do_tema["nome"],
        "slug": slug,
        "icone": dados_do_tema["icone"],
        "cor": dados_do_tema["cor"],
        "resumo": substituir_placeholders(secoes.resumo_tema, contexto, slug) if secoes.resumo_tema else "",
        "descricao": substituir_placeholders(descricao, contexto, slug),
        "descricao_paragrafos": paragrafos_com_valores(descricao, contexto, slug),
        "descricao_html": render_descricao_tema_html(
            descricao, contexto, namespace=slug, safe_report=safe_report, graficos_por_placeholder=graficos
        ) if descricao else [],
        "fontes_html": texto_para_html(
            resto, contexto, namespace=slug, graficos_por_placeholder=graficos, safe_report=safe_report
        ),
        "score": None,
        "indicadores": montar_indicadores_do_doc(panorama, contexto, slug, dados_do_tema["icone"]),
    }


def capa_da_unidade(
    unidade: str,
    nome: str,
    temas: list[TemaDoEstado],
    gerado_em: datetime,
    safe_report: str,
    primeira_pagina: dict[str, object] | None = None,
) -> dict[str, object]:
    """A capa: título com o nome e a sigla, tags dos temas e os blocos de capa do Doc
    do primeiro tema. `unidade` diz ao SSR para trocar "Dados municipais" pelo rótulo
    da unidade (report/src/components/rotuloDaUnidade.js). `primeira_pagina` (estado; e
    área no modo congelado) vem do Doc ou do texto estático da primeira página e tem precedência sobre os blocos do
    Doc do tema."""
    primeiro = temas[0]
    coluna_sigla = UNIDADES_DO_RELATORIO[unidade].coluna_sigla
    cover = montar_capa_relatorio(primeiro.contexto, gerado_em, primeiro.item["nome"], primeiro.item["slug"])
    cover.update({
        "unidade": unidade,
        "cidade_nome": nome,
        "uf": str(primeiro.contexto.get(coluna_sigla) or "") if coluna_sigla else "",
        # Área e população vêm da vw_indicadores municipal: no estado sairiam "N/D".
        "metricas": [],
        "macrotemas": [tema.item for tema in temas],
        "macrotemas_tags": [
            {"nome": tema.item["nome"], "slug": tema.item["slug"], "cor": tema.item["cor"]} for tema in temas
        ],
    })
    for campo in ("resumo", "descricao", "descricao_paragrafos", "descricao_html"):
        cover["macrotema"][campo] = primeiro.item[campo]
    for bloco in _BLOCOS_DA_CAPA:
        texto = getattr(primeiro.secoes, bloco)
        if not texto:
            continue
        cover[bloco] = substituir_placeholders(texto, primeiro.contexto, primeiro.item["slug"])
        cover[f"{bloco}_html"] = render_descricao_tema_html(
            texto, primeiro.contexto, namespace=primeiro.item["slug"], safe_report=safe_report
        )
    cover.update(primeira_pagina or {})
    return cover
