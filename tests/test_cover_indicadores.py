from utils.cover import (
    INDICADORES_POR_MACROTEMA,
    montar_indicadores_do_doc,
    montar_indicadores_macrotema,
    montar_score_macrotema,
)
from utils.external.docs import CardDoPanorama

# Contexto sintético no formato do que `buscar_indicadores_municipio` devolve.
# `relatorios_auto.vw_indicadores` guarda cada indicador num quarteto
# nm_/valor_/fonte_/unid_ com uma base comum, e os valores chegam como string.
# Educação é a exceção: seis colunas `per_*` soltas, sem rótulo nem fonte na
# view. Nenhum teste aqui toca o banco.
CONTEXTO = {
    "nm_pop_residente": "População residente",
    "valor_pop_residente": "419379",
    "fonte_pop_residente": "Censo demográfico 2022 (IBGE, 2023)",
    "unid_pop_residente": "Pessoas residentes",
    "nm_pop_masculina": "População masculina",
    "valor_pop_masculina": "198413",
    "fonte_pop_masculina": "Censo demográfico 2022 (IBGE, 2023)",
    "unid_pop_masculina": "Pessoas",
    # Irregular de propósito: no banco o rótulo é `nm_pop_feminina`, mas
    # valor_/fonte_/unid_ usam `pop_feminino`. Copiado da view, não inventado.
    "nm_pop_feminina": "População feminina",
    "valor_pop_feminino": "220966",
    "fonte_pop_feminino": "Censo demográfico 2022 (IBGE, 2023)",
    "unid_pop_feminino": "Pessoas",
    "valor_pop_quilombola": "0",
    "nm_pop_quilombola": "População quilombola",
    "fonte_pop_quilombola": "Censo demográfico 2022 (IBGE, 2023)",
    "unid_pop_quilombola": "Pessoas quilombolas",
    "nm_pop_indigena": "População indígena",
    "valor_pop_indigena": "470",
    "fonte_pop_indigena": "Censo demográfico 2022 (IBGE, 2023)",
    "unid_pop_indigena": "Pessoas indígenas",
    "nm_idhm": "IDHM",
    "valor_idhm": "0.770",
    "fonte_idhm": "IBGE (2010)",
    "unid_idhm": "Índice",
    "nm_renda_capita": "Renda per capita",
    "valor_renda_capita": "630.03",
    "fonte_renda_capita": "IBGE (2010)",
    "unid_renda_capita": "R$ por habitante",
    "nm_gini": "Índice de Gini",
    "valor_gini": "0.58",
    "fonte_gini": "IBGE (2010)",
    "unid_gini": "Índice de Gini",
    # Os 6 de economia (PR #126), quarteto copiado da linha real de Campina
    # Grande: `unid_` é o que faz o card sair em R$ ou US$.
    "nm_pib": "PIB",
    "valor_pib": "12908743000",
    "fonte_pib": "IBGE (2023)",
    "unid_pib": "R$",
    "nm_pib_capita": "PIB per capita",
    "valor_pib_capita": "30780.61",
    "fonte_pib_capita": "IBGE (2023)",
    "unid_pib_capita": "R$ por habitante",
    "nm_carga_tributaria": "Receita tributária municipal",
    "valor_carga_tributaria": "277942183.71",
    "fonte_carga_tributaria": "STN/FINBRA/SICONFI (2023)",
    "unid_carga_tributaria": "R$",
    "nm_exportacao": "Exportações",
    "valor_exportacao": "3560041.00",
    "fonte_exportacao": "SECEX (junho de 2026)",
    "unid_exportacao": "US$ FOB",
    "nm_importacao": "Importações",
    "valor_importacao": "10865532.00",
    "fonte_importacao": "SECEX (junho de 2026)",
    "unid_importacao": "US$ FOB",
    "nm_balanca": "Balança comercial",
    "valor_balanca": "-7305491.00",
    "fonte_balanca": "SECEX (junho de 2026)",
    "unid_balanca": "US$ FOB",
    "nm_asd": "Área suscetível à desertificação",
    "valor_asd": "590.55",
    "fonte_asd": "Xavier et al. (2019) e OCA",
    "unid_asd": "km²",
    "nm_esgotamento": "Domicílios ligados à rede geral ou pluvial",
    "valor_esgotamento": "86.62",
    "fonte_esgotamento": "IBGE (2022)",
    "unid_esgotamento": "Percentual de domicílios (%)",
    "nm_cisternas": "Cisternas e tecnologias sociais de acesso à água",
    "valor_cisternas": "2038",
    "fonte_cisternas": "SESAN (2025)",
    "unid_cisternas": "Tecnologias sociais",
    "nm_escolares": "Cisternas destinadas à atividade escolar",
    "valor_escolares": "14",
    "fonte_escolares": "SESAN (2025)",
    "unid_escolares": "Unidade(s)",
    # Educação segue o mesmo quarteto, só que o valor mora em `per_<base>`.
    "nm_fundamental_incom": "Fundamental incompleto ou sem instrução",
    "per_fundamental_incom": "32.62",
    "fonte_fundamental_incom": "IBGE (2022)",
    "unid_fundamental_incom": "Percentual da população (%)",
    "nm_superior_com": "Superior completo",
    "per_superior_com": "20.85",
    "fonte_superior_com": "IBGE (2022)",
    "unid_superior_com": "Percentual da população (%)",
    "nm_alfabetizada_indigena": "População indígena alfabetizada",
    "per_alfabetizada_indigena": "90.80",
    "fonte_alfabetizada_indigena": "IBGE (2022)",
    "unid_alfabetizada_indigena": (
        "Percentual da população indígena de 15 anos ou mais (%)"
    ),
    "nm_alfabetizada_quilombola": "População quilombola alfabetizada",
    "per_alfabetizada_quilombola": "0",
    "fonte_alfabetizada_quilombola": "IBGE (2022)",
    "unid_alfabetizada_quilombola": (
        "Percentual da população quilombola de 15 anos ou mais (%)"
    ),
}


