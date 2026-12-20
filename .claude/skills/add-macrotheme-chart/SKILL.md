---
name: add-macrotheme-chart
description: Passo a passo para adicionar ou alterar um gráfico de macrotema (dados, plot, wiring em generation.py, marcador no Doc, teste). Use quando pedirem um gráfico novo ou mudança em um gráfico existente de um macrotema.
---

# Adding or changing a macrotheme chart

The recurring task. Mirror an existing theme (`plotting/saude.py` and the `saude` block
in `generation.py` are the fullest example):

1. **Data** — if the chart's numbers are already columns on the perfil view, read them
   straight from `contexto`; otherwise add a `buscar_*` in `utils/queries/<tema>.py`
   against the raw schema and merge it into `contexto` in `generation.py`.
2. **Plot** — add `gerar_grafico_<nome>(cidade, OUTPUT_DIR, safe_city) -> str` in
   `plotting/<tema>.py`. Reuse the formatting helpers; raise `ValueError` when data is
   missing so `generation.py` can skip the chart with a warning.
3. **Wire** — call it under `if macrotema_slug == "<tema>":` and store the filename in
   `graficos_por_placeholder["grafico_<nome>"]`.
4. **Insert** — add a `(nome_grafico, legenda_regex)` entry to
   `GRAFICOS_AUTO_MARCADOR["<tema>"]` matching the Doc's `Figura N – <legenda>`, **and**
   make sure that caption exists in the Google Doc.
5. **Test** — a `tests/test_<tema>_chart.py` that feeds a synthetic `contexto` and
   asserts the PNG is written (no DB).
