import math
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from utils.formatting import coerce_para_float, formatar_numero_ptbr

_MARCADOR_CAMPO_CONDICIONAL = re.compile(r"(?:[A-Za-z_][\w-]*\.)?\$([A-Za-z_][\w]*)")

# Regras que o parser descarta ou lê diferente do escrito não quebram nada: o
# parágrafo some ou sai no município errado, sem aviso. Foi a causa mais cara
# das revisões editoriais (Demografia, 28-29/09/2026: parágrafo de famílias
# repetido em 499 municípios por um "for menor $campo" sem "que"). Os
# avaliadores registram aqui o que não entenderam; só conferir_condicoes() liga
# a coleta, então o relatório não paga nada por isso.
_PROBLEMAS_CONDICAO: ContextVar[list[str] | None] = ContextVar("_PROBLEMAS_CONDICAO", default=None)


def _registrar_problema(motivo: str) -> None:
    problemas = _PROBLEMAS_CONDICAO.get()
    if problemas is not None and motivo not in problemas:
        problemas.append(motivo)


# Qual versão ("Para quando ...:" ou a variante do Gini) liberou o próprio bloco,
# na ordem em que aparecem no texto. Mesmo esquema de _PROBLEMAS_CONDICAO: só o
# laboratório liga a coleta (registrar_versoes), o relatório não paga nada.
_VERSOES: ContextVar[list[tuple[str, bool]] | None] = ContextVar("_VERSOES", default=None)


@contextmanager
def registrar_versoes() -> Iterator[list[tuple[str, bool]]]:
    """Coleta (condição, disparou) de cada versão que interpretar_blocos_condicionais
    avaliar dentro do `with`."""
    versoes: list[tuple[str, bool]] = []
    token = _VERSOES.set(versoes)
    try:
        yield versoes
    finally:
        _VERSOES.reset(token)


def _registrar_versao(condicao: str, disparou: bool) -> None:
    versoes = _VERSOES.get()
    if versoes is not None:
        versoes.append((condicao, disparou))


def _resto_do_trecho(trecho: str) -> str:
    """O trecho depois de um $campo sem o fecho da regra (", então") e sem o
    "e" que liga ao próximo campo: o que sobra é a comparação escrita."""
    resto = re.sub(r"[\s,]*(?:ent[ãa]o)?[\s,]*$", "", trecho.strip())
    return re.sub(r"\s+e$", "", resto).strip()


# Um $campo logo depois destas palavras é o outro lado de uma comparação entre
# campos, não uma comparação própria sem operador.
_FIM_DE_OPERADOR = re.compile(r"(?:menor|maior|igual\s+a|diferente\s+de|que|=)$")

_ALIASES_NAMESPACE = {
    "demografia": {"demografia", "demo"},
    "economia-renda": {"economia-renda", "economia"},
    "hidraulica": {"hidraulica", "seg_hidrica"},
    "saneamento": {"saneamento", "infraestrutura"},
    "meio-ambiente": {"meio-ambiente", "ambiente"},
    "desenvolvimento-social": {"desenvolvimento-social", "desen_social"},
    "instrumentos-sudene": {"instrumentos-sudene", "instrsudene", "sudene"},
}


# Cada operador é tentado nessa ordem contra o trecho de texto que segue um
# "$campo" na condição; a ordem importa porque frases mais específicas (ex.:
# "maior ou igual a") contêm substrings de frases mais genéricas (ex.: "igual
# a") e precisam ser checadas antes. Os grupos capturados são os
# limites/limiares usados pela função de teste — aceitam decimal com vírgula
# (ex.: "maior ou igual a 0,5", usado no Gini) porque `\d+` sozinho truncava
# pro inteiro antes da vírgula (bug real: "menor que 0,5" virava "menor que
# 0", esvaziando a Síntese de desenvolvimento social pra qualquer Gini > 0).
_NUMERO_EDITORIAL = r"(\d+(?:[.,]\d+)?)"
_OPERADORES_EDITORIAIS: list[tuple[re.Pattern, object]] = [
    (re.compile(rf"de\s+{_NUMERO_EDITORIAL}\s+a\s+{_NUMERO_EDITORIAL}"), lambda v, a, b: a <= v <= b),
    (re.compile(rf"entre\s+{_NUMERO_EDITORIAL}\s+e\s+{_NUMERO_EDITORIAL}"), lambda v, a, b: a <= v <= b),
    # "maior E igual a" também aparece no Doc (não só "maior OU igual a") —
    # mesma variante que _CONDICAO_GINI já aceitava, mas esta condição cai no
    # caminho genérico (tem "$campo" na expressão) e nunca chegava lá.
    (re.compile(rf"maior\s+(?:e|ou)\s+igual\s+a\s+{_NUMERO_EDITORIAL}"), lambda v, n: v >= n),
    (re.compile(rf"menor\s+(?:e|ou)\s+igual\s+a\s+{_NUMERO_EDITORIAL}"), lambda v, n: v <= n),
    (re.compile(rf"maior\s+que\s+{_NUMERO_EDITORIAL}"), lambda v, n: v > n),
    (re.compile(rf"menor\s+que\s+{_NUMERO_EDITORIAL}"), lambda v, n: v < n),
    (re.compile(rf"diferente\s+de\s+{_NUMERO_EDITORIAL}"), lambda v, n: v != n),
    (re.compile(rf"igual\s+a\s+{_NUMERO_EDITORIAL}"), lambda v, n: v == n),
    # Variante simbólica de "igual a N" (ex.: "for = 0"); não conflita com
    # ">="/">" porque essas formas só aparecem nas condições de rua, tratadas
    # à parte por _avaliar_condicao_demografia antes de chegar aqui.
    (re.compile(rf"(?<![<>!])=\s*{_NUMERO_EDITORIAL}"), lambda v, n: v == n),
]

# Variante "campo A for <operador> campo B": os operadores acima exigem um
# número literal, então não casam quando o outro lado também é "$campo".
# menor/maior que entram com a revisão de Demografia de 28/09/2026 ("bolsaf
# menor que familias" separa "algumas" de "todas" beneficiárias).
_OPERADORES_CAMPO_A_CAMPO: list[tuple[re.Pattern, object]] = [
    (re.compile(r"diferente\s+de\s*$"), lambda a, b: a != b),
    (re.compile(r"igual\s+a\s*$"), lambda a, b: a == b),
    (re.compile(r"menor\s+que\s*$"), lambda a, b: a < b),
    (re.compile(r"maior\s+que\s*$"), lambda a, b: a > b),
]


# Campos de texto da view que carregam número + unidade por extenso, como
# "12,2 pontos percentuais" ou "0 ponto percentual" (var_coleta_pp,
# var_esgoto_pp). `coerce_para_float` só entende "12,2", então o sufixo
# derrubava o valor para 0 e invertia condições do tipo "diferente de 0": o
# relatório afirmava "valor igual ao registrado em 2010" num município que
# variou 12,2 p.p. Extrai o número que abre a string; texto sem número algum
# (ex.: "crescimento") continua caindo no default de quem chama.
_NUMERO_NO_INICIO = re.compile(r"^\s*(-?\d+(?:[.,]\d+)?)")


def _numero_do_campo(valor: object) -> float | None:
    """Valor do campo como número, aceitando texto com unidade por extenso.
    Devolve None quando não há número nenhum na string."""
    if isinstance(valor, str):
        match = _NUMERO_NO_INICIO.match(valor)
        if not match:
            return None
        valor = match.group(1)
    return coerce_para_float(valor, default=None)


# Campos que são rótulo, não número (ex.: instrsudene.$analise1_... = "crescimento",
# $qtdprograma1 = "FNE PNMPO"). Só "igual a"/"diferente de" valem para eles: "maior
# que" entre palavras compararia ordem alfabética.
# Âncora no início também: só com "$", "maior ou igual a" casava pelo final e
# virava igualdade entre os rótulos (revisão do PR, 06/11/2026).
_OPERADOR_DE_TEXTO = re.compile(r"^\s*(?:for\s+)?(?P<operador>igual\s+a|diferente\s+de)\s*$")
# O literal é comparado com o valor da view caractere a caractere: aspas
# ("manutenção") ou pontuação final (manutenção.) nunca batem, e o parágrafo
# sumiria em todos os municípios. Sem aceitá-los aqui, a regra cai no avaliador
# numérico e conferir_condicoes() continua avisando "não reconhecida" (revisão
# do PR de condições de texto, 06/11/2026).
_COMPARACAO_COM_TEXTO = re.compile(
    r"^\s*for\s+(?P<operador>igual\s+a|diferente\s+de)\s+"
    r"(?P<texto>[^\d\s$\-\"'“”‘’«».,;!?](?:[^$\"'“”‘’«».;!?]|[.;!?](?=\w))*?)(?<!,)"
    r"\s*(?:,?\s*ent[ãa]o)?\s*:?\s*$"
)
# Número por extenso não é rótulo: o campo é numérico, a comparação de texto
# daria sempre falso e calada. Fica "não reconhecida", como antes do PR.
_NUMERO_POR_EXTENSO = frozenset({
    "zero", "um", "uma", "dois", "duas", "três", "tres",
    "quatro", "cinco", "seis", "sete", "oito", "nove", "dez",
})