def _por_nome(indicadores: list[dict]) -> dict[str, str]:
    return {item["nome"]: item["valor"] for item in indicadores}


def test_rotulo_fonte_e_rodape_vem_da_view_nao_do_codigo():
    # O ponto da migração: o card não repete em Python o que a view já diz.
    (card,) = [
        item
        for item in montar_indicadores_macrotema("demografia", CONTEXTO)
        if item["nome"] == "População residente"
    ]

    assert card["valor"] == "419.379"
    assert card["fonte"] == "Censo demográfico 2022 (IBGE, 2023)"
    assert card["rodape"] == "Pessoas residentes"


def test_indicadores_usam_valores_do_contexto():
    valores = _por_nome(
        montar_indicadores_macrotema("desenvolvimento-social", CONTEXTO)
    )

    assert valores["IDHM"] == "0,77"
    assert valores["Renda per capita"] == "R$ 630,03"
    assert valores["Índice de Gini"] == "0,58"


def test_afixo_monetario_percentual_e_de_area_vem_da_unidade():
    # `unid_` é texto livre: só as formas monetária, percentual e de área
    # viram marca no número (ver _afixos_da_unidade). Sem isso a renda per
    # capita sairia "630,03" e o esgotamento "86,62", números que enganam.
    assert _por_nome(
        montar_indicadores_macrotema("desenvolvimento-social", CONTEXTO)
    )["Renda per capita"] == "R$ 630,03"
    assert _por_nome(montar_indicadores_macrotema("saneamento", CONTEXTO))[
        "Domicílios ligados à rede geral ou pluvial"
    ] == "86,62%"
    assert _por_nome(montar_indicadores_macrotema("meio-ambiente", CONTEXTO))[
        "Área suscetível à desertificação"
    ] == "590,55 km²"


