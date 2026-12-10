import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from fastapi import HTTPException

BASE_DIR = Path(__file__).resolve().parent

OUTPUT_DIR = BASE_DIR / "output"
CITIES_FILE = BASE_DIR / "citys.txt"
# Pasta de mapas PNG pré-gerados (1 por município). Montada como volume na VM;
# ver docker-compose.yml. Substitui a geração via shapefile em runtime.
MAPAS_DIR = BASE_DIR / "mapas" / "Mapas_png"
# Mapa de localização dos relatórios de estado e de área: 13 PNGs no repositório, um por
# unidade (<estado|area>/<nome_de_arquivo>.png), feitos pela equipe de dados em 26/11/2026.
MAPAS_UNIDADE_DIR = BASE_DIR / "assets" / "mapas-unidade"

load_dotenv(dotenv_path=BASE_DIR / ".config")
load_dotenv(dotenv_path=BASE_DIR / ".env", override=True)


def get_config_value(name: str) -> str | None:
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


DEMOGRAFIA_CSV_URL = get_config_value("DEMOGRAFIA_CSV_URL")
EDUCACAO_CSV_URL = get_config_value("EDUCACAO_CSV_URL")
SAUDE_CSV_URL = get_config_value("SAUDE_CSV_URL")
ECONOMIA_RENDA_CSV_URL = get_config_value("ECONOMIA_RENDA_CSV_URL")
SANEAMENTO_CSV_URL = get_config_value("SANEAMENTO_CSV_URL")
HIDRAULICA_CSV_URL = get_config_value("HIDRAULICA_CSV_URL")
MEIO_AMBIENTE_CSV_URL = get_config_value("MEIO_AMBIENTE_CSV_URL")
DESENVOLVIMENTO_SOCIAL_DOCS_URL = get_config_value("DESENVOLVIMENTO_SOCIAL_DOCS_URL")
MEIO_AMBIENTE_DOCS_URL = get_config_value("MEIO_AMBIENTE_DOCS_URL")
INSTRUMENTOS_SUDENE_CSV_URL = get_config_value("INSTRUMENTOS_SUDENE_CSV_URL")
INSTRUMENTOS_SUDENE_DOCS_URL = get_config_value("INSTRUMENTOS_SUDENE_DOCS_URL")
DEFAULT_DOCS_URL = get_config_value("DEFAULT_DOCS_URL")
CARACTERISTICAS_DOCS_URL = get_config_value("CARACTERISTICAS_DOCS_URL")
# Primeira página do relatório por estado (Apresentação, cards e Características
# Gerais), 13/11/2026: o equivalente estadual de CARACTERISTICAS_DOCS_URL.
CARACTERISTICAS_ESTADO_DOCS_URL = get_config_value("CARACTERISTICAS_ESTADO_DOCS_URL")
# Primeira página do relatório por área de interesse, 23/11/2026 (services/primeira_pagina_area.py).
CARACTERISTICAS_AREA_DOCS_URL = get_config_value("CARACTERISTICAS_AREA_DOCS_URL")
# Relatório de estado e de área com texto, dados e gráficos congelados (beta, 16/11/2026):
# caminho da pasta, montada como volume. Sem ela, estado e área leem banco e Docs como
# sempre. Ver services/relatorio_congelado.py.
RELATORIO_CONGELADO_DIR = get_config_value("RELATORIO_CONGELADO_DIR")
DEMOGRAFIA_DOCS_URL = get_config_value("DEMOGRAFIA_DOCS_URL") or DEFAULT_DOCS_URL
EDUCACAO_DOCS_URL = get_config_value("EDUCACAO_DOCS_URL")
SAUDE_DOCS_URL = get_config_value("SAUDE_DOCS_URL")
ECONOMIA_RENDA_DOCS_URL = get_config_value("ECONOMIA_RENDA_DOCS_URL")
SANEAMENTO_DOCS_URL = get_config_value("SANEAMENTO_DOCS_URL")
HIDRAULICA_DOCS_URL = get_config_value("HIDRAULICA_DOCS_URL")
DB_HOST = get_config_value("DB_HOST")
DB_DATABASE = get_config_value("DB_DATABASE")
DB_USER = get_config_value("DB_USER")
DB_PASSWORD = get_config_value("DB_PASSWORD")
DB_PORT = get_config_value("DB_PORT")
# Cap por query nas views vw_perfil_* (agregações pesadas; vw_perfil_economia passa de
# 30s em produção). Sem isso a conexão fica sem statement_timeout e uma view lenta
# pendura o worker único do uvicorn. 0 desabilita o cap (semântica do Postgres).
DB_STATEMENT_TIMEOUT_MS = int(get_config_value("DB_STATEMENT_TIMEOUT_MS") or "15000")
# Cache em memória de resultados de query (utils/queries/base.py) — evita re-executar
# as mesmas vw_perfil_* pesadas a cada relatório da mesma cidade/macrotema. TTL em
# segundos (default 6h) e nº máximo de entradas (LRU), espelhando o cache de SSR em
# utils/ssr.py.
QUERY_CACHE_TTL_S = int(get_config_value("QUERY_CACHE_TTL_S") or "21600")
QUERY_CACHE_MAX = int(get_config_value("QUERY_CACHE_MAX") or "256")
# Teto do cache de relatórios em disco. Ao ultrapassar, os relatórios mais
# antigos são apagados (eviction FIFO por mtime). Ajustável por env.
REPORT_CACHE_MAX_BYTES = int(get_config_value("REPORT_CACHE_MAX_BYTES") or str(1024 ** 3))  # 1 GiB
# Janela em que um relatório pronto é servido sem regerar. Curta de propósito: o
# gate deduplica cliques em "Gerar" (o único caminho que passa por
# gerar_relatorio_handler — ver frontend/src/App.jsx:123); baixar um relatório já
# existente vai pelo mount estático /output e nunca toca o gate. O TTL também fecha
# as entradas que .data_version não observa — o Google Doc editorial acima de tudo,
# que é revalidado por ETag a cada geração (utils/external/docs.py:329) e ficaria
# até 24h invisível atrás de um HIT.
REPORT_CACHE_TTL_S = int(get_config_value("REPORT_CACHE_TTL_S") or "300")
# Teto do pool de gráficos (grafico_*.png), compartilhados entre cidades e fora do
# teto acima (ver services/cache.py). Sem isso o pool cresce sem limite. Ajustável
# por env.
GRAFICO_CACHE_MAX_BYTES = int(get_config_value("GRAFICO_CACHE_MAX_BYTES") or str(512 * 1024 ** 2))  # 512 MiB
# Uma sentinela mais velha que isto é considerada morta. Era 60s, ancorado nos
# 45.9s medidos em 21/09; a medição de 22/09 no ar-perf deu 58s para o pior caso
# (macrotema=todos, cidade nova), deixando 2s de margem. E o teto de admissão é do
# container enquanto o semáforo de render é por processo, então duas gerações podem
# empilhar no mesmo worker e a espera vira aditiva. Errar pra cima custa bloquear
# aquele relatório por 2 min para o PRÓXIMO usuário; errar pra baixo custa geração
# duplicada em carga normal, que é o que a sentinela existe pra evitar.
SENTINELA_TTL_S = int(get_config_value("SENTINELA_TTL_S") or "120")
# Teto de gerações de fundo simultâneas, no container inteiro. Default = workers.
MAX_GERACOES_EM_VOO = int(get_config_value("MAX_GERACOES_EM_VOO") or "3")