def _comparacao_com_texto(expressao: str) -> tuple[str, re.Match] | None:
    """O $campo e a comparação quando a expressão é "$campo for igual a/diferente
    de <rótulo>"; None nos outros casos.

    Único lugar que decide se uma expressão compara com texto: _tipo_do_fator
    classifica e _avaliar_comparacao_com_texto avalia por aqui, para os dois não
    discordarem quando a regra mudar (revisão do PR, 06/11/2026).

    >>> _comparacao_com_texto("$a for igual a empate")[1].group("texto")
    'empate'
    """
    campos = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(expressao))
    if len(campos) != 1:
        return None
    comparacao = _COMPARACAO_COM_TEXTO.match(expressao[campos[0].end():].casefold())
    if not comparacao or comparacao.group("texto") in _NUMERO_POR_EXTENSO:
        return None
    return campos[0].group(1), comparacao


def _texto_normalizado(valor: object) -> str | None:
    """O valor como rótulo comparável (sem caixa e sem espaço sobrando: a view
    devolve $qtdprograma1 com espaços à direita). None quando é número ou falta
    o dado — ausência não pode virar "diferente de" nenhum texto."""
    if not isinstance(valor, str) or _campo_sem_dado(valor):
        return None
    if _numero_do_campo(valor) is not None:
        return None
    return " ".join(valor.split()).casefold() or None


def _comparar_textos(texto_a: str, texto_b: str, operador: str) -> bool:
    iguais = texto_a == texto_b
    return iguais if operador.startswith("igual") else not iguais


def _parse_operador_campo_a_campo(trecho: str):
    for padrao, atende in _OPERADORES_CAMPO_A_CAMPO:
        if padrao.search(trecho):
            return atende
    return None

# Campos onde `None` (sem dado) não pode virar zero — confundir os dois
# afirmaria algo que a fonte não garante (caso histórico de
# `demografia.$centro_pop`). Lista explícita: em outros campos, None==zero
# é o comportamento correto.
# `tend_sem_instr_per_dado` vem "sem dados" nos municípios sem Censo 2000
# (fundados depois de 2000); sem essa entrada, a condição de educação
# ("igual a 0") tratava a ausência de série histórica como "não houve
# mudança" (revisão editorial de Educação, 25/09/2026).
# `asd_per_2021` é NULL em Fernando de Noronha (sem classificação de aridez);
# como 0, o município recebia "nenhuma parte do território em área suscetível à
# desertificação" (revisão editorial de Meio Ambiente, 25/09/2026).
# A regra vale também em condição composta: a Síntese de meio ambiente cruza
# n_uc com asd_per_2021 numa condição só.
_CAMPOS_NULL_SENSIVEIS = {"centro_pop", "n_uc", "tend_sem_instr_per_dado", "asd_per_2021"}

# O parágrafo de Centro POP continua o último parágrafo de situação de rua
# emitido (famílias, pessoas ou o fallback "Não foram encontrados registros"),
# em vez de sair como <p> próprio. No Doc cada condicional precisa ficar
# separada por linha em branco, e mapear a frase de Centro POP dentro de cada
# combinação de rua multiplicaria as condicionais (pedido do conteúdo,
# 30/09/2026). Vale só para este campo.
_CAMPO_CONTINUA_PARAGRAFO_ANTERIOR = "centro_pop"
_TERMINA_EM_FRASE = re.compile(r"[.!?…]+[\"'”’)]*$")


# "[junta com o próximo]" no fim de um parágrafo do Doc: o próximo parágrafo que
# sair cola neste, em vez de virar <p> próprio (pedido da editoria, CAGED,
# 13/11/2026). A marca fica no parágrafo de cima, em cada versão dele, porque só
# assim dá pra saber se o de baixo tem a quem colar: quando nenhuma versão marcada
# saiu, o de baixo sai sozinho, não grudado no parágrafo que veio antes. Sem isso,
# juntar parágrafos com condições diferentes exigia uma versão por combinação.
_MARCADOR_JUNTA = re.compile(r"\s*\\?\[\s*junta com o pr[oó]ximo\s*\\?\]\s*$", re.IGNORECASE)


# "[bloco: nome]" (ou só "[bloco]") e "[fimbloco]", cada um numa linha própria:
# abrem e fecham um bloco de versões no TemaLab (decisões de 27/11/2026). O bloco é
# só da tela de edição; o relatório sai como se as linhas não existissem. O fim
# aceita "[fim bloco]" e "[fim do bloco]": escrito à mão de outro jeito, sairia cru.
_MARCADOR_BLOCO = re.compile(
    r"\s*\\?\[\s*(?:bloco\s*(?::[^\]]*)?|fim\s*(?:do\s*)?bloco\s*)\\?\]\s*", re.IGNORECASE
)


def _separar_marcador_junta(linha: str) -> tuple[str, bool]:
    sem_marcador = _MARCADOR_JUNTA.sub("", linha)
    return sem_marcador, sem_marcador != linha


# Mesma regra de legenda de renderer._LEGENDA_LINHA (renderer importa este módulo,
# então não dá para importar de lá).
_LEGENDA_FIGURA = re.compile(r"(?i)^figura\s+[A-Za-z]\s*[–-]")


def _emitir_paragrafo(resultado: list[str], texto: str, alvo: int | None) -> None:
    """Cola ``texto`` no parágrafo marcado ``alvo`` se nada saiu depois dele
    (só linhas em branco) e se ``texto`` é prosa — título sem ponto, legenda e
    item de lista ficam fora, como em renderer.unir_paragrafos_da_sintese.
    Senão, ``texto`` sai como parágrafo próprio."""
    limpo = texto.strip()
    if (
        alvo is not None
        and not any(linha.strip() for linha in resultado[alvo + 1 :])
        and _TERMINA_EM_FRASE.search(limpo)
        and not _LEGENDA_FIGURA.match(limpo)
        and not limpo.startswith(("-", "*", "•"))
        and _anexar_ao_ultimo_paragrafo(resultado, texto)
    ):
        return
    resultado.append(texto)


def _anexar_ao_ultimo_paragrafo(resultado: list[str], texto: str) -> bool:
    """Cola ``texto`` na última linha não vazia de ``resultado``.

    Só cola quando essa linha é prosa que fecha frase — título ``#!``,
    marcador de gráfico ou fragmento sem pontuação ficam intactos e o texto
    segue como parágrafo próprio (retorna False).
    """
    for indice in range(len(resultado) - 1, -1, -1):
        anterior = resultado[indice].strip()
        if not anterior:
            continue
        if not _TERMINA_EM_FRASE.search(anterior):
            return False
        del resultado[indice + 1 :]
        resultado[indice] = f"{anterior} {texto.strip()}"
        return True
    return False


def _normalizar_condicao_editorial(linha: str) -> str:
    # A exportação Markdown do Docs intercala negrito e escapa operadores e
    # underscores; o texto obtido diretamente da API já vem sem essas marcas.
    linha = re.sub(r"\\([_=>()])", r"\1", linha.strip())
    return linha.replace("**", "").replace("\u00a0", " ").strip()