def test_cards_de_meio_ambiente_com_os_textos_reais_da_view():
    # Quartetos copiados de mv_indicadores (São José de Mipibu) depois de
    # db/2026-09-30-vw_indicadores.sql. Antes, `unid_` era "Extensão
    # territorial" e os cards saíam sem unidade; o fixture acima usa "km²",
    # que a view nunca mandou, e por isso não pegava o problema.
    contexto = {
        "nm_asd": "Área suscetível à desertificação",
        "valor_asd": "35.92",
        "fonte_asd": "Xavier et al. (2020) e OCA",
        "unid_asd": "Extensão territorial em km²",
        "nm_asd_avanço": "Variação da área suscetível à desertificação no município",
        "valor_asd_avanço": "-49.99",
        "fonte_asd_avanço": "Xavier et al. (2020) e OCA",
        "unid_asd_avanço": "Diferença entre 1991 e 2021, em km²",
        "nm_uc": "Quantidade de unidades de conservação",
        "valor_uc": "1",
        "fonte_uc": "CNUC (2025)",
        "unid_uc": "Unidade(s)",
        "nm_uc_area": "Área das unidades de conservação",
        "valor_uc_area": "42470.09",
        "fonte_uc_area": "CNUC (2025)",
        "unid_uc_area": "Extensão territorial (ha)",
        "nm_uc_pct": "Território municipal em unidades de conservação",
        "valor_uc_pct": "12.50",
        "fonte_uc_pct": "CNUC (2025)",
        "unid_uc_pct": "Percentual do território municipal (%)",
    }

    cards = {
        item["nome"]: item
        for item in montar_indicadores_macrotema("meio-ambiente", contexto)
    }

    assert cards["Área suscetível à desertificação"]["valor"] == "35,92 km²"
    assert cards[
        "Variação da área suscetível à desertificação no município"
    ]["valor"] == "-49,99 km²"
    assert cards["Território municipal em unidades de conservação"]["valor"] == "12,50%"
    # O card de área somava UCs inteiras e passava da área do município; saiu
    # da capa no lugar da fração do território (07/12/2026).
    assert "Área das unidades de conservação" not in cards
    assert cards["Quantidade de unidades de conservação"]["rodape"] == "Unidade(s)"


def test_educacao_le_o_valor_em_per_e_o_resto_do_quarteto_normalmente():
    # Regressão da quebra que motivou esta branch: os cards de educação
    # apontavam para `sem_instrucao_fund_incomp_per` & cia., nomes que a view
    # não tem desde a migração — os seis saíam vazios e o bloco inteiro sumia
    # da capa. Educação é a única base cujo valor está em `per_<base>` e não
    # em `valor_<base>`; rótulo e fonte vêm da view como em todo o resto.
    cards = {item["nome"]: item for item in montar_indicadores_macrotema(
        "educacao", CONTEXTO
    )}

    assert cards["Fundamental incompleto ou sem instrução"]["valor"] == "32,62%"
    assert cards["Superior completo"]["valor"] == "20,85%"
    assert cards["População indígena alfabetizada"]["valor"] == "90,80%"
    # A fonte é a da view, não uma string montada no código.
    assert cards["Superior completo"]["fonte"] == "IBGE (2022)"


def test_percentual_do_card_com_duas_casas_e_inteiro_sem_zeros():
    # A view manda "90.80", "5.50" e "0.00" (round(..., 2)). Como no texto, o
    # percentual sai com 2 casas ("5,50%", não "5,5%"), e o que termina em ,00
    # sai inteiro ("0%", "88%").
    valores = _por_nome(
        montar_indicadores_macrotema(
            "educacao",
            {
                **CONTEXTO,
                "per_fundamental_incom": "5.50",
                "per_superior_com": "0.00",
            },
        )
    )
    assert valores["Fundamental incompleto ou sem instrução"] == "5,50%"
    assert valores["Superior completo"] == "0%"
    assert valores["População indígena alfabetizada"] == "90,80%"


def test_indice_sem_unidade_continua_cortando_zeros():
    # Só percentuais ganham casas fixas: o IDHM segue com até 3 casas, sem
    # precisão falsa (0.770 -> "0,77").
    valores = _por_nome(
        montar_indicadores_macrotema(
            "desenvolvimento-social", {**CONTEXTO, "valor_idhm": "0.770"}
        )
    )
    assert valores[CONTEXTO["nm_idhm"]] == "0,77"


def test_alfabetizacao_some_quando_o_grupo_nao_existe_no_municipio():
    # per_alfabetizada_quilombola = 0 com pop_quilombola = 0 significa "não há
    # quilombolas aqui", não "nenhum é alfabetizado". Exibir "0%" seria uma
    # afirmação errada sobre o município.
    valores = _por_nome(montar_indicadores_macrotema("educacao", CONTEXTO))
    assert "População quilombola alfabetizada" not in valores

    com_grupo = _por_nome(
        montar_indicadores_macrotema(
            "educacao",
            {
                **CONTEXTO,
                "valor_pop_quilombola": "3008",
                "per_alfabetizada_quilombola": "79.84",
            },
        )
    )
    assert com_grupo["População quilombola alfabetizada"] == "79,84%"


