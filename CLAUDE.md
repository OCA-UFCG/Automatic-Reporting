# CLAUDE.md

## Project

Automatic-Reporting is SUDENE's municipal report generator: a FastAPI service that
builds per-city, per-macrotheme reports as HTML and PDF. Each report combines three
sources — tabular data (PostgreSQL views/tables, with Google Sheets CSV as fallback),
editorial prose (one Google Doc per macrotheme), and charts (matplotlib) — renders
them through a React SSR layer, and converts the result to PDF with WeasyPrint. It is
the backend behind the sibling `data-nordeste-frontend` portal.

There are eight macrotemas (demografia, educação, saúde, economia-renda, hidráulica,
desenvolvimento-social, meio-ambiente, saneamento). The data is real and lives in the
Data Nordeste PostgreSQL instance — this repo ships no dump or migrations, so the full
pipeline only runs against that database (see README for credentials).

Companion docs, read them instead of re-deriving their content:

- `docs/ARCHITECTURE.md` — the pipeline end to end: data → docs → placeholders →
  React SSR → PDF, the directory map, the SSR props dictionary, and the build steps
  (pt-BR). The authoritative architecture reference.
- `README.md` — local setup, env, and Docker flow (pt-BR).
- `.env.example` — the authoritative list of environment variable names (CSV URLs,
  Doc URLs, DB connection). Never commit a real `.env`.
- `docs/editorial/` — the rules editors follow when writing a macrotheme's Google Doc
  (block markers, `$placeholders`, editorial conditionals).
- `docs/relatorio-por-estado.md` — the state report (`/relatorio/Paraíba`): flow,
  state matviews (`auto_relatorios_est`, gamma DB only), state Docs, and the
  checklist to bring a theme online (pt-BR).

## Learning is part of the work

This team builds software and teaches people to build it at the same time. Both count.
A session succeeds when it produces a correct change _and_ a developer who can explain
and defend it in review. Everyone is new to some subsystem here — the data layer, the
Docs template language, the SSR/PDF pipeline.

**Confirm the diagnosis before applying a fix.** Say what you believe is broken and
why in two or three sentences, point at the `file:line`, and get the developer's
confirmation before editing. A fix they cannot explain is a fix they cannot review.

Other moments worth one focused question:

- **Ambiguous request** — restate the problem in your own words and get a yes before
  writing code. Cheaper than a wrong implementation.
- **Failing test or crash** — show the real output and ask what they think caused it
  before diagnosing. Hypothesis first; patching until green is not the skill.
- **Two valid approaches** — present both with the tradeoff in one line each and let
  them choose. Don't silently pick.
- **Touching a guard** — the DB `statement_timeout`, the view/CSV fallback, the
  `nm_mun` canonicalization, the placeholder tolerance (see _Guards_ below). Explain
  what breaks if it goes, then get an explicit yes.
- **Root cause is outside this repo** — the data lives in Data Nordeste's PostgreSQL,
  the prose in Google Docs editable by non-devs. If the number is wrong in the view or
  the sentence is wrong in the Doc, no Python edit fixes it. Say so plainly.
- **Change is done** — summarize what changed and why, in the shape of a commit message
  they can reuse, and check it matches their understanding.

Limits, so this stays help and not friction: one focused question, never a quiz; never
withhold an answer to teach — explain, then confirm; if they say just do it, or
production is broken, fix first and teach after. Mechanical work — typos, formatting,
renames — needs no checkpoint.

## Commands

```bash
cp .env.example .env         # fill in CSV/Doc URLs and DB connection; never commit it
npm install                  # root workspaces: frontend + report
npm run build -w report      # SSR bundle (report/ssr-dist) — required before the API renders
npm run build -w frontend    # browser SPA

uvicorn main:app --reload    # http://localhost:8000 ; spawns the node SSR server on startup
```

To generate a report by hand: `GET /relatorio/{cidade}?macrotema=saneamento` (e.g.
`Campina Grande (PB)`). It writes `output/relatorio_<slug>.{html,pdf}` and returns the
HTML. `GET /cities` and `GET /macrotemas` are cheap health/list endpoints.