def _avaliar_condicao_demografia(expressao: str, contexto: dict) -> bool | None:
    """Condições novas do documento de demografia, inclusive comparações de campos."""
    campos = _MARCADOR_CAMPO_CONDICIONAL.findall(expressao)
    if not campos:
        return None

    def valor(campo: str) -> float | None:
        if campo == "pop_rua_2022" and "pop_rua_2026" in contexto:
            return coerce_para_float(contexto.get(campo), default=None)
        bruto = _resolver_campo_com_alias(contexto, campo)
        return coerce_para_float(bruto, default=None)

    if "dif_etaria_09_60" in campos:
        # dif_etaria_09_60 é a magnitude (view e cálculo local); o sinal vem de
        # dif_etaria_09_60_dado = idosos - crianças. O Doc chama de "positivo" o
        # cenário com mais crianças, ou seja, _dado < 0.
        diferenca = valor("dif_etaria_09_60_dado")
        if diferenca is None:
            return False
        return diferenca < 0 if "positivo" in expressao else diferenca > 0

    # O Doc condiciona por $cres_pop ("for 0" / "for maior ou menor que 0"), não
    # só por $cres_pop_analise. Sem isso a condição caía no avaliador genérico,
    # que só entende "menor que 0": com a view mandando cres_pop em módulo
    # (#159), o parágrafo de dinâmica populacional sumia pra toda cidade.
    if "cres_pop_analise" in campos or "cres_pop" in campos:
        crescimento = valor("cres_pop")
        if crescimento is None:
            return False
        return crescimento != 0 if "maior ou menor" in expressao else crescimento == 0

    if not any(campo.startswith("pop_rua_") or campo == "pop_familias_rua_2026" for campo in campos):
        return None

    # Ausência de levantamento não significa zero pessoas.
    if any(valor(campo) is None for campo in campos):
        return False

    partes = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(expressao))
    # Cada trecho é avaliado mesmo depois de um falso, para conferir_condicoes()
    # ver a regra inteira; o resultado é o mesmo de sair no primeiro falso.
    atende_tudo = True
    trecho_anterior = ""
    for indice, match in enumerate(partes):
        campo = match.group(1)
        fim = partes[indice + 1].start() if indice + 1 < len(partes) else len(expressao)
        trecho = expressao[match.end():fim].casefold()
        lado_direito = bool(_FIM_DE_OPERADOR.search(_resto_do_trecho(trecho_anterior)))
        trecho_anterior = trecho
        atual = valor(campo)
        # O Doc escreve tanto "= $campo" quanto "for igual a $campo"; sem a
        # forma por extenso, a comparação caía no `continue` abaixo (não há
        # dígito no trecho) e era ignorada — "todas beneficiárias" batia pra
        # qualquer total de famílias. Os demais operadores entre campos vêm da
        # tabela compartilhada; antes, "menor que $campo" era ignorado em
        # silêncio e o parágrafo saía em todo município.
        atende = _parse_operador_campo_a_campo(trecho)
        if atende is None and re.search(r"=\s*$", trecho):
            atende = lambda a, b: a == b  # forma simbólica "= $campo"
        if indice + 1 < len(partes) and atende is not None:
            sem_familias = campo == "pop_familias_rua_2026" and atual == 0
            if sem_familias or not atende(atual, valor(partes[indice + 1].group(1))):
                atende_tudo = False
            continue
        operador = re.search(r"(?:for\s*)?(>=|>|=|maior\s+que|igual\s+a)?\s*(\d+)", trecho)
        if operador is None:
            # "X e Y for 0" aplica o mesmo limiar aos dois campos.
            trecho_final = expressao[partes[-1].end():].casefold()
            operador = re.search(r"(?:for\s*)?(>=|>|=|maior\s+que|igual\s+a)?\s*(\d+)", trecho_final)
        if operador is None:
            resto = _resto_do_trecho(trecho)
            if resto or not lado_direito:
                _registrar_problema(
                    f"${campo} {resto or '(sem comparação)'}: comparação não reconhecida, "
                    "o trecho é ignorado e a regra vale sem ele"
                )
            continue
        sinal, limite_texto = operador.groups()
        if re.search(r"\bmenor\b|\bdiferente\b|\bmaior\s+(?:e|ou)\s+igual", _resto_do_trecho(trecho)):
            _registrar_problema(
                f"${campo} {_resto_do_trecho(trecho)}: nas regras de situação de rua é lido como "
                f"\"{'maior que' if sinal in {'>', 'maior que'} else 'igual a'} {limite_texto}\""
            )
        limite = float(limite_texto)
        if sinal in {">", "maior que"} and not atual > limite:
            atende_tudo = False
        if sinal == ">=" and not atual >= limite:
            atende_tudo = False
        if sinal not in {">", ">=", "maior que"} and atual != limite:
            atende_tudo = False
    if not atende_tudo:
        return False
    # Uma condição diz "família recebe Bolsa Família = 0" sem marcador.
    return not (
        "família recebe bolsa família = 0" in expressao
        and valor("pop_rua_bolsaf_2026") != 0
    )


def _parse_operador_editorial(trecho: str):
    for padrao, atende in _OPERADORES_EDITORIAIS:
        match = padrao.search(trecho)
        if match:
            return atende, tuple(
                float(grupo.replace(",", ".")) for grupo in match.groups()
            )
    return None


# Separador das condições compostas do Doc: "<comparação> e <comparação>".
# Os textos das condicionais são curtos e não têm "e" em outro papel.
_CONJUNCAO = re.compile(r"(?i)\s+e\s+")

# vacina_meta/vacina_nao_meta trazem uma lista de nomes de vacina (ou o
# literal "todas"/"nenhuma" quando a lista é total/vazia) — texto, não
# número. O caminho numérico de _avaliar_condicao_editorial forçaria esses
# valores para 0.0 e "for todas"/"for nenhuma" nunca bateriam.
_CAMPOS_VACINA = {"vacina_meta", "vacina_nao_meta"}
_LITERAIS_VACINA = ("todas", "nenhuma")


def _avaliar_condicao_vacina(expressao: str, contexto: dict) -> bool | None:
    """Condições do Doc de saúde: "vacina_meta for todas" / "vacina_nao_meta
    for nenhuma", isoladas, combinadas entre si ou com outro campo via "e".
    Devolve None quando a expressão não menciona nenhum dos dois campos, para
    cair no caminho numérico. Uma parte sobre outro campo (não vacina_*) é
    delegada a esse mesmo caminho numérico, avaliada só para aquela parte —
    sem isso, a mistura caía inteira no numérico e forçava vacina_meta/
    vacina_nao_meta (texto) para 0.0, sempre reprovando em silêncio."""
    campos = set(_MARCADOR_CAMPO_CONDICIONAL.findall(expressao))
    if not campos & _CAMPOS_VACINA:
        return None

    for parte in _CONJUNCAO.split(expressao):
        matches = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(parte))
        if len(matches) != 1:
            return None
        campo = matches[0].group(1)
        if campo not in _CAMPOS_VACINA:
            if not _avaliar_condicao_editorial(matches, parte, contexto):
                return False
            continue
        trecho = parte[matches[0].end():].casefold()
        literal = next((lit for lit in _LITERAIS_VACINA if lit in trecho), None)
        if literal is None:
            return None
        valor = _resolver_campo_com_alias(contexto, campo)
        # Sem levantamento, o campo não é "igual" nem "diferente" do literal —
        # tratar None como "" faria "diferente de todas/nenhuma" bater sem
        # dado nenhum (relatório afirmaria situação mista sem evidência).
        if valor is None:
            return False
        valor_texto = str(valor).strip().casefold()
        igual = valor_texto == literal
        if "diferente" in trecho:
            if igual:
                return False
        elif not igual:
            return False
    return True


# "campo for (igual a) sem dados": o Doc de saneamento precisa de versões do
# parágrafo para municípios sem Censo 2000 (esgoto_rede_2000 = "sem dados").
# As comparações numéricas devolvem falso quando o campo não é número, então
# sem esta condição nenhuma versão casava e o município ficava sem texto.
# "for diferente de sem dados" é o contrário: as versões para quem tem o dado
# (Doc de 06/10, que compara 2010 com 2022 e precisa excluir quem não tem 2000).
_CONDICAO_SEM_DADOS = re.compile(
    r"\bfor\s+(?:igual\s+a\s+|(?P<diferente>diferente\s+de\s+))?sem\s+dados?\s*(?:,?\s*então)?\s*$"
)


def _campo_sem_dado(valor: object) -> bool:
    """None, NaN (fallback de CSV) ou o texto "sem dados", sem caixa."""
    if valor is None:
        return True
    if isinstance(valor, float) and math.isnan(valor):
        return True
    if not isinstance(valor, str):
        return False
    return valor.strip().casefold() in {"sem dados", "sem dado"}


def _avaliar_condicao_sem_dados(expressao: str, contexto: dict) -> bool | None:
    """Condições "campo for sem dados", isoladas ou compostas via "e". Devolve
    None quando nenhuma parte pede "sem dados", para cair nos outros caminhos.
    As demais partes seguem o caminho numérico, avaliadas cada uma por si."""
    partes = _CONJUNCAO.split(expressao)
    if not any(_CONDICAO_SEM_DADOS.search(parte.strip()) for parte in partes):
        return None
    for parte in partes:
        matches = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(parte))
        if not matches:
            return None
        sem_dados = _CONDICAO_SEM_DADOS.search(parte.strip())
        if sem_dados:
            if len(matches) != 1:
                return None
            sem_dado = _campo_sem_dado(_resolver_campo_com_alias(contexto, matches[0].group(1)))
            if sem_dado == bool(sem_dados.group("diferente")):
                return False
        elif not _avaliar_condicao_editorial(matches, parte, contexto):
            return False
    return True


def _avaliar_comparacao_com_texto(expressao: str, contexto: dict) -> bool | None:
    """Condição "campo for igual a/diferente de <palavras>" (Doc de Instrumentos
    da Sudene: "$analise1_qtdcontrato_2024_2025 for diferente de manutenção").
    Devolve None quando a expressão não tem essa forma. O texto é o que a view
    devolve, literal: "manutenção" e "uma manutenção" são rótulos diferentes."""
    encontrada = _comparacao_com_texto(expressao)
    if encontrada is None:
        return None
    campo, comparacao = encontrada
    valor = _texto_normalizado(_resolver_campo_com_alias(contexto, campo))
    if valor is None:
        return False
    literal = " ".join(comparacao.group("texto").split())
    return _comparar_textos(valor, literal, comparacao.group("operador"))


def _avaliar_comparacao_campo_a_campo(expressao: str, contexto: dict) -> bool | None:
    """Avalia UMA comparação "campo A for igual a/diferente de campo B".
    Devolve None quando o trecho não tem essa forma (dois campos e nada além
    do operador entre eles), para quem chama cair no caminho numérico."""
    matches = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(expressao))
    if len(matches) != 2:
        return None

    trecho_entre = expressao[matches[0].end():matches[1].start()].casefold()
    atende = _parse_operador_campo_a_campo(trecho_entre)
    if atende is None:
        return None
    # Um operador com número literal depois do segundo campo indica o formato
    # "campo A for X e campo B for Y", que é numérico, não campo-a-campo.
    if _parse_operador_editorial(expressao[matches[1].end():].casefold()) is not None:
        return None

    brutos = [_resolver_campo_com_alias(contexto, match.group(1)) for match in matches]
    textos = [_texto_normalizado(bruto) for bruto in brutos]
    operador_de_texto = _OPERADOR_DE_TEXTO.search(trecho_entre)
    if None not in textos and operador_de_texto:
        return _comparar_textos(*textos, operador_de_texto.group("operador"))

    valor_a, valor_b = (_numero_do_campo(bruto) for bruto in brutos)
    # Ausência de levantamento de um lado (ex.: sem_instr_2000 = "sem dados"
    # num município sem censo 2000) não pode virar 0 — o município passaria
    # a bater "diferente de" contra o valor real de 2022 só por falta de
    # dado, afirmando uma variação que a fonte não confirma.
    if valor_a is None or valor_b is None:
        return False

    return atende(valor_a, valor_b)


