"""format_detect.py — Detecção automática do formato da partida (5v5 ou 6v6).

No 6v6 a scoreboard do TAB não é a do 5v5 com uma linha a mais: as linhas
encolhem (44 → 37,5 px na base 720p) e a tabela inimiga começa ~5 px mais acima
(391 em vez de 396). É essa diferença que decide o formato, comparando três
faixas horizontais da captura:

  vão    (384-388): entre os times, fora da tabela nos DOIS formatos;
  sonda  (392,5-394,5): já é tabela no 6v6, ainda é vão no 5v5;
  linha  (398-401): dentro da tabela inimiga nos DOIS formatos.

A sonda se parece com a linha ⇒ 6v6; com o vão ⇒ 5v5. A comparação é RELATIVA (a
captura contra ela mesma), então não depende da cor do time inimigo, que o jogo
deixa trocar nas opções de daltonismo, nem do cenário escurecido atrás da tabela.
Medido nas 9 capturas 5v5 de tests/fixtures e nos quadros 6v6 do replay (soma das
diferenças RGB): a sonda fica a 0-9 do lado certo e a 107-212 do outro.

Sem contraste entre vão e linha (não é a scoreboard, ou o TAB ainda está
abrindo/fechando) não há o que medir: vale o 5v5.
"""

from __future__ import annotations

import numpy as np
from PIL.Image import Image

from owpick.core.team_format import FORMAT_5V5, FORMAT_6V6, TeamFormat
from owpick.infra import datasource
from owpick.log import get_logger

log = get_logger("format_detect")

# Contraste mínimo (soma das diferenças RGB) entre a linha inimiga e o vão para a
# captura ser tratada como scoreboard. As capturas reais ficam acima de 100.
MIN_CONTRAST = 40.0

# Cabeçalho da tabela: barra clara e neutra. Um pixel é do cabeçalho se for claro
# (canal mínimo) e sem cor (diferença entre canais).
_HEADER_MIN_LEVEL = 170
_HEADER_MAX_CHROMA = 30


def _base_scale(full_img: Image, layout: dict) -> tuple[float, float]:
    base = layout.get("base_resolution", {})
    return full_img.width / base.get("width", 1280), full_img.height / base.get("height", 720)


def _band_color(full_img: Image, band: dict, columns: dict, sx: float, sy: float) -> np.ndarray:
    """Cor mediana (RGB) de uma faixa — a mediana ignora os nicks sobre a linha."""
    top = round(band["top"] * sy)
    bottom = max(top + 1, round((band["top"] + band["height"]) * sy))
    left = round(columns["left"] * sx)
    right = round((columns["left"] + columns["width"]) * sx)
    crop = full_img.crop((left, top, right, bottom)).convert("RGB")
    return np.median(np.asarray(crop, dtype=np.float32).reshape(-1, 3), axis=0)


def detect(full_img: Image, layout: dict | None = None) -> TeamFormat:
    """Formato da partida na captura; 5v5 quando não dá para decidir."""
    if layout is None:
        layout = datasource.load_layout()
    cfg = layout.get("format_detection")
    if not cfg or FORMAT_6V6.name not in layout.get("formats", {}):
        return FORMAT_5V5

    sx, sy = _base_scale(full_img, layout)
    gap, probe, row = (
        _band_color(full_img, cfg[name], cfg["columns"], sx, sy) for name in ("gap", "probe", "row")
    )
    contrast = float(np.abs(row - gap).sum())
    to_gap = float(np.abs(probe - gap).sum())
    to_row = float(np.abs(probe - row).sum())
    if contrast < MIN_CONTRAST:
        fmt = FORMAT_5V5
    else:
        fmt = FORMAT_6V6 if to_row < to_gap else FORMAT_5V5
    log.debug(
        "formato %s (contraste=%.0f, sonda-vão=%.0f, sonda-linha=%.0f)",
        fmt.name,
        contrast,
        to_gap,
        to_row,
    )
    return fmt


def table_left(full_img: Image, layout: dict) -> float | None:
    """Borda esquerda da tabela (na base do layout), lida no cabeçalho claro.

    A tabela é centralizada na tela e alarga quando a partida ganha colunas de
    perk, então a borda anda. Parte de uma coluna que está sempre dentro da tabela
    e segue para a esquerda enquanto o pixel for do cabeçalho — assim um overlay
    claro fora da tabela não confunde. None se ali não houver cabeçalho.
    """
    cfg = layout.get("format_detection", {}).get("header")
    if not cfg:
        return None
    sx, sy = _base_scale(full_img, layout)
    top = round(cfg["top"] * sy)
    bottom = max(top + 1, round((cfg["top"] + cfg["height"]) * sy))
    crop = full_img.crop((0, top, round(cfg["inside_x"] * sx) + 1, bottom)).convert("RGB")
    line = np.median(np.asarray(crop, dtype=np.float32), axis=0)  # (largura, 3)
    is_header = (line.min(axis=1) > _HEADER_MIN_LEVEL) & (
        line.max(axis=1) - line.min(axis=1) < _HEADER_MAX_CHROMA
    )
    if not is_header[-1]:
        return None
    outside = np.flatnonzero(~is_header)
    return (int(outside[-1]) + 1 if outside.size else 0) / sx