MACROTEMAS = {
    "demografia": {
        "nome": "Demografia",
        "docs_url": DEMOGRAFIA_DOCS_URL,
        "docs_env": "DEMOGRAFIA_DOCS_URL",
        "csv_url": DEMOGRAFIA_CSV_URL,
        "csv_env": "DEMOGRAFIA_CSV_URL",
    },
    "educacao": {
        "nome": "Educação",
        "docs_url": EDUCACAO_DOCS_URL,
        "docs_env": "EDUCACAO_DOCS_URL",
    },
    "saude": {
        "nome": "Saúde",
        "docs_url": SAUDE_DOCS_URL,
        "docs_env": "SAUDE_DOCS_URL",
        "csv_url": SAUDE_CSV_URL,
        "csv_env": "SAUDE_CSV_URL",
    },
    "economia-renda": {
        "nome": "Economia e Renda",
        "docs_url": ECONOMIA_RENDA_DOCS_URL,
        "docs_env": "ECONOMIA_RENDA_DOCS_URL",
        "csv_url": ECONOMIA_RENDA_CSV_URL,
        "csv_env": "ECONOMIA_RENDA_CSV_URL",
    },
    "saneamento": {
        "nome": "Saneamento",
        "docs_url": SANEAMENTO_DOCS_URL,
        "docs_env": "SANEAMENTO_DOCS_URL",
        "csv_url": SANEAMENTO_CSV_URL,
        "csv_env": "SANEAMENTO_CSV_URL",
    },
    "hidraulica": {
        "nome": "Hidráulica",
        "docs_url": HIDRAULICA_DOCS_URL,
        "docs_env": "HIDRAULICA_DOCS_URL",
        "csv_url": HIDRAULICA_CSV_URL,
        "csv_env": "HIDRAULICA_CSV_URL",
    },
}