def _avaliar_condicao_editorial(
    matches: list[re.Match], expressao: str, contexto: dict
) -> bool:
    campos = [match.group(1) for match in matches]

    def numero_bruto(campo: str) -> float | None:
        return _numero_do_campo(_resolver_campo_com_alias(contexto, campo))

    def numero(campo: str) -> float:
        numero_do_campo = numero_bruto(campo)
        return 0.0 if numero_do_campo is None else numero_do_campo

    valores = [numero(campo) for campo in campos]

    # Condição composta: "campo A ... campo B e campo C ... campo D" (as
    # quatro versões do parágrafo de síntese do Doc de saneamento). Cada
    # comparação é avaliada por si e todas precisam passar. Só entra aqui se
    # TODAS as partes forem campo-a-campo; do contrário segue o caminho
    # numérico, que já cobre "campo A for X e campo B for Y".
    if len(matches) > 2:
        partes = _CONJUNCAO.split(expressao)
        if len(partes) > 1:
            avaliadas = [
                _avaliar_comparacao_campo_a_campo(parte, contexto) for parte in partes
            ]
            if all(resultado is not None for resultado in avaliadas):
                return all(avaliadas)

    # "campo A for igual a/diferente de campo B": dois marcadores e nada além
    # do operador entre eles — compara os dois valores resolvidos entre si,
    # em vez de cada campo contra um número literal.
    # Mesma regra de _avaliar_comparacao_campo_a_campo (operador de número
    # literal depois do segundo campo = formato "campo A for X e campo B for Y";
    # sem dado de um lado = regra não vale), num lugar só.
    if len(matches) == 2:
        campo_a_campo = _avaliar_comparacao_campo_a_campo(expressao, contexto)
        if campo_a_campo is not None:
            return campo_a_campo

    operadores = []
    for indice, match in enumerate(matches):
        fim = matches[indice + 1].start() if indice + 1 < len(matches) else len(expressao)
        trecho = expressao[match.end():fim].casefold()
        operadores.append(_parse_operador_editorial(trecho))
        if "maior ou menor" in trecho:
            _registrar_problema(
                f"${campos[indice]} {_resto_do_trecho(trecho)}: \"maior ou menor\" é lido como \"menor que\""
            )
        elif operadores[-1] is None and _resto_do_trecho(trecho):
            _registrar_problema(
                f"${campos[indice]} {_resto_do_trecho(trecho)}: comparação não reconhecida"
                + ("" if any(operadores) or indice + 1 < len(matches) else ", a regra nunca vale")
            )
    if not any(operadores) and not _PROBLEMAS_CONDICAO.get():
        _registrar_problema("nenhuma comparação reconhecida, a regra nunca vale")
    operador_compartilhado = next((op for op in reversed(operadores) if op), None)
    operadores = [op or operador_compartilhado for op in operadores]

    def atende(valor: float, operador) -> bool:
        if operador is None:
            return False
        funcao, argumentos = operador
        return funcao(valor, *argumentos)

    return all(atende(valor, operador) for valor, operador in zip(valores, operadores))


_CONDICAO_GINI = re.compile(
    r"(?i)^(?:para\s+)?quando\s+o\s+[íi]ndice\s+de\s+gini\s+for\s+"
    r"(maior\s+(?:e|ou)\s+igual\s+a|menor\s+que)\s+([\d]+(?:[.,]\d+)?)\s*:?\s*$"
)


def _avaliar_folha_de_rua(expressao: str, contexto: dict) -> bool:
    especial = _avaliar_condicao_demografia(expressao, contexto)
    if especial is not None:
        return especial
    matches = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(expressao))
    return _avaliar_condicao_editorial(matches, expressao, contexto)


def _avaliar_condicoes_de_rua(texto: str, contexto: dict) -> tuple[bool, bool]:
    """Pré-varre o Doc por condicionais "Para quando ...pop_rua...:" sem
    alterar o parse principal. Devolve (o Doc tem condicionais próprias pra
    isso, alguma bate pra este contexto) — decide se o fallback genérico
    ainda deve rodar (PR #112: antes, só ver a condicional já desligava o
    fallback, batendo ou não).
    """
    # Guarda barata: evita varrer linha a linha o Doc inteiro de todo
    # macrotema (só demografia usa isso) quando não há nem menção a rua.
    if "pop_rua" not in texto and "pop_familias_rua" not in texto:
        return False, False

    tem_condicoes = False
    alguma_bateu = False
    for linha in texto.splitlines():
        limpa = _normalizar_condicao_editorial(linha)
        condicao = re.match(r"(?i)^para(?:\s+quando)?\s+(.+?):\s*(.*)$", limpa)
        if not condicao:
            continue
        expressao = condicao.group(1).casefold()
        matches = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(expressao))
        campos = {match.group(1) for match in matches}
        if not any(
            campo.startswith("pop_rua_") or campo == "pop_familias_rua_2026"
            for campo in campos
        ):
            continue
        tem_condicoes = True
        if _avaliar_expressao(expressao, contexto, _avaliar_folha_de_rua):
            alguma_bateu = True
    return tem_condicoes, alguma_bateu


def _avaliar_folha(expressao: str, contexto: dict) -> bool:
    """Uma comparação (ou um "e" composto) sem parênteses nem "ou", pelo
    avaliador que a entende: rua/demografia, vacina, "sem dados" ou o
    genérico numérico."""
    matches = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(expressao))
    if not matches:
        _registrar_problema(f'"{expressao.strip()}": comparação sem nenhum $campo, a regra nunca vale')
        return False
    # Sem dado num campo null-sensível, nenhuma condição sobre ele vale, simples
    # ou composta. "Sem dado" é não ter número: None da view, NaN do fallback de
    # CSV (pandas) ou texto como "sem dados". Avaliado por folha: num "ou", o
    # campo sem dado só derruba a alternativa dele, não as outras.
    if any(
        match.group(1) in _CAMPOS_NULL_SENSIVEIS
        and _numero_do_campo(_resolver_campo_com_alias(contexto, match.group(1))) is None
        for match in matches
    ):
        return False
    especial = _avaliar_condicao_demografia(expressao, contexto)
    if especial is None:
        especial = _avaliar_condicao_vacina(expressao, contexto)
    if especial is None:
        especial = _avaliar_condicao_sem_dados(expressao, contexto)
    if especial is None:
        especial = _avaliar_comparacao_com_texto(expressao, contexto)
    if especial is not None:
        return especial
    fatores = _fatores_com_comparacao_entre_campos(expressao)
    if fatores is not None:
        # Avalia todos antes do all(): conferir_condicoes() precisa ver cada fator.
        resultados = [_avaliar_folha(fator, contexto) for fator in fatores]
        return all(resultados)
    return _avaliar_condicao_editorial(matches, expressao, contexto)


def _tipo_do_fator(fator: str) -> str | None:
    """Como um fator de um "e" compara: "entre_campos" ($a for igual a $b),
    "texto" ($a for igual a empate), "numero" ($a for maior que 1), ou None
    quando o fator não tem operador próprio ("$a" de "$a e $b for maior que 0")."""
    campos = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(fator))
    if len(campos) == 2 and _parse_operador_campo_a_campo(
        fator[campos[0].end():campos[1].start()].casefold()
    ) is not None:
        return "entre_campos"
    if len(campos) != 1:
        return None
    resto = fator[campos[0].end():]
    if _parse_operador_editorial(_resto_do_trecho(resto).casefold()) is not None:
        return "numero"
    return "texto" if _comparacao_com_texto(fator) else None


def _fatores_com_comparacao_entre_campos(expressao: str) -> list[str] | None:
    """Os fatores de "A for menor que B e A for maior que 0" quando cada um tem
    o seu operador e algum compara dois campos ou um campo com texto; None nos
    outros casos.

    O avaliador numérico só compara campo com campo quando a regra inteira tem
    dois campos: com três, "menor que $b" era descartado e a regra valia para
    todo $a > 0 (ASD em queda e ASD estável saíam juntos em 1.219 municípios;
    revisão editorial de Meio Ambiente, 06/10/2026). "$a e $b for maior que 0"
    (operador compartilhado) continua no caminho antigo: "$a" não tem operador.
    O avaliador numérico também não lê texto: "$qtd_empresa1 for maior que 1 e
    $empresa_empate for igual a empate" (Doc de Instrumentos da Sudene) nunca
    valia, nem na versão "igual" nem na "diferente" (conferência de 05/11/2026).
    """
    fatores = _E_DE_CAMPO.split(expressao)
    if len(fatores) < 2:
        return None
    tipos = [_tipo_do_fator(fator) for fator in fatores]
    if None in tipos:
        return None
    return fatores if {"entre_campos", "texto"} & set(tipos) else None


