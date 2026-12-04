from pathlib import Path

import pytest

from plotting.economia_renda import (
    _atribuir_cores_por_ranking,
    _dispor_setores_por_valor,
    _escolher_unidade,
    _titulo_das_origens,
    gerar_grafico_balanca,
    gerar_grafico_fob,
    gerar_grafico_pib,
    gerar_grafico_vab,
)
from utils.queries.base import escalar_valor as _escalar_valor


def test_gera_grafico_com_serie_do_banco(tmp_path: Path):
    cidade = {
        "pib_serie": [
            {"ano": 2010, "pib_total": 166512845},
            {"ano": 2020, "pib_total": 8299245300},
            {"ano": 2023, "pib_total": 12945093200},
        ]
    }

    arquivo = gerar_grafico_pib(cidade, tmp_path, "campina_grande_pb")

    assert arquivo == "grafico_pib_campina_grande_pb.png"
    assert (tmp_path / arquivo).is_file()


def test_grafico_exige_serie_anual():
    with pytest.raises(ValueError, match="Dados anuais"):
        gerar_grafico_pib({}, Path("/tmp"), "sem_dados")


def test_dispor_setores_por_valor_coloca_os_2_maiores_na_linha_de_cima():
    valores = {
        "servicos": 260_230_000.0,
        "industria": 101_700_000.0,
        "adm_publica": 493_420_000.0,
        "agropecuaria": 225_830_000.0,
    }

    linha1, linha2 = _dispor_setores_por_valor(valores)

    assert [chave for chave, _valor in linha1] == ["adm_publica", "servicos"]
    assert [chave for chave, _valor in linha2] == ["agropecuaria", "industria"]


def test_atribuir_cores_por_ranking_da_a_cor_mais_forte_ao_maior_valor():
    linha1 = [("adm_publica", 493_420_000.0), ("servicos", 260_230_000.0)]
    linha2 = [("agropecuaria", 225_830_000.0), ("industria", 101_700_000.0)]

    cores = _atribuir_cores_por_ranking(linha1, linha2)

    assert list(cores.keys()) == ["adm_publica", "servicos", "agropecuaria", "industria"]
    assert len(set(cores.values())) == 4


def test_gera_grafico_vab_com_os_4_setores_do_banco(tmp_path: Path):
    cidade = {
        "vab_setores_2021": {
            "agropecuaria": 101_700_000.0,
            "industria": 225_830_000.0,
            "servicos": 493_420_000.0,
            "adm_publica": 260_230_000.0,
        }
    }

    arquivo = gerar_grafico_vab(cidade, tmp_path, "recife_pe")

    assert arquivo == "grafico_vab_recife_pe.png"
    assert (tmp_path / arquivo).is_file()


def test_grafico_vab_exige_dados_de_setor():
    with pytest.raises(ValueError, match="VAB por setor"):
        gerar_grafico_vab({}, Path("/tmp"), "sem_dados")


def test_gera_grafico_vab_com_linha_fina_nao_estoura(tmp_path: Path):
    # Setores 3º/4º (linha de baixo) somados muito menores que os 2 primeiros:
    # a linha fica fina o bastante pra nome e valor colidirem verticalmente
    # (achado em revisão, texto sobreposto no card). Só cobre "não quebra";
    # a checagem de sobreposição em si é visual.
    cidade = {
        "vab_setores_2021": {
            "servicos": 1_000_000_000.0,
            "adm_publica": 900_000_000.0,
            "agropecuaria": 2_000_000.0,
            "industria": 1_000_000.0,
        }
    }

    arquivo = gerar_grafico_vab(cidade, tmp_path, "recife_pe_linha_fina")

    assert arquivo == "grafico_vab_recife_pe_linha_fina.png"
    assert (tmp_path / arquivo).is_file()