def test_populacao_feminina_aparece_apesar_do_nome_irregular_na_view():
    # Regressão: a base é `pop_feminino` (valor_/fonte_/unid_), mas o rótulo na
    # view é `nm_pop_feminina`. Procurar `nm_pop_feminino` devolve None e o card
    # sumia da capa em silêncio — com o valor presente e o rótulo preenchido.
    # Não é dado faltando no banco; é nome de coluna divergente (ver
    # _ROTULO_IRREGULAR em utils/cover.py).
    valores = _por_nome(montar_indicadores_macrotema("demografia", CONTEXTO))

    assert valores["População feminina"] == "220.966"


def test_base_sem_rotulo_na_view_nao_vira_card():
    # Nenhum texto de card mora no código: sem `nm_<base>` o card não existe,
    # mesmo havendo valor. A ausência na capa é o sinal de que falta preencher
    # a coluna no banco — preencher daqui esconderia o buraco.
    valores = _por_nome(
        montar_indicadores_macrotema(
            "demografia", {**CONTEXTO, "nm_pop_indigena": None}
        )
    )

    assert "População indígena" not in valores


def test_indicador_sem_valor_no_banco_e_omitido():
    indicadores = montar_indicadores_macrotema(
        "meio-ambiente", {**CONTEXTO, "valor_asd": None}
    )

    nomes = {item["nome"] for item in indicadores}
    assert "Área suscetível à desertificação" not in nomes
    assert all(item["valor"] for item in indicadores)


def test_sem_contexto_nao_inventa_indicador():
    assert montar_indicadores_macrotema("saneamento") == []
    assert montar_indicadores_macrotema("saneamento", {}) == []


def test_saude_le_os_seis_indicadores_da_view():
    # Saúde ficou sem nenhum card desde a migração da view; as seis colunas
    # existem e são as do catálogo de big numbers.
    contexto = {
        **CONTEXTO,
        "nm_nascidos": "Nascidos vivos",
        "valor_nascidos": "5693",
        "fonte_nascidos": "DATASUS (2025)",
        "unid_nascidos": "Nascidos vivos",
        "nm_mortalidade_infantil": "Mortalidade infantil",
        "valor_mortalidade_infantil": "10.36",
        "fonte_mortalidade_infantil": "DATASUS (2025)",
        "unid_mortalidade_infantil": "Óbitos infantis por mil nascidos vivos",
    }

    cards = {item["nome"]: item for item in montar_indicadores_macrotema(
        "saude", contexto
    )}

    assert cards["Nascidos vivos"]["valor"] == "5.693"
    assert cards["Mortalidade infantil"]["valor"] == "10,36"
    assert cards["Mortalidade infantil"]["fonte"] == "DATASUS (2025)"


def test_sexto_card_de_saude_le_clinicas_da_view():
    contexto = {
        "nm_clinica_centro_especialidade": "Clínicas ou Centros de especialidade",
        "valor_clinica_centro_especialidade": "210",
        "fonte_clinica_centro_especialidade": "CNES (2025)",
        "unid_clinica_centro_especialidade": "Unidade(s)",
    }

    cards = montar_indicadores_macrotema("saude", contexto)

    assert [c["nome"] for c in cards] == ["Clínicas ou Centros de especialidade"]
    assert cards[0]["valor"] == "210"
    assert cards[0]["fonte"] == "CNES (2025)"


def test_economia_renda_nao_mostra_renda_capita_nem_gini():
    # O Doc de economia pede só 6 indicadores (PIB, PIB per capita, Receita
    # tributária, Exportação, Importação, Balança comercial); Renda per capita
    # e Índice de Gini pertencem a desenvolvimento-social, não aqui — senão o
    # mesmo número aparece em dois macrotemas.
    valores = _por_nome(montar_indicadores_macrotema("economia-renda", CONTEXTO))

    assert "Renda per capita" not in valores
    assert "Índice de Gini" not in valores


def test_economia_renda_mostra_os_6_indicadores_da_view():
    valores = _por_nome(montar_indicadores_macrotema("economia-renda", CONTEXTO))

    assert valores["PIB"] == "R$ 12.908.743.000"
    assert valores["PIB per capita"] == "R$ 30.780,61"
    assert valores["Receita tributária municipal"] == "R$ 277.942.183,71"
    assert valores["Exportações"] == "US$ 3.560.041"
    assert valores["Importações"] == "US$ 10.865.532"
    assert valores["Balança comercial"] == "US$ -7.305.491"


