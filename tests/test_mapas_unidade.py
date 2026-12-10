"""Os mapas de localização de estado e de área (assets/mapas-unidade/) batem um a um com as
unidades que têm relatório. Um nome errado não dá erro na geração: o mapa só some."""

from pathlib import Path

from services.relatorio_congelado import nome_de_arquivo
from utils.data.areas import AREAS_COM_RELATORIO
from utils.data.estados import ESTADOS_COM_RELATORIO

PASTA = Path(__file__).resolve().parent.parent / "assets" / "mapas-unidade"


def test_um_mapa_por_unidade_com_relatorio():
    esperado = {f"estado/{nome_de_arquivo(e)}.png" for e in ESTADOS_COM_RELATORIO} | {
        f"area/{nome_de_arquivo(a)}.png" for a in AREAS_COM_RELATORIO
    }
    presentes = {str(png.relative_to(PASTA)) for png in PASTA.rglob("*.png")}
    assert presentes == esperado