**Real data needs the DB tunnel first** (see _Guards_). Without it every `buscar_*`
returns `None` and the report falls back to CSV or leaves placeholders empty.

Validation before finishing a change:

- `ruff check .` — always.
- `python -m pytest` — when touching data, rendering, or plotting logic, and for every
  bug fix.
- `npm run build -w report` — after editing anything under `report/src` (the SSR
  React components); the running API uses the built bundle, not the source.

## Architecture

Read `docs/ARCHITECTURE.md` for the pipeline (data → Docs → placeholders → React SSR
→ PDF), the directory map and the SSR props. Entry point:
`services/generation.py:gerar_relatorio_handler`.

## Guards you must not soften

- **The DB is reached through an SSH tunnel.** `.env` points `DB_HOST/DB_PORT` at a
  local forwarded port, not the database directly; bring the tunnel up before anything
  that touches the DB or `psycopg2` times out. Ask the team for the host and tunnel
  command — they are not in this repo.
- **`executar_query` swallows errors and returns `None`** by design — a failing query
  becomes "no data", not an exception. Don't turn that into a raise; the report is
  meant to degrade (CSV fallback / empty placeholder), not 500.
- **Never `SELECT *` a `vw_perfil_*` view without a `statement_timeout` and a specific
  city in `WHERE`.** These are heavy aggregations; running several unbounded ones at
  once can exhaust the database host's memory.
- **The view is primary, CSV is the fallback** (PR #91). Keep both paths working; a
  view that lacks a city must fall through to CSV, not error.
- **A placeholder with no value stays literal in the output** (e.g. `$esgoto_rede_2022`
  prints raw). It doesn't crash, but it's a visible bug — closing those gaps is why the
  views are primary. A `namespace.$campo` whose namespace is another view (e.g.
  `demografia.$nm_mun` in a saneamento report) resolves against the merged `contexto`.
- **`nm_mun` is canonicalized to `"Cidade (UF)"`** in `generation.py` before the
  downstream `buscar_*` run, because their joins match `nm_mun` case-sensitively. Don't
  pass the user's raw typed name through.
- **Charts insert into the Doc by caption regex** (`GRAFICOS_AUTO_MARCADOR` in
  `services/generation.py`): the marker is injected above a `Figura N – <legenda>` line
  that the regex matches. No caption in the Doc → no chart. The Doc is edited by
  non-devs; coordinate the caption text with them.
- **The map needs shapefiles that aren't in the repo** (`scripts/download_map_shapes.py`,
  `MAP_SHAPE_ZIP_URL`), and the **VM runs in UTC** (log timestamps are UTC; BRT = −3h).

## Code style

- Match the surrounding code — this is a Python codebase with **pt-BR names and
  comments**; keep that language in new code near existing pt-BR code.
- `buscar_*` functions are pure and flat: input `(nome, uf)`, output a `{placeholder:
  valor}` dict or `None`. No side effects, no rendering.
- Prefer reading from the merged `contexto` over adding a new query when the value is
  already there.

## Comments

- Keep existing comments; they carry intent and provenance. Don't strip them on refactor.
- Reference PR/issue numbers when a line exists because of a specific fix (e.g. the
  primary-view migration is PR #91).

## Tests

- Chart tests feed a synthetic `contexto` and assert the PNG is written — they must not
  touch the database. Query tests that need the DB are the exception, not the rule.
- Every new chart or query gets a test; every bug fix gets a regression test.

## Git conventions

- **Conventional-commit-style subjects** (`feat:`, `fix:`, `chore:`, `docs:`, with a
  scope like `feat(saneamento):`). The `git log` history predates this and contains
  invalid types (`add: ...`) — do not infer the style from it.
- **Commit only when asked**, one concern per branch.
- **No `Co-Authored-By` trailer** — matching the team's convention in
  `data-nordeste-frontend`: agent-assisted commits are not marked; the developer in
  `git config user.name` is the author and answers for the change.