def test_rotulo_do_vab_usa_bilhao_no_singular_abaixo_de_2(tmp_path: Path, monkeypatch):
    # O texto já dizia "R$ 1,76 bilhão"; o treemap escrevia "R$ 1,76 bilhões".
    textos: list[str] = []

    def _capturar(fig, chart_file, dpi=180):
        textos.extend(texto.get_text() for ax in fig.axes for texto in ax.texts)
        # Setor estreito demais pro rótulo vai pra legenda abaixo do treemap.
        textos.extend(texto.get_text() for texto in fig.texts)

    monkeypatch.setattr("plotting.economia_renda.salvar_card_grafico", _capturar)
    cidade = {
        "vab_setores_2021": {
            "servicos": 1_760_000_000.0,
            "adm_publica": 2_500_000_000.0,
            "industria": 1_200_000.0,
            "agropecuaria": 300_000_000.0,
        }
    }

    gerar_grafico_vab(cidade, tmp_path, "vab_singular")

    # A linha fina junta nome e valor ("Agropecuária — R$ 300,00 milhões");
    # Indústria (1,20 mi) não cabe nem assim e vai pra legenda externa.
    rotulos = " ".join(textos).replace("\n", " ")
    assert "R$ 1,76 bilhão" in rotulos
    assert "R$ 2,50 bilhões" in rotulos
    assert "R$ 1,20 milhão" in rotulos
    assert "R$ 300,00 milhões" in rotulos


def test_rotulo_quebrado_do_vab_nao_corta_palavra_no_meio(tmp_path: Path, monkeypatch):
    # Em Recife (PE) a célula da Administração Pública é estreita e o rótulo
    # quebra em 2 linhas; saía "Administraç / ão Pública".
    textos: list[str] = []

    def _capturar(fig, chart_file, dpi=180):
        textos.extend(texto.get_text() for ax in fig.axes for texto in ax.texts)

    monkeypatch.setattr("plotting.economia_renda.salvar_card_grafico", _capturar)
    cidade = {
        "vab_setores_2021": {
            "servicos": 31_200_000_000.0,
            "adm_publica": 7_700_000_000.0,
            "industria": 6_210_000_000.0,
            "agropecuaria": 60_090_000.0,
        }
    }

    gerar_grafico_vab(cidade, tmp_path, "recife_pe_quebra")

    assert "Administração\nPública" in textos


def test_gera_grafico_fob_com_paises_do_banco(tmp_path: Path):
    cidade = {
        "importacao_paises": [
            ("China", 780_940_000.0),
            ("Estados Unidos", 327_580_000.0),
            ("Canadá", 233_020_000.0),
        ]
    }

    arquivo = gerar_grafico_fob(cidade, tmp_path, "recife_pe")

    assert arquivo == "grafico_fob_recife_pe.png"
    assert (tmp_path / arquivo).is_file()


def test_grafico_fob_exige_paises_de_importacao():
    with pytest.raises(ValueError, match="países de importação"):
        gerar_grafico_fob({}, Path("/tmp"), "sem_dados")


def test_gera_grafico_balanca_com_fob_exportado_e_importado(tmp_path: Path):
    cidade = {
        "fob_exportado_ultimo": 6_300_000.0,
        "fob_importado_ultimo": 4_100_000.0,
        "balanca_mensal": [("Jan", 100_000.0), ("Fev", -50_000.0)],
    }

    arquivo = gerar_grafico_balanca(cidade, tmp_path, "recife_pe")

    assert arquivo == "grafico_balanca_recife_pe.png"
    assert (tmp_path / arquivo).is_file()


def _textos_de_valor_da_balanca(monkeypatch, tmp_path: Path, **opcoes) -> list[str]:
    figuras = []
    monkeypatch.setattr(
        "plotting.economia_renda.salvar_card_grafico",
        lambda fig, _arquivo: figuras.append(fig),
    )
    cidade = {
        "fob_exportado_ultimo": 6_300_000.0,
        "fob_importado_ultimo": 4_100_000.0,
        "balanca_mensal": [("Jan", -468_910_000.0), ("Fev", -360_890_000.0)],
    }

    gerar_grafico_balanca(cidade, tmp_path, "pernambuco", **opcoes)

    return [texto.get_text() for texto in figuras[0].axes[0].texts]