MACROTEMA_SECOES = {
    "demografia": {
        "numero": "01",
        "titulo": "Demografia",
        "aliases": ["demografia"],
    },
    "educacao": {
        "numero": "02",
        "titulo": "Educação",
        "aliases": ["educacao", "educação"],
    },
    "saude": {
        "numero": "03",
        "titulo": "Saúde",
        "aliases": ["saude", "saúde"],
    },
    "economia-renda": {
        "numero": "04",
        "titulo": "Economia e Renda",
        "aliases": ["economia", "economia e renda"],
    },
    "saneamento": {
        "numero": "05",
        "titulo": "Infraestrutura e Saneamento",
        "aliases": ["saneamento", "infraestrutura e saneamento"],
    },
    "hidraulica": {
        "numero": "06",
        "titulo": "Segurança Hídrica",
        "aliases": ["hidraulica", "hidráulica", "seguranca hidrica", "segurança hídrica"],
    },
}

OUTPUT_DIR = BASE_DIR / "output"
CITIES_FILE = BASE_DIR / "citys.txt"

def resolve_csv_source(source: str | None, env_name: str = "CSV_URL") -> str | Path:
    if not source:
        raise HTTPException(
            status_code=500,
            detail=f"{env_name} não configurado. Defina no arquivo .config, .env ou nas variáveis de ambiente.",
        )

    parsed = urlparse(source)

    if parsed.scheme in {"http", "https"}:
        sheets_url = build_google_sheets_csv_url(source)
        if sheets_url:
            return sheets_url
        return source

    csv_path = Path(source).expanduser()

    if not csv_path.is_absolute():
        csv_path = BASE_DIR / csv_path

    if not csv_path.exists():
        raise HTTPException(
            status_code=500,
            detail=f"Arquivo CSV não encontrado: {csv_path}",
        )

    return csv_path


def require_config_value(value: str | None, env_name: str) -> str:
    if not value:
        raise HTTPException(
            status_code=500,
            detail=f"{env_name} não configurado. Defina no arquivo .config, .env ou nas variáveis de ambiente.",
        )
    return value
  

def _parse_google_sheets_file_id(value: str) -> str | None:
    if "/d/" in value:
        marker = value.split("/d/", 1)[1]
        return marker.split("/", 1)[0]

    parsed = urlparse(value)
    query = parse_qs(parsed.query)

    if query.get("id") and "docs.google.com" in parsed.netloc:
        return query["id"][0]

    if parsed.netloc and "docs.google.com" in parsed.netloc and parsed.path:
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 3 and parts[0] == "spreadsheets" and parts[1] == "d":
            return parts[2]

    if "/" not in value and len(value) > 20:
        return value

    return None


def _parse_google_sheets_gid(value: str) -> str:
    parsed = urlparse(value)
    query = parse_qs(parsed.query)
    if query.get("gid"):
        return query["gid"][0]

    if parsed.fragment:
        fragment_query = parse_qs(parsed.fragment)
        if fragment_query.get("gid"):
            return fragment_query["gid"][0]

        match = re.search(r"gid=(\d+)", parsed.fragment)
        if match:
            return match.group(1)

    return "0"


def build_google_sheets_csv_url(value: str) -> str | None:
    file_id = _parse_google_sheets_file_id(value)
    if not file_id:
        return None

    gid = _parse_google_sheets_gid(value)
    return f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=csv&gid={gid}"