# "ou" que liga condições. "maior ou igual", "menor ou igual" e "maior ou
# menor" são operadores do Doc, não disjunção (ver _OPERADORES_EDITORIAIS).
_OU = re.compile(r"\s+ou(?:\s+|$)")
# "e" só separa fatores quando encosta num grupo ("(A ou B) e C" / "A e (B ou C)")
# ou num "não" ("A e não B"). Entre comparações soltas ele continua nos
# avaliadores de folha, que sabem ler "$a e $b for maior que 0" e "maior e igual a".
_E_DE_GRUPO = re.compile(r"(?<=\))\s+e\s+|\s+e\s+(?=\(|n[ãa]o(?:\s|$))")
# Dentro de um "não", o "e" que abre outra comparação ("não A e B"): o "não"
# nega só A. Por isso "não" não combina com a forma "$a e $b for ..." (use parênteses).
_E_DE_CAMPO = re.compile(r"\s+e\s+(?=(?:[A-Za-z_][\w-]*\.)?\$|\(|n[ãa]o(?:\s|$))")
# "não" no começo de um fator: liga mais forte que "e" e que "ou".
_NAO = re.compile(r"n[ãa]o(?:\s+|$)")


_FECHO_DA_REGRA = re.compile(r"[\s,]*ent[ãa]o\s*$")


def _profundidades(expressao: str) -> list[int] | None:
    """Profundidade de parênteses antes de cada caractere, ou None se não
    fecharem em par."""
    profundidade, resultado = 0, []
    for caractere in expressao:
        resultado.append(profundidade)
        if caractere == "(":
            profundidade += 1
        elif caractere == ")":
            profundidade -= 1
            if profundidade < 0:
                return None
    return resultado if profundidade == 0 else None


def _dividir_no_topo(expressao: str, conector: re.Pattern) -> list[str]:
    profundidades = _profundidades(expressao) or [0] * len(expressao)
    partes, inicio = [], 0
    for achado in conector.finditer(expressao):
        if profundidades[achado.start()] or (
            conector is _OU and re.search(r"\b(?:maior|menor)$", expressao[: achado.start()])
        ):
            continue
        partes.append(expressao[inicio : achado.start()])
        inicio = achado.end()
    partes.append(expressao[inicio:])
    return partes


def _sem_parenteses_externos(expressao: str) -> str:
    """"((A ou B))" -> "A ou B"; "(A) e (B)" fica como está."""
    while expressao.startswith("(") and expressao.endswith(")"):
        profundidades = _profundidades(expressao)
        if profundidades is None or any(p == 0 for p in profundidades[1:]):
            break
        expressao = expressao[1:-1].strip()
    return expressao


def _avaliar_arvore(expressao: str, contexto: dict, folha) -> bool:
    expressao = _sem_parenteses_externos(expressao.strip())
    for conector, nome, combinar in ((_OU, "ou", any), (_E_DE_GRUPO, "e", all)):
        partes = _dividir_no_topo(expressao, conector)
        if len(partes) == 1:
            continue
        if not all(parte.strip() for parte in partes):
            _registrar_problema(f'alternativa vazia ao lado de "{nome}", a regra nunca vale')
            return False
        # Sem curto-circuito: conferir_condicoes precisa ver o problema de
        # todas as partes, não só das até a primeira que decide o resultado.
        return combinar([_avaliar_arvore(parte, contexto, folha) for parte in partes])
    negado = _NAO.match(expressao)
    if negado:
        operando = expressao[negado.end():]
        if not operando.strip():
            _registrar_problema('"não" sem condição depois, a regra nunca vale')
            return False
        # "não A e B" = "(não A) e B": o "não" fica com o primeiro fator.
        primeiro, *resto = _dividir_no_topo(operando, _E_DE_CAMPO)
        resultados = [not _avaliar_arvore(primeiro, contexto, folha)]
        resultados += [_avaliar_arvore(parte, contexto, folha) for parte in resto]
        return all(resultados)
    return folha(expressao, contexto)


def _avaliar_expressao(expressao: str, contexto: dict, folha=_avaliar_folha) -> bool:
    """Condição do Doc com "ou", "não" e parênteses. "não" liga mais forte que
    "e", que liga mais forte que "ou" (as comparações de um "e" ficam juntas numa
    folha); parênteses mudam a ordem e podem se aninhar. Sem nada disso, é a
    folha direto."""
    if (
        "(" not in expressao
        and ")" not in expressao
        and not _NAO.match(expressao.strip())
        and len(_dividir_no_topo(expressao, _OU)) == 1
        and len(_dividir_no_topo(expressao, _E_DE_GRUPO)) == 1
    ):
        return folha(expressao, contexto)
    # O fecho da regra (", então") fica colado no último fator: depois de um ")"
    # ele impediria o grupo de ser reconhecido. Os avaliadores de folha o
    # ignoram sozinhos, então só a árvore precisa tirá-lo.
    expressao = _FECHO_DA_REGRA.sub("", expressao)
    if _profundidades(expressao) is None:
        _registrar_problema("parênteses sem par, a regra nunca vale")
        return False
    return _avaliar_arvore(expressao, contexto, folha)


def conferir_condicoes(texto: str) -> list[str]:
    """As regras "Para quando ...:" do Doc que o parser descarta em parte ou lê
    diferente do escrito, uma linha de aviso por problema.

    Passa cada regra pelos mesmos avaliadores do relatório (_avaliar_expressao),
    com todo campo valendo 1: o valor não importa para saber se a regra foi
    entendida, só para evitar a saída antecipada de "campo sem dado". Chamado
    por services/atualizacao_docs.py a cada Doc baixado: Doc com aviso não é
    gravado no cache (24/11/2026).
    """
    avisos: list[str] = []
    for linha in texto.splitlines():
        limpa = _normalizar_condicao_editorial(linha)
        condicao = re.match(r"(?i)^para(?:\s+quando)?\s+(.+?):\s*(.*)$", limpa)
        if not condicao:
            continue
        expressao = condicao.group(1).casefold()
        matches = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(expressao))
        if not matches:
            continue
        contexto = {match.group(1): 1 for match in matches}
        problemas: list[str] = []
        token = _PROBLEMAS_CONDICAO.set(problemas)
        try:
            _avaliar_expressao(expressao, contexto)
        finally:
            _PROBLEMAS_CONDICAO.reset(token)
        avisos.extend(f"{limpa}\n    → {problema}" for problema in problemas)
    return avisos


# Sem âncora de linha: extrair_resumo_tema junta o resumo numa linha só.
_CONDICAO_NO_TEXTO = re.compile(r"(?i)\bpara(?:\s+quando)?\s+[^:]*\$\w+[^:]*:")


def condicoes_no_resumo(resumo_tema: str | None) -> list[str]:
    """As regras "Para quando ...:" escritas no resumo do tema. O resumo só passa
    por substituir_placeholders (generation.py, `resumo_tema`), então a regra não é
    avaliada: sai escrita, crua, no relatório. Usado pelo Laboratório de Temas
    (conferir_doc) e pela atualização dos Docs (services/atualizacao_docs.py).

    Ex.: condicoes_no_resumo("Para quando $x for maior que 1: alto.") == ["Para quando $x for maior que 1:"]
    """
    return _CONDICAO_NO_TEXTO.findall(resumo_tema or "")


# Relatório por estado (11/11/2026): nos Docs estaduais, cada "Para quando ...:" vale
# só para a linha seguinte. A própria instrução da Síntese diz isso ("As condições
# governam somente a frase seguinte"). interpretar_blocos_condicionais faz o bloco
# simples valer até a primeira linha em branco, e o export dos Docs estaduais não tem
# linhas em branco: o parágrafo sem condição logo depois era engolido pela condição
# anterior e sumia quando ela era falsa (fechamentos de Síntese em 5 dos 7 temas, nos
# 9 estados). A linha em branco inserida aqui fecha o bloco onde o Doc quer. Só o
# estado usa: os Docs municipais têm as linhas em branco e blocos de vários
# parágrafos (indígena/quilombola) que isto quebraria.
_CONDICAO_EDITORIAL = re.compile(r"(?i)^para(?:\s+quando)?\s+(.+?):\s*(.*)$")


def isolar_paragrafo_de_cada_condicao(texto: str) -> str:
    """Põe uma linha em branco depois da linha que cada condição governa, para que
    ela valha só para essa linha.

    Ex.: isolar_paragrafo_de_cada_condicao("Para quando $x for igual a 1, então:\\nA\\nB")
         == "Para quando $x for igual a 1, então:\\nA\\n\\nB"
    """
    saida: list[str] = []
    aguardando_linha_da_condicao = False
    for linha in texto.split("\n"):
        saida.append(linha)
        if _e_condicao_sem_texto_na_linha(linha):
            aguardando_linha_da_condicao = True
            continue
        if aguardando_linha_da_condicao and linha.strip():
            saida.append("")
            aguardando_linha_da_condicao = False
    return "\n".join(saida)


def _e_condicao_sem_texto_na_linha(linha: str) -> bool:
    """Mesmo reconhecimento de interpretar_blocos_condicionais: "Para quando ...:" com
    um `$campo` na expressão. Condição com o parágrafo na mesma linha já vale só para
    ela; "Para efeito de análise:", sem campo, é frase comum."""
    condicao = _CONDICAO_EDITORIAL.match(_normalizar_condicao_editorial(linha))
    if condicao is None or condicao.group(2):
        return False
    return _MARCADOR_CAMPO_CONDICIONAL.search(condicao.group(1)) is not None