def test_economia_le_o_mes_de_referencia_do_secex_direto_da_view():
    # O mês do SECEX muda a cada carga. Fixar "SECEX" no código deixaria o
    # relatório do mês seguinte desatualizado — era o que `fonte_coluna` (#126)
    # resolvia caso a caso e que ler `fonte_<base>` da view agora faz por
    # padrão, para todos os cards.
    contexto = {**CONTEXTO, "fonte_exportacao": "SECEX (março de 2027)"}
    fontes = {
        item["nome"]: item["fonte"]
        for item in montar_indicadores_macrotema("economia-renda", contexto)
    }

    assert fontes["Exportações"] == "SECEX (março de 2027)"
    assert fontes["PIB"] == "IBGE (2023)"


def test_economia_sem_fonte_na_view_nao_inventa_texto_fixo():
    # Mudança de comportamento em relação à #126: não existe mais fallback
    # para um "SECEX" fixo no código. Sem `fonte_<base>`, o card sai com fonte
    # vazia — a lacuna fica visível na capa em vez de ser mascarada por um
    # texto que o banco não confirmou.
    contexto = {**CONTEXTO, "fonte_exportacao": None}
    fontes = {
        item["nome"]: item["fonte"]
        for item in montar_indicadores_macrotema("economia-renda", contexto)
    }

    assert fontes["Exportações"] == ""


def test_indicadores_diferem_entre_macrotemas():
    nomes_hidraulica = {
        item["nome"] for item in montar_indicadores_macrotema("hidraulica", CONTEXTO)
    }
    nomes_educacao = {
        item["nome"] for item in montar_indicadores_macrotema("educacao", CONTEXTO)
    }

    assert nomes_hidraulica
    assert nomes_educacao
    assert nomes_hidraulica.isdisjoint(nomes_educacao)


def test_icone_do_macrotema_e_usado_quando_o_indicador_nao_define_um():
    # "Receita tributária municipal" não tem ícone próprio no catálogo, então
    # cai no ícone do macrotema recebido.
    indicadores = montar_indicadores_macrotema(
        "economia-renda", CONTEXTO, macrotema_icone="wrench"
    )

    por_nome = {item["nome"]: item for item in indicadores}
    assert por_nome["Receita tributária municipal"]["icone"] == "wrench"


def test_cisternas_tem_icone_por_finalidade():
    contexto = dict(CONTEXTO)
    for base in ("abastecimento_humano", "irrigacao"):
        contexto[f"nm_{base}"] = base
        contexto[f"valor_{base}"] = "10"
        contexto[f"fonte_{base}"] = "SESAN (2025)"
        contexto[f"unid_{base}"] = "Unidades"
    indicadores = montar_indicadores_macrotema(
        "hidraulica", contexto, macrotema_icone="wrench"
    )

    assert [item["icone"] for item in indicadores] == [
        "cisternas",
        "cisterna_1_agua",
        "cisterna_2_agua",
        "cisterna_escolar",
    ]


def test_capa_de_hidraulica_inclui_cisternas_escolares():
    indicadores = montar_indicadores_macrotema(
        "hidraulica", CONTEXTO, macrotema_icone="wrench"
    )

    escolar = next(i for i in indicadores if i["valor"] == "14")
    assert escolar["nome"] == "Cisternas destinadas à atividade escolar"
    assert escolar["rodape"] == "Unidade(s)"
    assert escolar["icone"] == "cisterna_escolar"


def test_indicador_com_icone_proprio_nao_usa_o_icone_do_macrotema():
    # "Domicílios ligados à rede geral ou pluvial" (base "esgotamento") tem
    # ícone dedicado no catálogo (ver _ICONE_POR_BASE) e não deve cair no
    # ícone genérico do macrotema, mesmo quando este é passado explicitamente.
    indicadores = montar_indicadores_macrotema(
        "saneamento", CONTEXTO, macrotema_icone="wrench"
    )

    por_nome = {item["nome"]: item for item in indicadores}
    assert (
        por_nome["Domicílios ligados à rede geral ou pluvial"]["icone"]
        == "esgoto"
    )


