"""Eixo Y em reais com a unidade por extenso: "R$ 1 bilhão", "R$ 1,5 bilhão",
"R$ 2 bilhões".

Nasceu no gráfico de valor do FNE e foi extraído para o PIB total depois da
revisão de 04/12/2026: o PIB escrevia `{valor:.0f}`, e com marcas a cada 0,5
bilhão Igarassu/PE mostrava "R$ 2 bilhões" três vezes (1,5, 2,0 e 2,5).
"""

import math

from matplotlib.ticker import Formatter, MaxNLocator

from utils.formatting import formatar_numero_ptbr
from utils.queries.base import escalar_valor

DIVISOR_UNIDADE = {"bilhões": 1e9, "milhões": 1e6, "mil": 1e3, "": 1.0}
_UNIDADE_SINGULAR = {"bilhões": "bilhão", "milhões": "milhão"}
_MAXIMO_DE_CASAS = 3
# Sem as marcas do eixo (chamada direta, fora do matplotlib), uma casa basta:
# é o que os passos 1-2-5 de `localizador_eixo_reais` produzem a partir do zero.
_CASAS_SEM_MARCAS = 1


def unidade_do_eixo(maior_valor: float) -> str:
    """Unidade única do eixo, escolhida pelo maior valor da série: município
    pequeno fica em "mil", não em "0,1 milhões".

    Ex.: unidade_do_eixo(2_480_000) -> "milhões"
    """
    _, unidade = escalar_valor(maior_valor)

    return unidade if unidade in DIVISOR_UNIDADE else ""


def _casas_para_distinguir(escalados: list[float]) -> int:
    """Menos casas decimais com que cada marca sai exata (até 3)."""
    for casas in range(_MAXIMO_DE_CASAS + 1):
        if all(math.isclose(round(valor, casas), valor, abs_tol=1e-9) for valor in escalados):
            return casas

    return _MAXIMO_DE_CASAS


class FormatadorEixoReais(Formatter):
    """Marca do eixo em reais, com as casas que as marcas pedem e o singular
    abaixo de 2 ("R$ 1,5 bilhão", como no FNE).

    Ex.: ax.yaxis.set_major_formatter(FormatadorEixoReais(max(valores)))
         FormatadorEixoReais(4e9)(2.5e9) -> "R$ 2,5 bilhões"
    """

    def __init__(self, maior_valor: float) -> None:
        self.unidade = unidade_do_eixo(maior_valor)
        self.divisor = DIVISOR_UNIDADE[self.unidade]
        self.casas = _CASAS_SEM_MARCAS

    def set_locs(self, locs) -> None:
        super().set_locs(locs)
        self.casas = _casas_para_distinguir([valor / self.divisor for valor in locs])

    def __call__(self, valor: float, pos: int | None = None) -> str:
        if valor == 0:
            return "R$ 0"

        escalado = round(valor / self.divisor, self.casas)
        texto = formatar_numero_ptbr(escalado, decimais=0 if escalado.is_integer() else self.casas)
        nome_unidade = _UNIDADE_SINGULAR.get(self.unidade, self.unidade) if abs(escalado) < 2 else self.unidade

        return f"R$ {texto} {nome_unidade}".rstrip()


def localizador_eixo_reais(inteiro: bool = False, marcas: int = 6) -> MaxNLocator:
    """Marcas em passos 1-2-5 ("R$ 1,5 bilhão", nunca "R$ 1,25 bilhão" a
    partir do zero), para o formatador escrever sem arredondar duas marcas
    para o mesmo texto. `marcas` é o máximo de intervalos no eixo.

    Ex.: ax.yaxis.set_major_locator(localizador_eixo_reais(marcas=8))
    """
    return MaxNLocator(nbins=marcas, steps=[1, 2, 5, 10], integer=inteiro, min_n_ticks=3)