def interpretar_blocos_condicionais(texto: str, contexto: dict) -> str:
    """Interpreta as instruções editoriais usadas nos documentos dos macrotemas.

    As linhas ``Para quando ...:`` controlam os parágrafos seguintes e não são
    exibidas. Condições de 2010 ficam subordinadas ao bloco indígena/quilombola
    imediatamente anterior. O documento de desenvolvimento social usa uma
    variante própria, sem "Para" e sem dois-pontos: ``Quando o índice de Gini
    for maior e igual a 0,5`` / ``... for menor que 0,5``.
    """
    resultado: list[str] = []
    bloco_ativo = True
    bloco_populacoes_ativo = True
    bloco_rua_ativo = True
    # Não mutado durante o parse (ver _avaliar_condicoes_de_rua).
    bloco_rua_tem_condicoes, bloco_rua_condicional = _avaliar_condicoes_de_rua(
        texto, contexto
    )
    bloco_rua_fallback_emitido = False
    # "Para quando X:" simples só gateia o parágrafo seguinte; sem isso, o
    # conteúdo incondicional depois herdaria a última condição e sumiria.
    aguardando_fim_de_bloco_simples = False
    # A linha em branco entre "Para quando ...:" e seu parágrafo não conta
    # como "fim do bloco" — senão ele reativa antes do parágrafo ser lido e
    # as duas versões (igual/diferente) vazam juntas. Só a primeira linha em
    # branco *depois* de já termos visto conteúdo do parágrafo conta.
    bloco_simples_teve_conteudo = False
    # Primeira linha do bloco de Centro POP ainda por colar no parágrafo
    # anterior (ver _CAMPO_CONTINUA_PARAGRAFO_ANTERIOR).
    anexar_ao_anterior = False
    # Índice em `resultado` do último parágrafo marcado com "[junta com o
    # próximo]" que saiu; None quando o próximo parágrafo deve sair sozinho.
    alvo_junta: int | None = None

    for linha in texto.splitlines():
        if _MARCADOR_BLOCO.fullmatch(linha):
            continue
        linha, junta = _separar_marcador_junta(linha)
        limpa = _normalizar_condicao_editorial(linha)

        # Os marcadores de gráfico ficam depois das alternativas condicionais
        # no Google Docs e pertencem à seção inteira, não à última alternativa.
        # Sem uma linha vazia antes do marcador, a condição anterior ainda
        # estaria ativa e poderia apagar o gráfico mesmo com o PNG gerado.
        if re.fullmatch(r"(?:%%|\*)\w+(?:\+\w+)*", limpa):
            bloco_ativo = True
            aguardando_fim_de_bloco_simples = False
            bloco_simples_teve_conteudo = False
            anexar_ao_anterior = False
            resultado.append(linha)
            continue

        # "#!Fontes"/"#!Conteúdos relacionados" pertencem ao documento
        # inteiro, não à última condicional avaliada; sem este reset, uma
        # condicional órfã e falsa logo acima engoliria o marcador (PR #116).
        if re.match(r"(?i)^#!", limpa):
            bloco_ativo = True
            aguardando_fim_de_bloco_simples = False
            bloco_simples_teve_conteudo = False
            anexar_ao_anterior = False
            resultado.append(linha)
            continue

        if aguardando_fim_de_bloco_simples:
            if limpa:
                bloco_simples_teve_conteudo = True
            elif bloco_simples_teve_conteudo:
                bloco_ativo = True
                aguardando_fim_de_bloco_simples = False
                bloco_simples_teve_conteudo = False

        if re.match(r"(?i)^sequ[eê]ncia do texto,?\s*sem condi[cç][aã]o:?$", limpa):
            bloco_ativo = True
            bloco_populacoes_ativo = True
            aguardando_fim_de_bloco_simples = False
            continue

        condicao = re.match(r"(?i)^para(?:\s+quando)?\s+(.+?):\s*(.*)$", limpa)
        if condicao:
            expressao = condicao.group(1).casefold()
            matches = list(_MARCADOR_CAMPO_CONDICIONAL.finditer(expressao))
            if matches:
                campos = {match.group(1) for match in matches}
                atende = _avaliar_expressao(expressao, contexto)
                # Blocos persistentes (indígena/quilombola) guardam vários
                # parágrafos além do primeiro; conteúdo inline nessa mesma
                # linha não pode reativar bloco_ativo cedo demais e vazar os
                # parágrafos seguintes de um bloco que deveria ficar False.
                if campos & {"pop_ind_2022", "pop_qui"}:
                    bloco_populacoes_ativo = atende
                    bloco_ativo = atende
                    bloco_e_persistente = True
                elif "pop_ind_2010" in campos:
                    bloco_ativo = bloco_populacoes_ativo and atende
                    bloco_e_persistente = True
                else:
                    bloco_ativo = atende
                    aguardando_fim_de_bloco_simples = True
                    bloco_simples_teve_conteudo = False
                    bloco_e_persistente = False
                _registrar_versao(limpa, bloco_ativo)
                anexar_ao_anterior = (
                    atende
                    and not bloco_e_persistente
                    and _CAMPO_CONTINUA_PARAGRAFO_ANTERIOR in campos
                )
                if condicao.group(2) and not bloco_e_persistente:
                    if bloco_ativo and not (
                        anexar_ao_anterior
                        and _anexar_ao_ultimo_paragrafo(resultado, condicao.group(2))
                    ):
                        _emitir_paragrafo(resultado, condicao.group(2), alvo_junta)
                    if bloco_ativo:
                        alvo_junta = len(resultado) - 1 if junta else None
                    elif not junta:
                        alvo_junta = None
                    anexar_ao_anterior = False
                    bloco_ativo = True
                    aguardando_fim_de_bloco_simples = False
                continue
            # Sem "$campo", não é uma instrução editorial de fato — é uma frase
            # comum do texto (ex.: "Para efeito de análise:") e deve ser mantida.

        condicao_gini = _CONDICAO_GINI.match(limpa)
        if condicao_gini:
            operador_texto, limite_texto = condicao_gini.groups()
            limite = float(limite_texto.replace(",", "."))
            gini = _resolver_campo_com_alias(contexto, "gini_2010")
            gini_numero = coerce_para_float(gini, default=None)
            if gini_numero is None:
                bloco_ativo = False
            elif "menor" in operador_texto.casefold():
                bloco_ativo = gini_numero < limite
            else:
                bloco_ativo = gini_numero >= limite
            _registrar_versao(limpa, bloco_ativo)
            aguardando_fim_de_bloco_simples = True
            continue

        if limpa.casefold() in {"síntese", "sintese"}:
            bloco_ativo = True
            bloco_populacoes_ativo = True
            bloco_rua_ativo = True
            aguardando_fim_de_bloco_simples = False

        # Nos documentos atuais, este parágrafo encerra as condições internas
        # referentes a 2010 e volta ao bloco indígena/quilombola principal.
        if re.match(
            r"^quanto à população (autodeclarad[ao]\s+)?quilombola",
            limpa.casefold(),
        ):
            bloco_ativo = bloco_populacoes_ativo

        # Fallback pro parágrafo de situação de rua quando os dados faltam.
        # Com condicionais próprias no Doc, bloco_ativo aqui só reflete a
        # última condição (já False) — por isso bloco_ativo_fallback abaixo
        # não depende só dele.
        if (
            not bloco_rua_condicional
            and not bloco_rua_fallback_emitido
            and re.match(
                r"(?i)^outro grupo relevante para a caracteriza[cç][aã]o da "
                r"popula[cç][aã]o municipal",
                limpa,
            )
        ):
            bloco_ativo_fallback = bloco_ativo or bloco_rua_tem_condicoes
            bloco_rua_ativo = _resolver_campo_com_alias(contexto, "pop_rua_2022") is not None
            if bloco_ativo_fallback and not bloco_rua_ativo:
                nome_mun = _resolver_campo_com_alias(contexto, "nm_mun") or "o município"
                resultado.append(
                    f"Não foram encontrados registros de pessoas em situação de rua "
                    f"para {nome_mun} na fonte de dados consultada. Contudo, esse "
                    "resultado deve ser interpretado considerando os limites da base "
                    "de dados utilizada, não sendo suficiente, por si só, para "
                    "afastar a presença dessa população no município."
                )
                bloco_rua_fallback_emitido = True
                continue

            # Só 2022, sem 2026 ainda: texto provisório restrito a 2022 —
            # PENDENTE de validação com o time de conteúdo/Doc.
            if bloco_ativo_fallback and bloco_rua_ativo and (
                _resolver_campo_com_alias(contexto, "pop_rua_2026") is None
            ):
                resultado.append(
                    "Outro grupo relevante para a caracterização da população "
                    "municipal é o de pessoas em situação de rua. Em 2022, "
                    "demografia.$nm_mun registrava demografia.$pop_rua_2022 "
                    "pessoas nessa condição. Entre as famílias em situação de "
                    "rua, demografia.$pop_rua_pobreza "
                    "(demografia.$pop_rua_pobreza_per)% estavam em situação de "
                    "pobreza, demografia.$pop_rua_br (demografia.$pop_rua_br_per)% "
                    "eram classificadas como de baixa renda e "
                    "demografia.$pop_rua_acima_br "
                    "(demografia.$pop_rua_acima_br_per)% possuíam renda acima de "
                    "meio salário mínimo. Além disso, "
                    "demografia.$pop_rua_bolsaf_2022 famílias em situação de rua "
                    "eram beneficiárias do Bolsa Família. Ainda não há "
                    "levantamento mais recente (2026) disponível na fonte "
                    "consultada para comparação."
                )
                bloco_rua_fallback_emitido = True
                continue

            # Dados completos, mas nenhuma condição do Doc cobre a
            # combinação (lacuna editorial) — descarta em vez de vazar
            # placeholder sem valor.
            if bloco_rua_tem_condicoes:
                continue

        if bloco_ativo:
            if anexar_ao_anterior and limpa:
                anexar_ao_anterior = False
                if _anexar_ao_ultimo_paragrafo(resultado, linha):
                    continue
            if not limpa:
                resultado.append(linha)
                continue
            _emitir_paragrafo(resultado, linha, alvo_junta)
            alvo_junta = len(resultado) - 1 if junta else None
        elif limpa and not junta:
            # Versão não marcada que não saiu: o parágrafo marcado acima não é o
            # "de cima" do próximo, que sai sozinho. Versões marcadas que não
            # saíram mantêm o alvo (são alternativas do mesmo parágrafo).
            alvo_junta = None

    return "\n".join(resultado)


