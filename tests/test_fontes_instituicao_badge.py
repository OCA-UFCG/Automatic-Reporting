"""Instituição com link na caixa de Fontes vira badge cinza (Doc do FNE,
04/12/2026). A Sudene pediu o link do BNB clicável e no mesmo estilo dos
painéis; antes a linha "* Banco do Nordeste do Brasil (BNB): https://..." saía
como item de lista com a URL crua."""

from utils.render.renderer import texto_para_html

FONTES_FNE = """#!Fontes

As informações desses painéis têm origem nas seguintes instituições:

* Banco do Nordeste do Brasil (BNB): https://www.bnb.gov.br/fne

Todos os dados estão disponíveis para download no catálogo de dados do Data Nordeste.
"""


def _caixa(texto: str = FONTES_FNE) -> str:
    return texto_para_html(texto, {}, namespace="instrsudene")


def test_instituicao_com_link_vira_badge_com_o_nome():
    assert (
        '<a class="fonte-badge" href="https://www.bnb.gov.br/fne">'
        "Banco do Nordeste do Brasil (BNB)</a>"
    ) in _caixa()


def test_instituicao_com_link_nao_sai_como_lista_nem_url_crua():
    caixa = _caixa()

    assert "<li>" not in caixa
    assert ">https://www.bnb.gov.br/fne<" not in caixa


def test_instituicao_sem_link_continua_item_de_lista():
    caixa = _caixa(FONTES_FNE.replace(": https://www.bnb.gov.br/fne", ""))

    assert "<li>Banco do Nordeste do Brasil (BNB)" in caixa
    assert "fonte-badge" not in caixa


def test_item_com_link_fora_da_caixa_de_fontes_nao_vira_badge():
    html = texto_para_html(
        "* Banco do Nordeste do Brasil (BNB): https://www.bnb.gov.br/fne\n",
        {},
        namespace="instrsudene",
    )

    assert "fonte-badge" not in html