def test_catalogo_e_so_a_ordem_das_bases_da_view():
    # Nenhum rótulo, fonte ou unidade mora mais no código: o catálogo só diz
    # quais indicadores entram em cada macrotema e em que ordem.
    for specs in INDICADORES_POR_MACROTEMA.values():
        assert specs
        for base in specs:
            assert isinstance(base, str) and base


def test_score_usa_a_linha_do_tema_correspondente():
    score_demografia = montar_score_macrotema({"score_geral": "4,20"})
    score_saude = montar_score_macrotema({"score_geral": "1,80"})

    assert score_demografia["valor"] == "4,20"
    assert score_saude["valor"] == "1,80"


def test_score_usa_fallback_quando_coluna_ausente():
    score = montar_score_macrotema({})

    assert score["valor"] == "3,66"
    assert score["maximo"] == "5"


def test_percentual_sem_marcador_na_unidade_ganha_sufixo():
    # Rótulos reais da view (db/2026-09-30-vw_indicadores.sql), sem "(%)".
    contexto = {
        "nm_fundamental_incom": "Fundamental incompleto ou sem instrução",
        "per_fundamental_incom": "44.58",
        "unid_fundamental_incom": "Percentual da população",
        "nm_esgotamento": "Domicílios ligados à rede geral ou pluvial",
        "valor_esgotamento": "86.62",
        "unid_esgotamento": "Percentual de domicílios",
    }

    assert _por_nome(montar_indicadores_macrotema("educacao", contexto))[
        "Fundamental incompleto ou sem instrução"
    ] == "44,58%"
    assert _por_nome(montar_indicadores_macrotema("saneamento", contexto))[
        "Domicílios ligados à rede geral ou pluvial"
    ] == "86,62%"


def test_card_sem_dado_nao_ganha_unidade():
    contexto = {
        "nm_asd": "Área suscetível à desertificação",
        "valor_asd": "Não há dados",
        "fonte_asd": "Xavier et al. (2020) e OCA",
        "unid_asd": "Extensão territorial em km²",
    }

    cards = montar_indicadores_macrotema("meio-ambiente", contexto)

    assert cards[0]["valor"] == "Não há dados"


# Cards do bloco "Panorama de indicadores" do Doc estadual (11/11/2026): rótulo do
# Doc, valor da linha da matview estadual.
PANORAMA_ESTADUAL = [
    CardDoPanorama("População residente", "demografia.$uf_pop_total_2022"),
    CardDoPanorama("População quilombola", "demografia.$uf_pop_qui"),
    CardDoPanorama("Campo que a matview não tem", "demografia.$uf_campo_inexistente"),
]


def test_cards_do_doc_resolvem_o_valor_e_escolhem_o_icone_pelo_campo():
    cards = montar_indicadores_do_doc(
        PANORAMA_ESTADUAL, {"uf_pop_total_2022": 3974687, "uf_pop_qui": 16765}, "demografia", "people"
    )

    assert cards[0] == {
        "nome": "População residente",
        "fonte": "",
        "valor": "3.974.687",
        "rodape": "",
        "icone": "populacao_residente",
    }
    assert cards[1]["icone"] == "populacao_quilombola"


def test_card_do_doc_sem_valor_no_contexto_sai_da_capa():
    cards = montar_indicadores_do_doc(PANORAMA_ESTADUAL, {"uf_pop_total_2022": 3974687}, "demografia")

    assert [card["nome"] for card in cards] == ["População residente"]


def test_cards_de_educacao_do_doc_tem_icone_proprio_e_percentual_com_formato():
    # Valores com `:2%`, como o Doc precisa escrever para o card sair com "%".
    panorama = [
        CardDoPanorama("Taxa de alfabetização", "educacao.$uf_alfabetizado_per:2%"),
        CardDoPanorama("Fundamental incompleto ou sem instrução", "educacao.$uf_sem_instr_per_2022:2%"),
        CardDoPanorama("Superior completo", "educacao.$uf_sup_comp_per:2%"),
    ]
    contexto = {"uf_alfabetizado_per": 84.04, "uf_sem_instr_per_2022": 47.49, "uf_sup_comp_per": 14.51}

    cards = montar_indicadores_do_doc(panorama, contexto, "educacao", "book")

    assert [(card["valor"], card["icone"]) for card in cards] == [
        # Com o "book" do tema o card saía preto, o único do Panorama (16/11/2026).
        ("84,04%", "reducao_alfabetizados"),
        ("47,49%", "fundamental_incompleto"),
        ("14,51%", "superior_completo"),
    ]