def _resolver_caminho_em_contexto(contexto: dict, caminho: str) -> object | None:
    atual: object = contexto
    for parte in caminho.split("."):
        if not isinstance(atual, dict) or parte not in atual:
            return None
        atual = atual[parte]
    return atual


def _resolver_percentual_derivado(contexto: dict, campo: str) -> object | None:
    if not campo.endswith("_per"):
        return None

    campo_base = campo[: -len("_per")]
    valor_base = _resolver_caminho_em_contexto(contexto, campo_base)
    total = _resolver_caminho_em_contexto(contexto, "pop_total")
    if valor_base is None or not total:
        return None

    try:
        return round(float(valor_base) / float(total) * 100, 2)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


APELIDOS_DE_COLUNA = {
    "area": "area_territorial",
    "centro_pop": "centros_pop",
    "fundamental_com_per": "fundamental_comp_per",
    "comparar_analfabetismo_idade": "analfabetismo_jovens_idosos",
    "pop_ind_2022": "pop_total_indigena",
    "pop_ind_homem_2022": "homem_indigena",
    "pop_ind_mulher_2022": "mulher_indigena",
    "pop_rua_2022": "pop_rua_total",
    "pop_familias_rua_2026": "familias_rua_total",
    "pop_rua_bolsaf_2026": "familias_rua_bf",
    "pop_rua_pobreza": "pobreza_cadunico",
    "pop_rua_br": "baixa_renda_cadunico",
    "pop_rua_acima_br": "acima_meio_sm_cadunico",
    "pop_rua_bolsaf_2022": "familias_rua_bf",
    "raca_maior": "cor_maior",
    "raca_menor": "cor_menor",
}
# Nomes que o gerador resolve sem coluna própria, fora da tabela acima. Mantenha junto
# dos ifs de _resolver_campo_com_alias: o TemaLab usa isto para não acusar como
# inexistente um campo que sai preenchido (nomes_resolvidos_sem_coluna).
_APELIDOS_ESPECIAIS = {"city": "nm_mun", "municipio": "nm_mun", "year": "ano", "ano": "year", "cres_pop_analise": "cres_pop"}


def nomes_resolvidos_sem_coluna(colunas: set[str]) -> dict[str, str]:
    """{nome: coluna de onde sai} para cada $nome que _resolver_campo_com_alias
    preenche a partir destas colunas sem que o nome seja uma delas."""
    apelidos = {**APELIDOS_DE_COLUNA, **_APELIDOS_ESPECIAIS}
    nomes = {nome: origem for nome, origem in apelidos.items() if origem in colunas}
    if "pop_total" in colunas:  # _resolver_percentual_derivado
        nomes |= {f"{coluna}_per": coluna for coluna in colunas}
    return {nome: origem for nome, origem in nomes.items() if nome not in colunas}


def _resolver_campo_com_alias(contexto: dict, campo: str) -> object | None:
    valor = _resolver_caminho_em_contexto(contexto, campo)
    if valor is not None:
        return valor

    campo_original = APELIDOS_DE_COLUNA.get(campo)
    if campo_original:
        valor = _resolver_caminho_em_contexto(contexto, campo_original)
        if valor is not None:
            return valor

    if campo == "city":
        return _resolver_caminho_em_contexto(contexto, "nm_mun")

    if campo == "municipio":
        return _resolver_caminho_em_contexto(contexto, "nm_mun")

    if campo == "year":
        return _resolver_caminho_em_contexto(contexto, "ano")

    if campo == "ano":
        return _resolver_caminho_em_contexto(contexto, "year")

    if campo == "cres_pop_analise":
        crescimento = _resolver_caminho_em_contexto(contexto, "cres_pop")
        if crescimento is not None:
            try:
                crescimento_numero = float(crescimento)
            except (TypeError, ValueError):
                crescimento_numero = None
            if crescimento_numero is not None:
                if crescimento_numero == 0:
                    return "estabilidade"
                return "crescimento" if crescimento_numero > 0 else "redução"

    valor = _resolver_percentual_derivado(contexto, campo)
    if valor is not None:
        return valor

    return None


# Decimal com ponto guardado em coluna de texto (ex.: esgoto_rede_2000 =
# "4.4"). Sem isso o valor escapa da formatação pt-BR e o relatório mistura
# "4.4%" com "7,3%" na mesma frase. Só casa o que é número decimal puro:
# string inteira ("2801108", código de município) fica intacta, para não
# ganhar separador de milhar, e texto com unidade ("12,2 pontos percentuais")
# também não casa.
_TEXTO_DECIMAL_COM_PONTO = re.compile(r"^-?\d+\.\d+$")


# Rede de segurança pra campos que têm uma precisão editorial fixa por
# convenção (IDHM/subíndices sempre 3 casas, Gini e renda per capita sempre 2):
# o Doc de desenvolvimento social já perdeu os sufixos ``:3``/``:2`` sem
# querer numa edição (achado em revisão, antes de ir pro main), o que caía no
# padrão global de 1 casa (abaixo) e cortava a precisão. Escopado por
# namespace pra não valer, sem querer, pra um campo de outro macrotema que só
# por acaso comece com o mesmo prefixo. O sufixo no Doc ainda tem prioridade
# — isto só cobre a falta dele.
_PRECISAO_PADRAO_POR_NAMESPACE: dict[str, tuple[tuple[re.Pattern, int], ...]] = {
    "desenvolvimento-social": (
        (re.compile(r"(?i)^(?:idhm|subindice\d*)(?:_|$)"), 3),
        # O Gini vem da fonte (des_idhm.vw_idhm) com 2 casas em todas as linhas;
        # com 3, o relatório imprimia "0,530". Duas casas mostram o valor exato,
        # então não há arredondamento que troque o lado do limiar de 0,5.
        (re.compile(r"(?i)^gini(?:_|$)"), 2),
        (re.compile(r"(?i)^renda_\d{4}$"), 2),
    ),
}


def _precisao_padrao_editorial(namespace: str, campo: str) -> int | None:
    for padrao, decimais in _PRECISAO_PADRAO_POR_NAMESPACE.get(namespace.lower(), ()):
        if padrao.match(campo):
            return decimais
    return None


# Campos de ano não devem levar separador de milhar ("2.023"): são rótulo de
# período, não quantidade. Lista explícita porque nenhum padrão de nome serve:
# `ultimo_junho` é ano e não tem "ano" no nome, e `dose_etario_1_ano` termina
# em "_ano" mas é contagem de doses (32.211).
_CAMPOS_ANO = {
    "ano",
    "year",
    "ano_menor_mortalidade",
    "ano_criacao_uc1",
    "ultimo_junho",
    "ultimo_jun",
    "ano_referencia_finalidade",
    # Relatório por estado: os campos de ano inteiros das matviews auto_relatorios_est
    # (varredura de 11/11/2026). Saíam "agosto de 2.026" e "em 2.010". Os
    # uf_*_etario_*_ano de est_saude terminam em "ano", mas são contagem de doses.
    "uf_balanca_ano",
    "uf_historico_ano_inicial",
    "uf_ano",
}

# Contagens que a view de educação entrega como texto (a coluna precisa ser text
# para caber "sem dados" nos municípios sem Censo 2000). String inteira fica
# intacta por padrão (código de município), então estas saíam "equivalente a
# 5635 pessoas" (revisão editorial de Educação, 29/09/2026). Lista explícita
# pelo mesmo motivo de _CAMPOS_ANO: nenhum padrão de nome separa contagem de
# código.
_CAMPOS_CONTAGEM_EM_TEXTO = {
    "tend_ens_sup",
    "tend_sem_instr_abs",
    "tend_nivel_sup_abs",
    "sem_instr_2000",
    "sem_instr_2022",
}
_TEXTO_INTEIRO = re.compile(r"^-?\d+$")


def _e_campo_de_ano(campo: str) -> bool:
    """Se o campo é ano. A área de interesse (auto_relatorios_areaint) tem as colunas
    do estado com `area_` no lugar de `uf_` (23/11/2026: saía "em 2.010" em
    Segurança Hídrica de área).

    Ex.: _e_campo_de_ano("area_historico_ano_inicial") is True; _e_campo_de_ano("area_x") is False
    """
    nome = campo.lower()
    return nome in _CAMPOS_ANO or "uf_" + nome.removeprefix("area_") in _CAMPOS_ANO


