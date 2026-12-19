"""
coletar_stats3.py  –  v1.0
==========================
Gera `data/stats_inputs.csv` com winrate/pickrate por mapa de MESTRE + GRÃO-MESTRE,
estimados por `tools/stats_bayes.py` a partir das rates oficiais da Blizzard.
Ver DOCUMENTACAO.md, "Stats de meta (Mestre + GM, estimador bayesiano)".

Por que não a página de GM crua (`coletar_stats2.py`)
----------------------------------------------------
A Blizzard só mostra dados desde o início do patch MAIS RECENTE (até um patch de
correção de bugs zera a janela), e em GM a amostra POR MAPA é minúscula: no
começo de um patch aparecem winrates de 0% e 100% que, crus, decidiriam o
MetaStrength. Este coletor baixa mais fontes e deixa o estimador pesar cada uma
pelo que os próprios dados justificam:

  * Mestre e GM da região-alvo, por mapa e no agregado de todos os mapas;
  * todos os ranks da região-alvo (amostra enorme: âncora da força do herói e
    do efeito de cada mapa);
  * Mestre e GM das regiões auxiliares no mesmo patch (`--regioes-aux`);
  * as coletas de patches anteriores guardadas em `data/stats_history/`, com
    desconto por recência e por discrepância.

Cada coleta fica em `data/stats_history/<início-do-patch>_<região>.json`, uma
por patch e região: coletar de novo no mesmo patch SUBSTITUI o arquivo (a
janela da Blizzard é cumulativa, a coleta nova contém a antiga). A pasta é o
histórico que dá peso aos patches anteriores — commite-a junto com o CSV. Ela
NÃO entra no executável (packaging/overwatch.spec lista os arquivos de data/).

Uso
---
  python tools/coletar_stats3.py [destino.csv] [opções]

  destino.csv          padrão: data/stats_inputs.csv do repositório
  --regiao R           região-alvo (padrão Americas; aceita AMER/EU/ASIA)
  --regioes-aux A,B    regiões auxiliares do mesmo patch (padrão Europe,Asia;
                       --regioes-aux "" desliga)
  --historico DIR      pasta das coletas (padrão data/stats_history)
  --inicio-patch DATA  início do patch atual (AAAA-MM-DD); padrão: a data do
                       patch mais recente nas patch notes oficiais
  --sem-coleta         não baixa nada: reestima com as coletas já salvas
  --sem-historico      ignora as coletas de patches anteriores
  --meia-vida DIAS     meia-vida da recência (padrão 28)

São ~96 páginas da região-alvo (3 tiers x 32: o agregado + 31 mapas) e ~64 por
região auxiliar, com pausa de 1,5–3 s entre elas: ~12 min com as duas regiões
auxiliares (~224 páginas).
"""

from __future__ import annotations

import argparse
import csv
import html
import importlib.util
import json
import logging
import os
import random
import re
import sys
import time
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np

_TOOLS = Path(__file__).resolve().parent
_REPO_ROOT = _TOOLS.parent
sys.path.insert(0, str(_REPO_ROOT / "src"))

from owpick.core import heroes  # noqa: E402 — fonte única de heróis e mapas


def _carrega_tool(nome: str) -> ModuleType:
    """Importa um script irmão de tools/ (a pasta não é um pacote)."""
    if nome in sys.modules:
        return sys.modules[nome]
    spec = importlib.util.spec_from_file_location(nome, _TOOLS / f"{nome}.py")
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo  # as dataclasses do módulo exigem o registro
    spec.loader.exec_module(modulo)
    return modulo


cs2: Any = _carrega_tool("coletar_stats2")  # download, parse, URLs e formato do CSV
sb: Any = _carrega_tool("stats_bayes")  # o estimador (puro, sem I/O)

log = logging.getLogger("coletar_stats3")