def test_cards_de_saude_do_doc_usam_os_icones_das_bases_municipais():
    panorama = [
        CardDoPanorama("Nascidos vivos", "saude.$uf_nascidos"),
        CardDoPanorama("Mortalidade infantil", "saude.$uf_mortalidade_2025:2"),
        CardDoPanorama("Unidades Básicas de Saúde", "saude.$uf_ubs_total"),
    ]
    contexto = {"uf_nascidos": 50711, "uf_mortalidade_2025": 12.3234, "uf_ubs_total": 1667}

    cards = montar_indicadores_do_doc(panorama, contexto, "saude", "health")

    assert [(card["valor"], card["icone"]) for card in cards] == [
        ("50.711", "nascidos_vivos"),
        ("12,32", "mortalidade_infantil"),
        ("1.667", "unidades_basicas"),
    ]


def test_card_do_doc_em_moeda_nao_e_confundido_com_campo_sem_valor():
    # Regressão (11/11/2026): o teste antigo era um `$` qualquer no valor, e todos os
    # cards de Economia ("R$ …", "US$ …") sumiam da capa.
    panorama = [
        CardDoPanorama("PIB", "R$ economia.$uf_pib_2023:2 economia.$uf_pib_unid_2023"),
        CardDoPanorama("Saldo da balança comercial", "US$ economia.$uf_valor_balanca1_dado"),
        CardDoPanorama("Campo com espaço depois do $", "educacao.$ uf_seg_nivel_per"),
    ]
    contexto = {
        "uf_pib_2023": 96.96,
        "uf_pib_unid_2023": "bilhões",
        "uf_valor_balanca1_dado": -17551669,
        "uf_seg_nivel_per": 26.31,
    }

    cards = montar_indicadores_do_doc(panorama, contexto, "economia-renda")

    assert [card["valor"] for card in cards] == ["R$ 96,96 bilhões", "US$ -17.551.669"]


def test_legenda_do_card_vira_fonte_e_rodape():
    cards = montar_indicadores_do_doc(
        [
            CardDoPanorama(
                "Domicílios com coleta de lixo",
                "infraestrutura.$uf_coleta_2022:2%",
                "IBGE Censo 2022 • coleta direta e em caçamba",
            )
        ],
        {"uf_coleta_2022": 91.234},
        "saneamento",
    )

    assert (cards[0]["valor"], cards[0]["fonte"], cards[0]["rodape"]) == (
        "91,23%",
        "IBGE Censo 2022",
        "coleta direta e em caçamba",
    )


def test_cards_de_seguranca_hidrica_do_doc_usam_os_icones_das_cisternas():
    cards = montar_indicadores_do_doc(
        [
            CardDoPanorama("Cisternas e outras tecnologias sociais", "seg_hidrica.$uf_total_2025"),
            CardDoPanorama("Atividades escolares", "seg_hidrica.$uf_escolares_qtd"),
        ],
        {"uf_total_2025": 123556, "uf_escolares_qtd": 1097},
        "hidraulica",
        "drop",
    )

    assert [(card["valor"], card["icone"]) for card in cards] == [
        ("123.556", "cisternas"),
        ("1.097", "cisterna_escolar"),
    ]


def test_cards_de_meio_ambiente_do_doc_usam_os_icones_das_bases_municipais():
    cards = montar_indicadores_do_doc(
        [
            CardDoPanorama("Área suscetível à desertificação", "ambiente.$uf_asd_2021:2 km²"),
            CardDoPanorama("UCs de Proteção Integral", "ambiente.$uf_n_protecao_pi"),
        ],
        {"uf_asd_2021": 51947.37, "uf_n_protecao_pi": 12},
        "meio-ambiente",
        "leaf",
    )

    assert [(card["valor"], card["icone"]) for card in cards] == [
        ("51.947,37 km²", "desertificacao"),
        ("12", "protecao_integral"),
    ]


def test_balanca_do_doc_estadual_com_c_cedilha_tem_icone_proprio():
    # Regressão (17/11/2026): o nome da coluna tem ç e a busca do campo parava em
    # `valor_balan`, então o card caía no ícone do tema.
    cards = montar_indicadores_do_doc(
        [CardDoPanorama("Saldo da balança comercial", "US$ economia.$uf_valor_balança1:2")],
        {"uf_valor_balança1": 1234.5},
        "economia-renda",
        "dollar",
    )

    assert cards[0]["icone"] == "balanca"