def _formatar_valor(valor: object, decimais: int | None = None, campo: str = "") -> str:
    if isinstance(valor, bool):
        return str(valor)
    if isinstance(valor, str) and _TEXTO_DECIMAL_COM_PONTO.match(valor.strip()):
        valor = float(valor)
    elif (
        isinstance(valor, str)
        and campo.lower() in _CAMPOS_CONTAGEM_EM_TEXTO
        and _TEXTO_INTEIRO.match(valor.strip())
    ):
        valor = int(valor)
    if isinstance(valor, (int, float, Decimal)):
        numero = float(valor)
        if decimais is None:
            decimais = 0 if numero == int(numero) else 2
        if _e_campo_de_ano(campo) and decimais == 0:
            return str(int(numero))
        return formatar_numero_ptbr(valor, decimais=decimais)
    return str(valor)


_SUFIXO_PRECISAO = re.compile(r"\$([A-Za-z_][\w]*):(\d+)\b")


def _extrair_precisoes(texto: str) -> tuple[str, dict[str, int]]:
    """Extrai sufixos de precisão dos placeholders (ex.: ``$idhm_2010:3``
    pede três casas decimais) e os remove do texto antes das demais
    substituições, mantendo o restante do placeholder intacto.

    O padrão global de ``_formatar_valor`` (uma casa para não-inteiros) não
    serve para todo o documento: o IDHM e o Gini usam três casas, e um corte
    de exibição em uma casa pode até mudar de faixa um valor perto de um
    limiar (ex.: Gini 0,542 exibido como "0,5"). Em vez de tornar o
    formatador ciente de cada campo, o próprio Doc pede a precisão que
    precisa.
    """
    precisoes: dict[str, int] = {}

    def _capturar(match: re.Match) -> str:
        precisoes[match.group(1)] = int(match.group(2))
        return f"${match.group(1)}"

    return _SUFIXO_PRECISAO.sub(_capturar, texto), precisoes


def _resolver_contexto_por_alias(contexto: dict, alias: str, namespace: str) -> dict:
    if alias == namespace.lower():
        return contexto

    valor_alias = contexto.get(alias)
    if isinstance(valor_alias, dict):
        return valor_alias

    return contexto


# Marca de campo que resolveu para vazio: "US$ $valor $unid)" com unidade vazia
# deixava "US$ 617 )". Só esse espaço some; o espaçamento do Doc fica.
_CAMPO_VAZIO = "\x00"


def substituir_placeholders(texto: str, contexto: dict, namespace: str = "demografia") -> str:
    texto, precisoes = _extrair_precisoes(texto)

    alias_de_tabela = {
        "table": _resolver_contexto_por_alias(contexto, "table", namespace),
        "tabela": _resolver_contexto_por_alias(contexto, "tabela", namespace),
        "sheet": _resolver_contexto_por_alias(contexto, "sheet", namespace),
        "planilha": _resolver_contexto_por_alias(contexto, "planilha", namespace),
        "linha": contexto,
        "dados": contexto,
        "csv": contexto,
    }

    def _precisao(campo: str) -> int | None:
        explicita = precisoes.get(campo)
        if explicita is not None:
            return explicita
        return _precisao_padrao_editorial(namespace, campo)

    def _resolver_ou_manter(match: re.Match) -> str:
        campo = match.group(1)
        valor = _resolver_campo_com_alias(contexto, campo)
        if valor is None:
            return match.group(0)
        return _formatar_valor(valor, _precisao(campo), campo) or _CAMPO_VAZIO

    def _substituir_dolar(match: re.Match) -> str:
        placeholder_namespace = match.group(1).lower()
        campo = match.group(2)

        namespaces_aceitos = _ALIASES_NAMESPACE.get(namespace.lower(), {namespace.lower()})
        if placeholder_namespace in namespaces_aceitos:
            contexto_alvo = contexto
        else:
            contexto_alvo = alias_de_tabela.get(placeholder_namespace)

        if isinstance(contexto_alvo, dict):
            valor = _resolver_campo_com_alias(contexto_alvo, campo)
            if valor is not None:
                return _formatar_valor(valor, _precisao(campo), campo) or _CAMPO_VAZIO
        return match.group(0)

    alias_map = {
        "city": contexto.get("nm_mun", ""),
        "year": contexto.get("ano", ""),
        "municipio": contexto.get("nm_mun", ""),
        "ano": contexto.get("ano", ""),
        "data_relatorio": contexto.get("data_relatorio", ""),
        "hora_relatorio": contexto.get("hora_relatorio", ""),
        "data_geracao": contexto.get("data_relatorio", ""),
        "hora_geracao": contexto.get("hora_relatorio", ""),
    }

    resultado = texto

    # Normaliza os aliases de namespace usados nos documentos (ex.: "demo.$",
    # "desen_social.$", "economia.$") para o slug canônico do macrotema, para
    # que o formato "namespace.$campo" abaixo os reconheça.
    outros_aliases = _ALIASES_NAMESPACE.get(namespace.lower(), set()) - {namespace.lower()}
    if outros_aliases:
        alternativas_alias = "|".join(re.escape(alias) for alias in outros_aliases)
        resultado = re.sub(
            rf"(?i)(?<![\w-])(?:{alternativas_alias})\.\$",
            f"{namespace}.$",
            resultado,
        )

    # Erro de digitação comum nos documentos: "namespace$.campo" em vez de
    # "namespace.$campo" (o "$" e o "." trocados de posição). Cobre também
    # o alias "demo" para o namespace "demografia".
    alternativas = "|".join(
        re.escape(alias) for alias in outros_aliases | {namespace.lower()}
    )
    resultado = re.sub(
        rf"(?i)(?<![\w-])({alternativas})\$\.",
        r"\1.$",
        resultado,
    )

    if namespace.lower() == "demografia":
        resultado = re.sub(r"(?i)(?<![\w])demo\.\$", "demografia.$", resultado)

    # Formato completo: macrotema.nome_do_csv.$campo.
    resultado = re.sub(
        rf"(?i)(?<![\w]){re.escape(namespace)}\."
        rf"{re.escape(namespace)}\.\$([A-Za-z_][\w]*)",
        _resolver_ou_manter,
        resultado,
    )

    # Formato usado em alguns documentos: namespace.$campo.
    resultado = re.sub(
        rf"(?i)(?<![\w]){re.escape(namespace)}\.\$([A-Za-z_][\w]*)",
        _resolver_ou_manter,
        resultado,
    )

    # Namespace de outra view (ex.: "demografia.$nm_mun" num relatório de
    # saneamento): resolve contra o contexto mesclado e consome o prefixo
    # inteiro — senão o passe de "$campo" simples abaixo deixaria o
    # "demografia." órfão no texto.
    resultado = re.sub(
        r"(?i)(?<![\w])[A-Za-z_][\w-]*\.\$([A-Za-z_][\w]*)",
        _resolver_ou_manter,
        resultado,
    )

    # Formato usado nos documentos: $Table.nome_da_tabela$campo.
    resultado = re.sub(
        r"\$(?:table|tabela|sheet|planilha)\.[A-Za-z_][\w]*\$([A-Za-z_][\w]*)",
        _resolver_ou_manter,
        resultado,
        flags=re.IGNORECASE,
    )

    resultado = re.sub(
        r"\$([A-Za-z_][\w]*)\.([A-Za-z_][\w]*)",
        _substituir_dolar,
        resultado,
    )

    # Campos simples vêm diretamente da linha da tabela do macrotema.
    resultado = re.sub(
        r"\$([A-Za-z_][\w]*)",
        _resolver_ou_manter,
        resultado,
    )

    for alias, valor in alias_map.items():
        resultado = re.sub(
            rf"\${re.escape(alias)}(?![\w])",
            str(valor),
            resultado,
        )

    resultado = re.sub(
        r'\{\{\s*(\w+)\s*\}\}',
        lambda m: str(contexto.get(m.group(1), m.group(0))),
        resultado,
    )

    resultado = re.sub(rf"[ \t]*{_CAMPO_VAZIO}(?=[),.;])", "", resultado)
    resultado = resultado.replace(_CAMPO_VAZIO, "")
    if namespace.lower() == "saude":
        resultado = _contrastar_mortalidade_com_media_nacional(resultado)
    return resultado


# Síntese de Saúde: o Doc liga tendência e posição frente ao Brasil com "e"
# fixo. Quando as duas apontam em sentidos opostos (piorou mas segue abaixo,
# melhorou mas segue acima), a revisão editorial pediu "mas ainda" (Fortaleza,
# 01/10/2026).
_MORTALIDADE_SEM_CONTRASTE = re.compile(
    r"(?P<tendencia>(?P<aumentou>aumentou)|diminuiu)(?P<meio> no período recente),? e ficou "
    r"(?P<posicao>(?P<abaixo>abaixo)|acima)(?= d[ao] média nacional)",
    re.IGNORECASE,
)


def _contrastar_mortalidade_com_media_nacional(texto: str) -> str:
    def _trocar(match: re.Match) -> str:
        if bool(match.group("aumentou")) != bool(match.group("abaixo")):
            return match.group(0)
        return (
            f"{match.group('tendencia')}{match.group('meio')}, "
            f"mas ainda ficou {match.group('posicao')}"
        )

    return _MORTALIDADE_SEM_CONTRASTE.sub(_trocar, texto)