# ─────────────────────────────────────────────────────────────────────────────
#  Configuração
# ─────────────────────────────────────────────────────────────────────────────
VERSAO = "1.0"
FORMATO = 1  # versão do formato dos arquivos de data/stats_history/
FONTE = "overwatch.blizzard.com/en-us/rates (input=PC, role=All, rq=1)"
PATCH_NOTES_URL = "https://overwatch.blizzard.com/en-us/news/patch-notes/"
PAGINA_AGREGADA = "all-maps"
TIERS_ALVO: tuple[str, ...] = (*sb.TIERS_ALTOS, sb.TIER_REFERENCIA)
TIERS_AUX: tuple[str, ...] = tuple(sb.TIERS_ALTOS)
REGIOES_AUX_PADRAO = "Europe,Asia"
PASTA_HISTORICO = _REPO_ROOT / "data" / "stats_history"
DESTINO_PADRAO = _REPO_ROOT / "data" / "stats_inputs.csv"
IDADE_MAX_DIAS = 180  # patch mais velho que isso não entra (peso < 2^-6)
MIN_HEROIS_PAGINA = 20  # página com menos heróis reconhecidos = falha de coleta
MIN_MAPAS = 20  # um tier precisa de pelo menos isso de mapas com dados

# página -> herói (nome canônico) -> [winrate, pickrate] (None = sem dado)
Paginas = dict[str, dict[str, list[float | None]]]
Coleta = dict[str, Paginas]  # tier -> páginas

# ─────────────────────────────────────────────────────────────────────────────
#  Início do patch (patch notes oficiais)
# ─────────────────────────────────────────────────────────────────────────────
# Cada patch tem uma âncora id="patch-AAAA-MM-DD" e o título
# "Overwatch Retail Patch Notes – December 11, 2026"; as duas formas são lidas.
_ANCORA_PATCH_RE = re.compile(r'id="patch-(\d{4})-(\d{2})-(\d{2})"')
_TITULO_PATCH_RE = re.compile(r"Patch Notes\s*[–—-]\s*([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})")
_MESES = {
    nome: i
    for i, nome in enumerate(
        (
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ),
        start=1,
    )
}


def _data(ano: int, mes: int, dia: int) -> date | None:
    try:
        return date(ano, mes, dia)
    except ValueError:
        return None


def datas_de_patch(page_html: str) -> list[date]:
    """Datas dos patches listados na página de patch notes (ordem crescente)."""
    texto = html.unescape(page_html)
    datas: set[date] = set()
    for m in _ANCORA_PATCH_RE.finditer(texto):
        d = _data(int(m[1]), int(m[2]), int(m[3]))
        if d:
            datas.add(d)
    for m in _TITULO_PATCH_RE.finditer(texto):
        mes = _MESES.get(m[1])
        d = _data(int(m[3]), mes, int(m[2])) if mes else None
        if d:
            datas.add(d)
    return sorted(datas)


def inicio_do_patch(page_html: str, hoje: date) -> date | None:
    """Início da janela de dados da Blizzard: o patch mais recente até hoje."""
    datas = [d for d in datas_de_patch(page_html) if d <= hoje]
    return datas[-1] if datas else None


# ─────────────────────────────────────────────────────────────────────────────
#  Coleta
# ─────────────────────────────────────────────────────────────────────────────
_SELECT_MAPAS_RE = re.compile(r'<select[^>]*id="filter-map-select"[^>]*>(.*?)</select>', re.S)
_OPCAO_RE = re.compile(r'<option[^>]*\bvalue="([^"]+)"')


def mapas_fora_do_projeto(page_html: str) -> list[str]:
    """Slugs do filtro de mapas da Blizzard que o projeto não conhece."""
    m = _SELECT_MAPAS_RE.search(html.unescape(page_html))
    if not m:
        return []
    conhecidos = {cs2.BLIZZARD_SLUGS.get(s, s) for _n, s, _t in cs2.MAPS}
    return sorted(set(_OPCAO_RE.findall(m.group(1))) - conhecidos - {PAGINA_AGREGADA})


def herois_da_pagina(
    dados: dict[str, dict], herois: Sequence[str]
) -> dict[str, list[float | None]]:
    """{nome canônico: [winrate, pickrate]} a partir do parse da Blizzard."""
    pagina: dict[str, list[float | None]] = {}
    for h in herois:
        st = cs2.match_hero(h, dados)
        if st is not None:
            pagina[h] = [st["winrate"], st["pickrate"]]
    return pagina


def _pausa() -> None:
    time.sleep(random.uniform(cs2.DELAY_MIN, cs2.DELAY_MAX))


