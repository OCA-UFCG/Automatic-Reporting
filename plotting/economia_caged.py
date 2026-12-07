"""Gráficos do trecho CAGED (emprego formal) no relatório municipal de Economia e Renda.

O saldo mensal (Figura X3) ainda mora em plotting/economia_renda.py; este módulo
começou com a Figura Y (saldo por setor) porque aquele arquivo já passava de 750 linhas.
"""

import pathlib

from matplotlib.ticker import FuncFormatter

from plotting import (
    ESCALA_FONTE,
    iniciar_card_grafico,
    reusar_grafico,
    salvar_card_grafico,
)
from plotting.economia_renda import _COR_LINHA, _reservar_espaco_rotulo_x
from plotting.hidraulica import _numero
from utils.formatting import formatar_numero_ptbr

# Mesmo corte do Doc (07/12/2026): com menos de 30 admissões + desligamentos no
# trimestre, o parágrafo dos setores não sai. O marcador *grafico_saldo_liquido fica
# numa linha própria, fora da condição, então a regra precisa estar aqui também.
_MOVIMENTACOES_MINIMAS = 30


def _setores_para_o_grafico(cidade: dict) -> list[tuple[str, float]]:
    """(setor, saldo) já ordenados pela query; ValueError quando a figura não deve sair."""
    setores = cidade.get("caged_saldo_setores") or []
    if not setores:
        raise ValueError("Saldo por setor do CAGED não disponível (colunas saldo_setor_* na matview).")
    movimentacoes = _numero(cidade.get("movimentacoes_tri_atual")) or 0
    if movimentacoes < _MOVIMENTACOES_MINIMAS:
        raise ValueError(
            f"Município com {movimentacoes:.0f} movimentações no trimestre; "
            f"o Doc só detalha por setor a partir de {_MOVIMENTACOES_MINIMAS}."
        )
    saldos = [(setor, _numero(saldo) or 0) for setor, saldo in setores]
    if not any(saldo for _setor, saldo in saldos):
        raise ValueError("Saldo por setor do CAGED todo zerado.")
    return saldos


def _rotular_barras(ax, saldos: list[float], deslocamento: float) -> None:
    # Positivo em cima da barra, negativo embaixo (como no modelo do Doc: "-73").
    for posicao, saldo in enumerate(saldos):
        acima = saldo >= 0
        ax.text(
            posicao,
            saldo + (deslocamento if acima else -deslocamento),
            formatar_numero_ptbr(saldo, decimais=0),
            ha="center",
            va="bottom" if acima else "top",
            fontsize=13 * ESCALA_FONTE,
            color="#1F1F1F",
        )


def gerar_grafico_saldo_liquido(
    cidade: dict,
    OUTPUT_DIR: pathlib.Path,
    safe_city: str,
) -> str:
    """Figura Y do trecho CAGED: saldo líquido de empregos formais por setor no
    trimestre de referência, do maior para o menor saldo.

    >>> gerar_grafico_saldo_liquido(
    ...     {"movimentacoes_tri_atual": 120, "caged_saldo_setores": [("Serviços", 40)]},
    ...     pathlib.Path("output"), "petrolina_pe")  # doctest: +SKIP
    'grafico_saldo_liquido_petrolina_pe.png'
    """
    setores = _setores_para_o_grafico(cidade)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    chart_file = OUTPUT_DIR / f"grafico_saldo_liquido_{safe_city}.png"
    reuso = reusar_grafico(chart_file)
    if reuso is not None:
        return reuso

    nomes = [setor for setor, _saldo in setores]
    saldos = [saldo for _setor, saldo in setores]
    fig, ax = iniciar_card_grafico((10, 4.5), "Saldo líquido de empregos por setor")
    # Sem a reserva, os nomes dos setores encostavam na borda de baixo do card.
    _reservar_espaco_rotulo_x(fig, ax, reserva_polegadas=0.45)
    posicoes = range(len(setores))
    ax.bar(posicoes, saldos, 0.85, color=_COR_LINHA, zorder=3)
    ax.set_xticks(list(posicoes))
    ax.set_xticklabels(nomes, fontsize=13 * ESCALA_FONTE)
    ax.tick_params(axis="x", length=0, pad=8)
    ax.axhline(0, color="#4A4A4A", linewidth=1, zorder=3)

    ax.set_ylabel("Saldo líquido de empregos", fontsize=13 * ESCALA_FONTE)
    ax.tick_params(axis="y", labelsize=13 * ESCALA_FONTE)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda valor, _: formatar_numero_ptbr(valor, decimais=0)))
    for lado in ("top", "right", "left", "bottom"):
        ax.spines[lado].set_visible(False)
    ax.grid(axis="y", linestyle=":", color="#CCCCCC", zorder=0)
    ax.set_axisbelow(True)

    # Folga acima e abaixo para os rótulos de valor não baterem na borda do card.
    valor_minimo, valor_maximo = min(0, *saldos), max(0, *saldos)
    amplitude = valor_maximo - valor_minimo or 1.0
    ax.set_ylim(valor_minimo - amplitude * 0.15, valor_maximo + amplitude * 0.15)
    _rotular_barras(ax, saldos, deslocamento=amplitude * 0.02)

    salvar_card_grafico(fig, chart_file)
    return chart_file.name