def test_grafico_balanca_municipal_rotula_cada_barra(monkeypatch, tmp_path: Path):
    assert _textos_de_valor_da_balanca(monkeypatch, tmp_path) == [
        "-468,91 Mi",
        "-360,89 Mi",
    ]


def test_grafico_balanca_estadual_sai_sem_rotulos_nas_barras(monkeypatch, tmp_path: Path):
    # Revisão 04/12/2026 (Figura 15, PE): com 8 meses, "-360,89 Mi" é mais
    # largo que o espaço entre barras e os rótulos se sobrepõem.
    textos = _textos_de_valor_da_balanca(monkeypatch, tmp_path, rotular_barras=False)

    assert textos == []


@pytest.mark.parametrize(
    "fob_exportado_ultimo,fob_importado_ultimo",
    [
        (0, 4_100_000.0),
        (6_300_000.0, 0),
        (None, 4_100_000.0),
        (6_300_000.0, None),
    ],
)
def test_grafico_balanca_exige_fob_exportado_e_importado_diferentes_de_zero(
    fob_exportado_ultimo, fob_importado_ultimo
):
    cidade = {
        "fob_exportado_ultimo": fob_exportado_ultimo,
        "fob_importado_ultimo": fob_importado_ultimo,
        "balanca_mensal": [("Jan", 100_000.0), ("Fev", -50_000.0)],
    }

    with pytest.raises(ValueError, match="fob_exportado_ultimo"):
        gerar_grafico_balanca(cidade, Path("/tmp"), "sem_dados")


@pytest.mark.parametrize("valor", [500, 25_000, 3_000_000, 12_945_093_200])
def test_escala_do_grafico_usa_a_mesma_unidade_do_texto(valor):
    """O gráfico não pode rotular em "bn"/"mi" enquanto o texto do relatório
    usa "bilhões"/"milhões" para o mesmo valor -- ambos devem vir da mesma
    fonte de escala (`_escalar_valor`)."""
    _, unidade_texto = _escalar_valor(valor)
    _, unidade_grafico = _escolher_unidade(valor)

    assert unidade_grafico == unidade_texto


def test_setor_estreito_demais_vai_pra_legenda_externa(tmp_path: Path, monkeypatch):
    # Rosário do Catete/SE: Agropecuária é ~1,3% do VAB e a célula ficava
    # estreita demais — "Agropecuária" e o valor saíam cortados na borda.
    textos_eixo: list[str] = []
    textos_legenda: list[str] = []

    def _capturar(fig, chart_file, dpi=180):
        textos_eixo.extend(texto.get_text() for ax in fig.axes for texto in ax.texts)
        textos_legenda.extend(texto.get_text() for texto in fig.texts)

    monkeypatch.setattr("plotting.economia_renda.salvar_card_grafico", _capturar)
    cidade = {
        "vab_setores_2021": {
            "agropecuaria": 5_410_000.0,
            "industria": 231_059_000.0,
            "servicos": 85_912_000.0,
            "adm_publica": 88_131_000.0,
        }
    }

    gerar_grafico_vab(cidade, tmp_path, "rosario_do_catete_se")

    assert not any("Agropecu" in texto for texto in textos_eixo)
    assert "Agropecuária — R$ 5,41 milhões" in textos_legenda
    assert "Serviços" in textos_eixo


def test_titulo_das_origens_no_singular_e_no_plural():
    # C19 (13/11/2026): o título dizia "Origem(ns)" com qualquer número de países.
    assert _titulo_das_origens([("China", 1.0)]).startswith("Origem das importações")
    assert _titulo_das_origens([("China", 1.0), ("Peru", None)]).startswith("Origem das")
    assert _titulo_das_origens([("China", 2.0), ("Peru", 1.0)]).startswith("Origens das importações")