def coleta_regiao(
    regiao: str,
    tiers: Sequence[str],
    herois: Sequence[str],
    baixa: Callable[[str], str | None],
    pausa: Callable[[], None] = _pausa,
) -> tuple[Coleta, list[str]]:
    """Baixa o agregado e cada mapa do projeto em cada tier da região.

    Devolve (coleta, mapas da Blizzard fora do projeto). Página que não
    respondeu ou sem heróis reconhecidos fica de fora; página IDÊNTICA ao
    agregado também — é o que a Blizzard devolve para um slug que ela não
    reconhece (o bug do Grímsvötn até a v1.2.18).
    """
    paginas = [PAGINA_AGREGADA] + [slug for _n, slug, _t in cs2.MAPS]
    coleta: Coleta = {}
    novos: list[str] = []
    for tier in tiers:
        coleta[tier] = {}
        for slug in paginas:
            page_html = baixa(cs2.build_url(slug, regiao, tier))
            pausa()
            if not page_html:
                log.warning(f"  {regiao}/{tier}/{slug}: sem resposta")
                continue
            if slug == PAGINA_AGREGADA and not novos:
                novos = mapas_fora_do_projeto(page_html)
            dados = herois_da_pagina(cs2.parse_stats(page_html), herois)
            if len(dados) < MIN_HEROIS_PAGINA:
                log.warning(
                    f"  {regiao}/{tier}/{slug}: só {len(dados)} heróis reconhecidos — descartada"
                )
                continue
            coleta[tier][slug] = dados
        agregado = coleta[tier].get(PAGINA_AGREGADA)
        for slug in [s for s in coleta[tier] if s != PAGINA_AGREGADA]:
            if agregado is not None and coleta[tier][slug] == agregado:
                log.warning(
                    f"  {regiao}/{tier}/{slug}: idêntica ao agregado (slug não reconhecido "
                    "pela Blizzard?) — descartada"
                )
                del coleta[tier][slug]
        n_mapas = sum(1 for s in coleta[tier] if s != PAGINA_AGREGADA)
        log.info(f"  {regiao}/{tier}: agregado {'ok' if agregado else 'AUSENTE'}, {n_mapas} mapas")
    return coleta, novos


def problemas_do_tier(paginas: Paginas) -> list[str]:
    """O que falta para um tier ser usável (lista vazia = ok)."""
    erros = []
    if PAGINA_AGREGADA not in paginas:
        erros.append("sem a página de todos os mapas")
    n = sum(1 for s in paginas if s != PAGINA_AGREGADA)
    if n < MIN_MAPAS:
        erros.append(f"só {n} mapas com dados (mínimo {MIN_MAPAS})")
    return erros


# ─────────────────────────────────────────────────────────────────────────────
#  Histórico (data/stats_history/)
# ─────────────────────────────────────────────────────────────────────────────
def nome_do_arquivo(inicio: date, regiao: str) -> str:
    return f"{inicio.isoformat()}_{regiao}.json"


def json_da_coleta(
    regiao: str, inicio: date, coletado_em: date, tiers: Coleta, nota: str = ""
) -> str:
    """Serializa uma coleta com UMA página (herói -> [winrate, pickrate]) por
    linha: o arquivo fica legível e o diff no git mostra o mapa que mudou."""
    cabecalho = {
        "formato": FORMATO,
        "regiao": regiao,
        "inicio_do_patch": inicio.isoformat(),
        "coletado_em": coletado_em.isoformat(),
        "fonte": FONTE,
        "nota": nota,
    }
    linhas = ["{"]
    linhas += [
        f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}," for k, v in cabecalho.items()
    ]
    linhas.append('  "tiers": {')
    for i, (tier, paginas) in enumerate(tiers.items()):
        linhas.append(f"    {json.dumps(tier)}: {{")
        for j, (slug, valores) in enumerate(paginas.items()):
            virgula = "," if j < len(paginas) - 1 else ""
            linhas.append(
                f"      {json.dumps(slug)}: {json.dumps(valores, ensure_ascii=False)}{virgula}"
            )
        linhas.append("    }" + ("," if i < len(tiers) - 1 else ""))
    linhas += ["  }", "}"]
    return "\n".join(linhas) + "\n"


def grava_coleta(
    pasta: Path, regiao: str, inicio: date, coletado_em: date, tiers: Coleta, nota: str = ""
) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome_do_arquivo(inicio, regiao)
    caminho.write_text(
        json_da_coleta(regiao, inicio, coletado_em, tiers, nota), encoding="utf-8", newline="\n"
    )
    return caminho


