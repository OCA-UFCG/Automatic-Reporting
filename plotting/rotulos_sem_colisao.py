"""Rótulos de valor que não encostam no eixo, na linha nem uns nos outros.

Cada ponto tem posições candidatas em ordem de preferência. A caixa do texto,
medida pelo próprio matplotlib, nunca pode passar do zero (abaixo dele estão o
eixo e os anos), sair do gráfico, cobrir um marcador nem outro rótulo. Entre as
que cumprem isso, fica a que menos encosta na linha; no empate, a que vem antes
na ordem. Se nenhuma cumpre, fica a preferida (o comportamento de antes).

Existe por causa de Igarassu/PE no gráfico de valor do FNE (revisão de
04/12/2026): o salto de 2025 (245,3 Mi) esticou o eixo, e os vales de 2022 e
2024, a poucos pixels do zero, tinham o rótulo "abaixo" desenhado em cima do
eixo e dos anos.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
from matplotlib.axes import Axes
from matplotlib.text import Annotation
from matplotlib.transforms import Bbox

# (deslocamento em pontos, alinhamento horizontal, alinhamento vertical).
Ancora = tuple[tuple[float, float], str, str]

# Folgas em pontos: a linha tem 3 pt de espessura, o marcador 9 pt de diâmetro.
_FOLGA_LINHA_PT = 2.5
_FOLGA_MARCADOR_PT = 5.5
_FOLGA_ENTRE_ROTULOS_PT = 2.0
_AMOSTRAS_POR_SEGMENTO = 60


@dataclass(frozen=True)
class EstiloRotulo:
    tamanho_fonte: float
    cor: str
    zorder: int = 4


def _pontos_em_pixels(ax: Axes, pontos_pt: float) -> float:
    return pontos_pt * ax.figure.dpi / 72


def _linha_em_pixels(ax: Axes, xs: Sequence[float], ys: Sequence[float]) -> tuple[np.ndarray, np.ndarray]:
    """Vértices da linha e amostras ao longo dela, em pixels."""
    vertices = ax.transData.transform(np.column_stack([xs, ys]))
    passos = np.linspace(0, 1, _AMOSTRAS_POR_SEGMENTO)[:, None]
    amostras = [inicio + passos * (fim - inicio) for inicio, fim in pairwise(vertices)]

    return vertices, np.vstack(amostras) if amostras else vertices


def _pontos_dentro(caixa: Bbox, folga_px: float, pontos: np.ndarray) -> int:
    expandida = caixa.padded(folga_px)

    return int(np.count_nonzero(
        (pontos[:, 0] >= expandida.x0) & (pontos[:, 0] <= expandida.x1)
        & (pontos[:, 1] >= expandida.y0) & (pontos[:, 1] <= expandida.y1)
    ))


@dataclass(frozen=True)
class _Obstaculos:
    piso_px: float
    area: Bbox
    vertices: np.ndarray
    amostras: np.ndarray
    folga_linha_px: float
    folga_marcador_px: float
    folga_rotulos_px: float


def _caixa_permitida(caixa: Bbox, obstaculos: _Obstaculos, ocupadas: list[Bbox]) -> bool:
    """Regras que nenhuma posição pode quebrar (a linha é só custo)."""
    # O piso é a linha do zero: abaixo dela estão o eixo e os anos.
    area = obstaculos.area
    if caixa.y0 < obstaculos.piso_px or caixa.y1 > area.y1:
        return False
    if caixa.x0 < area.x0 or caixa.x1 > area.x1:
        return False
    if _pontos_dentro(caixa, obstaculos.folga_marcador_px, obstaculos.vertices):
        return False

    return not any(caixa.padded(obstaculos.folga_rotulos_px).overlaps(outra) for outra in ocupadas)


def _custo_na_linha(caixa: Bbox, obstaculos: _Obstaculos) -> int:
    return _pontos_dentro(caixa, obstaculos.folga_linha_px, obstaculos.amostras)


def _caixa_livre(caixa: Bbox, obstaculos: _Obstaculos, ocupadas: list[Bbox]) -> bool:
    return _caixa_permitida(caixa, obstaculos, ocupadas) and _custo_na_linha(caixa, obstaculos) == 0


def _obstaculos_do_grafico(ax: Axes, xs: Sequence[float], ys: Sequence[float]) -> _Obstaculos:
    vertices, amostras = _linha_em_pixels(ax, xs, ys)

    return _Obstaculos(
        piso_px=ax.transData.transform((xs[0], 0))[1],
        area=ax.bbox,
        vertices=vertices,
        amostras=amostras,
        folga_linha_px=_pontos_em_pixels(ax, _FOLGA_LINHA_PT),
        folga_marcador_px=_pontos_em_pixels(ax, _FOLGA_MARCADOR_PT),
        folga_rotulos_px=_pontos_em_pixels(ax, _FOLGA_ENTRE_ROTULOS_PT),
    )


def _anotar(ax: Axes, texto: str, ponto: tuple[float, float], ancora: Ancora, estilo: EstiloRotulo) -> Annotation:
    deslocamento, ha, va = ancora

    return ax.annotate(
        texto, ponto, xytext=deslocamento, textcoords="offset points", ha=ha, va=va,
        fontsize=estilo.tamanho_fonte, color=estilo.cor, zorder=estilo.zorder,
    )


def _custo_da_ancora(
    ax: Axes, texto: str, ponto: tuple[float, float], ancora: Ancora,
    estilo: EstiloRotulo, contexto: tuple[_Obstaculos, list[Bbox]],
) -> int | None:
    """Pontos da linha sob o rótulo nessa posição; None se ela é proibida."""
    obstaculos, ocupadas = contexto
    rotulo = _anotar(ax, texto, ponto, ancora, estilo)
    caixa = rotulo.get_window_extent(ax.figure.canvas.get_renderer())
    rotulo.remove()
    if not _caixa_permitida(caixa, obstaculos, ocupadas):
        return None

    return _custo_na_linha(caixa, obstaculos)


def _melhor_ancora(
    ax: Axes, texto: str, ponto: tuple[float, float], candidatas: Sequence[Ancora],
    estilo: EstiloRotulo, contexto: tuple[_Obstaculos, list[Bbox]],
) -> Ancora:
    custos = []
    for ordem, ancora in enumerate(candidatas):
        custo = _custo_da_ancora(ax, texto, ponto, ancora, estilo, contexto)
        if custo == 0:
            return ancora
        if custo is not None:
            custos.append((custo, ordem))

    # Nenhuma posição livre: a que menos encosta na linha; sem nenhuma
    # permitida, a preferida, como antes desta busca.
    return candidatas[min(custos)[1]] if custos else candidatas[0]


def _primeira_ancora_livre(
    ax: Axes, texto: str, ponto: tuple[float, float], candidatas: Sequence[Ancora],
    estilo: EstiloRotulo, contexto: tuple[_Obstaculos, list[Bbox]],
) -> Annotation:
    ancora = _melhor_ancora(ax, texto, ponto, candidatas, estilo, contexto)
    rotulo = _anotar(ax, texto, ponto, ancora, estilo)
    contexto[1].append(rotulo.get_window_extent(ax.figure.canvas.get_renderer()))

    return rotulo


def rotular_pontos_sem_colisao(
    ax: Axes,
    xs: Sequence[float],
    ys: Sequence[float],
    textos: Sequence[str],
    candidatas_por_ponto: Sequence[Sequence[Ancora]],
    estilo: EstiloRotulo,
) -> list[Annotation]:
    """Anota cada ponto da linha na primeira posição candidata livre.

    Chame depois de fixar limites, ticks e margens do eixo: as caixas são
    medidas em pixels na hora, e mudar o eixo depois desalinharia a medida.

    Ex.: rotular_pontos_sem_colisao(ax, anos, valores, ["46,8 Mi", ...],
         [[ACIMA, ABAIXO], ...], EstiloRotulo(11.0, "#514C50"))
    """
    contexto = (_obstaculos_do_grafico(ax, xs, ys), [])

    return [
        _primeira_ancora_livre(ax, texto, (x, y), candidatas, estilo, contexto)
        for x, y, texto, candidatas in zip(xs, ys, textos, candidatas_por_ponto)
    ]
