from pathlib import Path

import pytest

from plotting import economia_renda
from plotting.eixo_reais import FormatadorEixoReais


def _rotulos(formatador: FormatadorEixoReais, marcas: list[float]) -> list[str]:
    formatador.set_locs(marcas)

    return [formatador(marca) for marca in marcas]


def test_marcas_de_meio_bilhao_saem_distintas_e_no_singular_abaixo_de_2():
    # Igarassu/PE (revisão de 04/12/2026): com `{valor:.0f}`, 1,5 / 2,0 / 2,5
    # saíam todos como "R$ 2 bilhões".
    marcas = [1e9, 1.5e9, 2e9, 2.5e9]

    assert _rotulos(FormatadorEixoReais(3.77e9), marcas) == [
        "R$ 1 bilhão", "R$ 1,5 bilhão", "R$ 2 bilhões", "R$ 2,5 bilhões",
    ]


def test_eixo_estreito_ganha_as_casas_que_precisa():
    marcas = [1.20e9, 1.22e9, 1.24e9]

    assert _rotulos(FormatadorEixoReais(1.25e9), marcas) == [
        "R$ 1,20 bilhão", "R$ 1,22 bilhão", "R$ 1,24 bilhão",
    ]


def test_sem_marcas_escreve_com_uma_casa_como_no_fne():
    eixo = FormatadorEixoReais(2_480_000)

    assert [eixo(v) for v in (0, 500_000, 2_000_000)] == ["R$ 0", "R$ 0,5 milhão", "R$ 2 milhões"]


@pytest.mark.parametrize(
    "pib_em_bilhoes",
    [
        # Igarassu/PE, 2010 a 2023, como está no gamma.
        (1.24, 1.42, 1.58, 1.96, 2.34, 2.52, 2.35, 2.48, 2.53, 2.86, 2.85, 3.47, 3.58, 3.77),
        # Série que quase não varia: as marcas ficam a centésimos de bilhão.
        (1.21, 1.22, 1.23, 1.24),
    ],
)
def test_grafico_do_pib_nao_repete_rotulo_no_eixo(monkeypatch, tmp_path: Path, pib_em_bilhoes):
    figuras = []
    monkeypatch.setattr(economia_renda, "salvar_card_grafico", lambda fig, _arquivo, **_: figuras.append(fig))
    cidade = {"pib_serie": [{"ano": 2010 + i, "pib_total": v * 1e9} for i, v in enumerate(pib_em_bilhoes)]}

    economia_renda.gerar_grafico_pib(cidade, tmp_path, "teste")
    figuras[0].canvas.draw()
    ax = figuras[0].axes[0]
    baixo, alto = ax.get_ylim()
    rotulos = [r.get_text() for r in ax.get_yticklabels() if baixo <= r.get_position()[1] <= alto]

    assert len(rotulos) >= 3
    assert len(set(rotulos)) == len(rotulos)