def le_coleta(caminho: Path) -> dict[str, Any]:
    """Lê e valida um arquivo do histórico (ValueError se inválido)."""
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    if not isinstance(dados, dict) or dados.get("formato") != FORMATO:
        raise ValueError("formato desconhecido")
    for chave in ("regiao", "inicio_do_patch", "coletado_em", "tiers"):
        if chave not in dados:
            raise ValueError(f"falta o campo '{chave}'")
    date.fromisoformat(dados["inicio_do_patch"])
    date.fromisoformat(dados["coletado_em"])
    if not isinstance(dados["tiers"], dict):
        raise ValueError("'tiers' não é um objeto")
    return dados


def coletas_salvas(pasta: Path) -> list[dict[str, Any]]:
    """Todas as coletas válidas da pasta (as inválidas são avisadas e puladas)."""
    if not pasta.is_dir():
        return []
    salvas = []
    for caminho in sorted(pasta.glob("*.json")):
        try:
            salvas.append(le_coleta(caminho))
        except (OSError, ValueError) as e:
            log.warning(f"Ignorando {caminho.name}: {e}")
    return salvas


def seleciona_fontes(
    salvas: Sequence[dict[str, Any]],
    regiao: str,
    inicio: date,
    regioes_aux: Sequence[str],
    com_historico: bool = True,
    idade_max: int = IDADE_MAX_DIAS,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """(coleta atual, fontes auxiliares) para o patch que começou em `inicio`.

    Auxiliares: patches ANTERIORES da região-alvo (até `idade_max` dias) e as
    regiões auxiliares no MESMO patch.
    """
    atual = None
    fontes = []
    for dados in salvas:
        ini = date.fromisoformat(dados["inicio_do_patch"])
        reg = dados["regiao"]
        if reg == regiao and ini == inicio:
            atual = dados
        elif reg == regiao and ini < inicio:
            if com_historico and (inicio - ini).days <= idade_max:
                fontes.append(dados)
        elif reg in regioes_aux and ini == inicio:
            fontes.append(dados)
    return atual, fontes


# ─────────────────────────────────────────────────────────────────────────────
#  Conversão para o estimador
# ─────────────────────────────────────────────────────────────────────────────
def _taxa(valor: Any) -> float:
    if isinstance(valor, bool) or not isinstance(valor, int | float) or valor < 0:
        return float("nan")
    return float(valor)


def tierdata(paginas: Paginas, herois: Sequence[str], slugs: Sequence[str]) -> Any:
    """Páginas de um tier -> stats_bayes.TierData (NaN = sem dado).

    Herói ou mapa que não existe mais no projeto é ignorado; herói novo (sem
    dado numa coleta antiga) fica NaN.
    """
    idx = {heroes.normalize_hero_name(h): i for i, h in enumerate(herois)}
    col = {s: j for j, s in enumerate(slugs)}
    n_h, n_m = len(herois), len(slugs)
    wr, pr = np.full((n_h, n_m), np.nan), np.full((n_h, n_m), np.nan)
    wr_all, pr_all = np.full(n_h, np.nan), np.full(n_h, np.nan)
    for pagina, valores in paginas.items():
        j = col.get(pagina)
        if j is None and pagina != PAGINA_AGREGADA:
            continue
        for nome, par in valores.items():
            i = idx.get(heroes.normalize_hero_name(nome))
            if i is None or not isinstance(par, list) or len(par) != 2:
                continue
            w, p = _taxa(par[0]), _taxa(par[1])
            if j is None:
                wr_all[i], pr_all[i] = w, p
            else:
                wr[i, j], pr[i, j] = w, p
    return sb.TierData(wr, pr, wr_all, pr_all)


def snapshot(dados: dict[str, Any], herois: Sequence[str], slugs: Sequence[str]) -> Any:
    """Coleta salva -> stats_bayes.Snapshot."""
    return sb.Snapshot(
        coletado_em=date.fromisoformat(dados["coletado_em"]),
        inicio_patch=date.fromisoformat(dados["inicio_do_patch"]),
        tiers={t: tierdata(p, herois, slugs) for t, p in dados["tiers"].items()},
        regiao=dados["regiao"],
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Saída
# ─────────────────────────────────────────────────────────────────────────────
def grava_csv(
    destino: Path, herois: Sequence[str], roles: Sequence[str], wr: np.ndarray, pr: np.ndarray
) -> int:
    """Grava o stats_inputs.csv (mesmo formato do coletar_stats2). Escreve num
    temporário e troca no fim: uma falha no meio não deixa CSV pela metade."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_name(destino.name + ".tmp")
    n = 0
    with open(temporario, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=cs2.CSV_FIELDS)
        writer.writeheader()
        for j, (nome, slug, modo) in enumerate(cs2.MAPS):
            for i, h in enumerate(herois):
                writer.writerow(
                    {
                        "map": nome,
                        "map_type": modo,
                        "map_slug": slug,
                        "hero": h,
                        "role": roles[i],
                        "winrate": cs2.fmt(float(wr[i, j])),
                        "pickrate": cs2.fmt(float(pr[i, j])),
                    }
                )
                n += 1
    os.replace(temporario, destino)
    return n


def resumo(diag: dict[str, Any], nomes_mapas: Sequence[str]) -> list[str]:
    """Diagnóstico legível: o ruído de cada tier e de onde veio cada número."""
    linhas = [f"Expoente da pickrate no ruído (γ): {diag['gamma']}"]
    for tier, info in diag["tiers"].items():
        mais = ", ".join(nomes_mapas[int(i)] for i in info["mapas_mais_jogados"])
        linhas.append(
            f"{tier}: ruído K = {info['K']:.1f}, β = {info['beta']:.2f}; mapas mais jogados: {mais}"
        )
    linhas.append(f"Alto rank x todos os ranks (τ_W): {diag['tau_heroi']:.2f} pp")
    linhas.append(
        f"Efeito de mapa: β = {diag['beta_mapa']:.2f}, τ = {diag['tau_mapa']:.2f} pp "
        f"(estimado {diag['tau_mapa_ml']:.2f})"
    )
    for f in diag["historico"]:
        nome = f"região {f['regiao']}" if f["outra_regiao"] else f"patch de {f['inicio_patch']}"
        linhas.append(
            f"Fonte {nome}: idade {f['idade_dias']:.0f} d (variância x{f['fator_recencia']:.2f}), "
            f"deriva herói {f['deriva_heroi']:.2f} pp / mapa {f['deriva_mapa']:.2f} pp, "
            f"peso herói {100 * f['peso_heroi']:.1f}% / mapa {100 * f['peso_mapa']:.1f}%"
        )
    p = diag["peso_medio"]
    linhas.append(
        "Nível do herói, peso médio: "
        f"todos os ranks {100 * p['heroi_ancora_todos_os_ranks']:.1f}%, "
        f"Mestre+GM atual {100 * p['heroi_alto_rank_patch_atual']:.1f}%, "
        f"outras regiões {100 * p['heroi_outras_regioes']:.1f}%, "
        f"patches anteriores {100 * p['heroi_patches_anteriores']:.1f}%"
    )
    linhas.append(
        "Efeito do mapa, peso médio: "
        f"todos os ranks {100 * p['mapa_efeito_todos_os_ranks']:.1f}%, "
        f"outras regiões {100 * p['mapa_outras_regioes']:.1f}%, "
        f"patches anteriores {100 * p['mapa_patches_anteriores']:.1f}%"
    )
    linhas.append(
        f"Peso médio do dado POR MAPA de Mestre+GM atual: {100 * p['obs_mapa_patch_atual']:.1f}%"
    )
    linhas.append(f"Incerteza mediana do winrate: ±{diag['incerteza_mediana_pp']:.2f} pp")
    return linhas


# ─────────────────────────────────────────────────────────────────────────────
#  Pipeline
# ─────────────────────────────────────────────────────────────────────────────
def _argumentos(argv: Sequence[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="coletar_stats3",
        description="Stats de meta por mapa (Mestre + GM) pelo estimador bayesiano.",
    )
    ap.add_argument("destino", nargs="?", default=str(DESTINO_PADRAO))
    ap.add_argument("--regiao", default=cs2.DEFAULT_REGION)
    ap.add_argument("--regioes-aux", default=REGIOES_AUX_PADRAO)
    ap.add_argument("--historico", default=str(PASTA_HISTORICO))
    ap.add_argument("--inicio-patch", type=date.fromisoformat, default=None)
    ap.add_argument("--sem-coleta", action="store_true")
    ap.add_argument("--sem-historico", action="store_true")
    ap.add_argument("--meia-vida", type=float, default=sb.MEIA_VIDA_DIAS)
    return ap.parse_args(argv)


def main(
    argv: Sequence[str] | None = None,
    hoje: date | None = None,
    baixa: Callable[[str], str | None] | None = None,
    pausa: Callable[[], None] = _pausa,
) -> int:
    """Coleta (ou reaproveita) as rates, estima e grava o CSV. 0 = sucesso."""
    args = _argumentos(argv)
    hoje = hoje or date.today()
    obter: Callable[[str], str | None] = baixa if baixa is not None else cs2.fetch_html
    regiao = cs2.resolve_region(args.regiao)
    aux: list[str] = []
    for bruto in args.regioes_aux.split(","):
        r = cs2.resolve_region(bruto) if bruto.strip() else ""
        if r and r != regiao and r not in aux:
            aux.append(r)
    por_role = heroes.load_heroes_roles()
    herois = [h for hs in por_role.values() for h in hs]
    roles = [r for r, hs in por_role.items() for _h in hs]
    slugs = [s for _n, s, _t in cs2.MAPS]
    pasta = Path(args.historico)

    log.info("=" * 62)
    log.info(f"Blizzard Rates + estimador bayesiano v{VERSAO} (coletar_stats3)")
    log.info(f"Região-alvo: {regiao} | auxiliares: {', '.join(aux) or '—'} | histórico: {pasta}")
    log.info("=" * 62)

    if args.sem_coleta:
        salvas = coletas_salvas(pasta)
        datas = [date.fromisoformat(d["inicio_do_patch"]) for d in salvas if d["regiao"] == regiao]
        if not datas:
            log.error(f"Nenhuma coleta salva de {regiao} em {pasta}.")
            return 2
        inicio = args.inicio_patch or max(datas)
    else:
        inicio = args.inicio_patch
        if inicio is None:
            notas = obter(PATCH_NOTES_URL)
            inicio = inicio_do_patch(notas, hoje) if notas else None
            if inicio is None:
                log.error(
                    "Não achei a data do patch nas patch notes; use --inicio-patch AAAA-MM-DD."
                )
                return 2
        log.info(f"Início do patch atual: {inicio.isoformat()}")
        for reg, tiers in [(regiao, TIERS_ALVO), *((r, TIERS_AUX) for r in aux)]:
            log.info(f"Coletando {reg} ({', '.join(tiers)})…")
            coleta, novos = coleta_regiao(reg, tiers, herois, obter, pausa)
            if novos:
                log.warning(
                    f"Mapas da Blizzard que o projeto não tem (ignorados): {', '.join(novos)}"
                )
            ruins = {t: problemas_do_tier(coleta.get(t, {})) for t in tiers}
            ruins = {t: e for t, e in ruins.items() if e}
            if ruins and reg == regiao:
                for t, e in ruins.items():
                    log.error(f"{reg}/{t}: {'; '.join(e)}")
                log.error("Coleta da região-alvo incompleta: CSV e histórico NÃO foram alterados.")
                return 1
            for t, e in ruins.items():
                log.warning(f"{reg}/{t}: {'; '.join(e)} — tier descartado")
                coleta.pop(t, None)
            if not coleta:
                log.warning(f"{reg}: nenhum tier usável — região ignorada")
                continue
            caminho = grava_coleta(pasta, reg, inicio, hoje, coleta)
            log.info(f"Coleta salva: {caminho}")
        salvas = coletas_salvas(pasta)

    atual_d, fontes_d = seleciona_fontes(salvas, regiao, inicio, aux, not args.sem_historico)
    if atual_d is None:
        log.error(f"Não há coleta de {regiao} do patch de {inicio.isoformat()} em {pasta}.")
        return 2
    for d in fontes_d:
        log.info(
            f"Fonte auxiliar: {d['regiao']}, patch de {d['inicio_do_patch']} (coletado em {d['coletado_em']})"
        )

    res = sb.estima(
        snapshot(atual_d, herois, slugs),
        [snapshot(d, herois, slugs) for d in fontes_d],
        roles,
        dict(heroes.SLOTS),
        meia_vida=args.meia_vida,
    )
    destino = Path(args.destino)
    n = grava_csv(destino, herois, roles, res.wr, res.pr)

    log.info("=" * 62)
    for linha in resumo(res.diagnostico, [nome for nome, _s, _t in cs2.MAPS]):
        log.info(linha)
    log.info(f"CSV salvo: {destino} ({n} linhas)")
    log.info("=" * 62)
    return 0


if __name__ == "__main__":
    sys.exit(main())