def test_campos_do_doc_de_area_tem_icone_proprio():
    cards = montar_indicadores_do_doc(
        [
            CardDoPanorama("Saldo da balança comercial", "US$ economia.$area_valor_balanca1_abs"),
            CardDoPanorama("Área abrangida por UCs", "ambiente.$area_area_uc_ha:2 ha"),
            CardDoPanorama("Alfabetização indígena e quilombola", "educacao.$area_alfab_ind_qui_txt"),
        ],
        {"area_valor_balanca1_abs": 10, "area_area_uc_ha": 20, "area_alfab_ind_qui_txt": "80%"},
        "area",
        "chart",
    )

    assert [card["icone"] for card in cards] == [
        "balanca",
        "area_conservacao",
        "indigena_alfabetizada",
    ]


def test_alfabetizacao_indigena_e_quilombola_curta_da_area_nao_cai_no_icone_do_tema():
    # Regressão de 23/11/2026: o Doc de área trocou para o campo curto, e o card saía
    # com o ícone do tema (preto).
    cards = montar_indicadores_do_doc(
        [
            CardDoPanorama(
                "Alfabetização indígena e quilombola", "educacao.$area_alfab_ind_qui_curto_txt"
            )
        ],
        {"area_alfab_ind_qui_curto_txt": "80,80% e 77,22%"},
        "educacao",
        "book",
    )

    assert cards[0]["valor"] == "80,80% e 77,22%"
    assert cards[0]["icone"] == "indigena_alfabetizada"


def test_card_com_valor_fixo_no_doc_escolhe_o_icone_pelo_rotulo():
    # O Doc de Desenvolvimento Social da área digita as medianas, sem `$campo`.
    panorama = [
        CardDoPanorama("Mediana do IDHM municipal", "0,588"),
        CardDoPanorama("Mediana do IDHM Educação", "0,483"),
        CardDoPanorama("Mediana do IDHM Longevidade", "0,758"),
        CardDoPanorama("Mediana do IDHM Renda", "0,559"),
        CardDoPanorama("Mediana da renda per capita municipal", "R$ 259,30"),
        CardDoPanorama("Mediana dos Ginis municipais", "0,52"),
    ]

    cards = montar_indicadores_do_doc(panorama, {}, "desenvolvimento-social", "social")

    assert [card["icone"] for card in cards] == [
        "idhm",
        "idhm_educacao",
        "idhm_longevidade",
        "idhm_renda",
        "social",
        "gini",
    ]


def test_campo_fora_do_mapa_e_sem_rotulo_conhecido_fica_com_o_icone_do_tema():
    cards = montar_indicadores_do_doc(
        [CardDoPanorama("PIB", "R$ economia.$uf_pib_2023:2")], {"uf_pib_2023": 96.96}, "economia-renda", "dollar"
    )

    assert cards[0]["icone"] == "dollar"


# Fonte do card com placeholder (Doc de economia de área, 23/11/2026).

def _card_da_balanca(legenda: str, contexto: dict) -> dict:
    card = CardDoPanorama("Exportações", "US$ economia.$area_valor_exp", legenda)
    return montar_indicadores_do_doc([card], {"area_valor_exp": 798, **contexto}, "economia-renda")[0]


def test_fonte_por_extenso_sai_como_esta_no_doc():
    card = _card_da_balanca("SECEX (agosto de 2026) • Dólares FOB", {})
    assert (card["fonte"], card["rodape"]) == ("SECEX (agosto de 2026)", "Dólares FOB")


def test_fonte_com_placeholder_e_resolvida_com_ano_sem_milhar():
    card = _card_da_balanca(
        "SECEX (economia.$area_balanca_mes_final de economia.$area_balanca_ano) • Dólares FOB",
        {"area_balanca_mes_final": "agosto", "area_balanca_ano": 2026},
    )
    assert (card["fonte"], card["rodape"]) == ("SECEX (agosto de 2026)", "Dólares FOB")


def test_fonte_com_campo_sem_valor_fica_vazia_e_o_card_continua():
    card = _card_da_balanca("SECEX (economia.$area_inexistente) • Dólares FOB", {})
    assert (card["fonte"], card["valor"], card["rodape"]) == ("", "US$ 798", "Dólares FOB")
