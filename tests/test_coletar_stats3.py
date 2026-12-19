"""Testes de tools/coletar_stats3.py, das correções do coletar_stats2 e dos
arquivos de stats publicados (v1.2.19).

Nada aqui acessa a rede: a "Blizzard" é um servidor falso (`_Blizzard`).
"""

from __future__ import annotations

import csv
import html
import importlib.util
import json
import sys
import zlib
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import pytest

from owpick.core import heroes

_RAIZ = Path(__file__).resolve().parent.parent
_TOOLS = _RAIZ / "tools"


def _carrega(nome: str):
    if nome in sys.modules:
        return sys.modules[nome]
    spec = importlib.util.spec_from_file_location(nome, _TOOLS / f"{nome}.py")
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo
    spec.loader.exec_module(modulo)
    return modulo


c3 = _carrega("coletar_stats3")
cs2 = c3.cs2

HOJE = date(2026, 12, 12)
SLUG_GRIMSVOTN = "watchpoint-grimsvotn"


# ---------------------------------------------------------------------------
# Páginas falsas no formato da Blizzard
# ---------------------------------------------------------------------------
_SELECT_MAPAS = (
    '<select class="blz-dropdown" data-label="map" id="filter-map-select">'
    '<optgroup label="Control"><option value="all-maps">All Maps</option>'
    '<option value="ilios">Ilios</option></optgroup>'
    '<optgroup label="Escort"><option value="grimsvotn">Watchpoint: Grímsvötn</option></optgroup>'
    '<optgroup label="Flashpoint"><option value="aatlis">Aatlis</option>'
    '<option value="mapa-futuro">Mapa Futuro</option></optgroup>'  # fictício
    "</select>"
)


def _pagina_rates(valores: dict[str, tuple[float, float]]) -> str:
    """HTML com os blocos "cells" HTML-escapados, como na página real (SSR)."""
    blocos = ",".join(
        json.dumps(
            {"cells": {"name": n, "winrate": w, "pickrate": p, "banrate": 1.0}},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        for n, (w, p) in valores.items()
    )
    return f'<div data-props="{html.escape("[" + blocos + "]")}"></div>{_SELECT_MAPAS}'


PATCH_NOTES = (
    '<div class="PatchNotes-patch PatchNotes-live"><div class="anchor" id="patch-2026-12-11"></div>'
    '<h3 class="PatchNotes-patchTitle">Overwatch Retail Patch Notes – December 11, 2026</h3></div>'
    '<div class="anchor" id="patch-2026-12-08"></div>'
    '<div class="anchor" id="patch-2026-13-40"></div>'  # data inválida: ignorada
    "<h3>Overwatch Retail Patch Notes &ndash; December 3, 2026</h3>"
    "<h3>Overwatch Retail Patch Notes – January 5, 2027</h3>"  # futura (para HOJE)
)

TANKS = ["D.Va", "Reinhardt", "Winston", "Zarya"]
DPS = [
    "Ashe",
    "Cassidy",
    "Genji",
    "Hanzo",
    "Hudson",
    "Mei",
    "Reaper",
    "Soldier: 76",
    "Sojourn",
    "Tracer",
]
SUPS = [
    "Ana",
    "Baptiste",
    "Brigitte",
    "Juno",
    "Kiriko",
    "Lifeweaver",
    "Lúcio",
    "Mercy",
    "Moira",
    "Zenyatta",
]
HEROIS_TESTE = {"DPS": DPS, "TANK": TANKS, "SUP": SUPS}  # 24 heróis (>= MIN_HEROIS_PAGINA)
MAPAS_TESTE = [m for m in heroes.MAPS_DATA if m[1] != SLUG_GRIMSVOTN][:9] + [
    m for m in heroes.MAPS_DATA if m[1] == SLUG_GRIMSVOTN
]


def _valor(*chave: str) -> float:
    return (zlib.crc32("|".join(chave).encode()) % 10_000) / 10_000.0  # 0..1 estável


class _Blizzard:
    """Servidor falso das rates: dados determinísticos por (época, região, tier,
    mapa), com o ruído do modelo (var = K·/(fatia·pickrate^0,75)).

    `quebrados`: {(região, tier, mapa): "nada" | "agregado" | "poucos"} simula
    página sem resposta, slug não reconhecido (cópia do agregado) e layout novo.
    `desvio`: pp somados ao herói em todas as páginas (buff/nerf da época).
    """

    K = {"All": 0.01, "Master": 20.0, "Grandmaster": 45.0}

    def __init__(
        self,
        herois=None,
        quebrados=None,
        notas: str | None = PATCH_NOTES,
        epoca="atual",
        desvio=None,
    ):
        self.herois = herois or HEROIS_TESTE
        self.quebrados = quebrados or {}
        self.notas = notas
        self.epoca = epoca
        self.desvio = desvio or {}
        self.urls: list[str] = []

    def dados(self, regiao: str, tier: str, mapa: str) -> dict[str, tuple[float, float]]:
        agregado = mapa == c3.PAGINA_AGREGADA
        fatia = 1.0 if agregado else 1.0 / len(MAPAS_TESTE)
        out = {}
        for role, lista in self.herois.items():
            vagas = heroes.SLOTS[role]
            for h in lista:
                pr = 100.0 * vagas / len(lista) * (0.6 + 0.8 * _valor(h, "pr", mapa))
                efeito_mapa = 0.0 if agregado else 2.0 * (_valor(h, mapa) - 0.5)
                forca = 6.0 * (_valor(h) - 0.5) + efeito_mapa + self.desvio.get(h, 0.0)
                desvio_padrao = (self.K[tier] / (fatia * pr**0.75)) ** 0.5
                z = (_valor(self.epoca, regiao, tier, mapa, h) - 0.5) * 12**0.5  # var 1
                wr = 50.0 + forca + desvio_padrao * z
                out[h] = (round(min(max(wr, 0.0), 100.0), 1), round(pr, 1))
        return out

    def __call__(self, url: str) -> str | None:
        self.urls.append(url)
        if url == c3.PATCH_NOTES_URL:
            return self.notas
        q = parse_qs(urlparse(url).query)
        regiao, tier, mapa = q["region"][0], q["tier"][0], q["map"][0]
        defeito = self.quebrados.get((regiao, tier, mapa))
        if defeito == "nada":
            return None
        if defeito == "agregado":
            mapa = c3.PAGINA_AGREGADA
        dados = self.dados(regiao, tier, mapa)
        if defeito == "poucos":
            dados = dict(list(dados.items())[:3])
        return _pagina_rates(dados)


@pytest.fixture
def mundo_pequeno(monkeypatch):
    """24 heróis x 10 mapas (com o Grímsvötn): o estimador roda em segundos."""
    monkeypatch.setattr(
        c3.heroes, "load_heroes_roles", lambda: {r: list(h) for r, h in HEROIS_TESTE.items()}
    )
    monkeypatch.setattr(cs2, "MAPS", MAPAS_TESTE)
    monkeypatch.setattr(c3, "MIN_MAPAS", 8)


def _sem_pausa() -> None:
    return None


def _le_csv(caminho: Path) -> list[dict[str, str]]:
    with open(caminho, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------------------
# coletar_stats2: correções da v1.2.19 (o coletar_stats3 usa as mesmas funções)
# ---------------------------------------------------------------------------
def test_build_url_traduz_o_slug_do_grimsvotn():
    url = cs2.build_url(SLUG_GRIMSVOTN, "Americas", "Grandmaster")
    assert "map=grimsvotn&" in url
    assert "map=ilios&" in cs2.build_url("ilios", "Americas", "Grandmaster")
    assert "map=all-maps&" in cs2.build_url(c3.PAGINA_AGREGADA, "Europe", "All")


def test_parse_stats_menos_um_vira_none_sem_engolir_o_vizinho():
    pagina = _pagina_rates({"Anran": (-1, -1), "Ashe": (52.0, 5.1)})
    dados = cs2.parse_stats(pagina)
    assert dados["Anran"] == {"winrate": None, "pickrate": None}
    assert dados["Ashe"] == {"winrate": 52.0, "pickrate": 5.1}


def test_parse_stats_nomes_com_pontuacao_e_acento():
    dados = cs2.parse_stats(
        _pagina_rates({"Soldier: 76": (50.5, 9.0), "D.Va": (47.0, 8.0), "Lúcio": (51.0, 4.0)})
    )
    assert set(dados) == {"Soldier: 76", "D.Va", "Lúcio"}


# ---------------------------------------------------------------------------
# Peças do coletar_stats3
# ---------------------------------------------------------------------------
def test_datas_de_patch_e_inicio_do_patch():
    assert c3.datas_de_patch(PATCH_NOTES) == [
        date(2026, 12, 3),
        date(2026, 12, 8),
        date(2026, 12, 11),
        date(2027, 1, 5),
    ]
    assert c3.inicio_do_patch(PATCH_NOTES, HOJE) == date(2026, 12, 11)  # ignora o futuro
    assert c3.inicio_do_patch(PATCH_NOTES, date(2027, 1, 6)) == date(2027, 1, 5)
    assert c3.inicio_do_patch("<html>sem patches</html>", HOJE) is None


def test_mapas_da_blizzard_fora_do_projeto():
    # grimsvotn é conhecido (via BLIZZARD_SLUGS), o Aatlis entrou na v1.2.19 e
    # all-maps não é mapa: sobra só o fictício.
    assert c3.mapas_fora_do_projeto(_pagina_rates({})) == ["mapa-futuro"]
    assert c3.mapas_fora_do_projeto("<html></html>") == []


def test_coleta_descarta_paginas_ruins(mundo_pequeno):
    ilios, junk = "ilios", MAPAS_TESTE[1][1]
    blizzard = _Blizzard(
        quebrados={
            ("Americas", "Master", ilios): "agregado",  # slug não reconhecido
            ("Americas", "Master", junk): "poucos",  # layout mudou
            ("Americas", "All", ilios): "nada",  # rede
        }
    )
    pausas = []
    coleta, novos = c3.coleta_regiao(
        "Americas",
        ["Master", "All"],
        [h for hs in HEROIS_TESTE.values() for h in hs],
        blizzard,
        lambda: pausas.append(1),
    )
    assert novos == ["aatlis", "mapa-futuro"]  # o mundo pequeno só tem 10 mapas
    assert len(pausas) == len(blizzard.urls) == 2 * (1 + len(MAPAS_TESTE))
    assert any("map=grimsvotn&" in u for u in blizzard.urls)
    assert c3.PAGINA_AGREGADA in coleta["Master"]
    assert ilios not in coleta["Master"] and junk not in coleta["Master"]
    assert ilios not in coleta["All"] and junk in coleta["All"]
    assert SLUG_GRIMSVOTN in coleta["Master"]
    assert coleta["Master"][SLUG_GRIMSVOTN]["Soldier: 76"] == list(
        blizzard.dados("Americas", "Master", "grimsvotn")["Soldier: 76"]
    )


def test_problemas_do_tier():
    completo = {c3.PAGINA_AGREGADA: {}, **{f"m{i}": {} for i in range(c3.MIN_MAPAS)}}
    assert c3.problemas_do_tier(completo) == []
    sem_agregado = {k: v for k, v in completo.items() if k != c3.PAGINA_AGREGADA}
    assert any("todos os mapas" in e for e in c3.problemas_do_tier(sem_agregado))
    assert any("mapas com dados" in e for e in c3.problemas_do_tier({c3.PAGINA_AGREGADA: {}}))


def test_coleta_salva_ida_e_volta(tmp_path):
    tiers = {
        "Grandmaster": {
            c3.PAGINA_AGREGADA: {"Lúcio": [51.0, 4.0], "Anran": [None, None]},
            "ilios": {"Lúcio": [49.5, 3.0]},
        },
        "All": {c3.PAGINA_AGREGADA: {"Lúcio": [50.0, 5.0]}},
    }
    caminho = c3.grava_coleta(tmp_path, "Americas", date(2026, 12, 11), HOJE, tiers, "nota")
    assert caminho.name == "2026-12-11_Americas.json"
    dados = c3.le_coleta(caminho)
    assert dados["tiers"] == tiers
    assert (dados["regiao"], dados["inicio_do_patch"], dados["coletado_em"]) == (
        "Americas",
        "2026-12-11",
        "2026-12-12",
    )
    texto = caminho.read_text(encoding="utf-8")
    assert "Lúcio" in texto  # UTF-8 legível, sem ú
    linhas_de_pagina = [ln for ln in texto.splitlines() if '"Lúcio"' in ln]
    assert len(linhas_de_pagina) == 3  # uma página por linha


def test_le_coleta_rejeita_arquivo_invalido(tmp_path, caplog):
    (tmp_path / "velho.json").write_text(json.dumps({"formato": 99}), encoding="utf-8")
    (tmp_path / "quebrado.json").write_text("{", encoding="utf-8")
    sem_data = {
        "formato": c3.FORMATO,
        "regiao": "Americas",
        "inicio_do_patch": "ontem",
        "coletado_em": "2026-12-12",
        "tiers": {},
    }
    (tmp_path / "sem_data.json").write_text(json.dumps(sem_data), encoding="utf-8")
    c3.grava_coleta(tmp_path, "Americas", date(2026, 12, 11), HOJE, {"All": {}})
    with pytest.raises(ValueError):
        c3.le_coleta(tmp_path / "velho.json")
    salvas = c3.coletas_salvas(tmp_path)
    assert [d["inicio_do_patch"] for d in salvas] == ["2026-12-11"]
    assert caplog.text.count("Ignorando") == 3
    assert c3.coletas_salvas(tmp_path / "nao-existe") == []


def test_seleciona_fontes():
    def coleta(regiao, inicio):
        return {"regiao": regiao, "inicio_do_patch": inicio, "coletado_em": inicio, "tiers": {}}

    salvas = [
        coleta("Americas", "2026-12-11"),  # atual
        coleta("Americas", "2026-10-13"),  # patch anterior
        coleta("Americas", "2026-01-01"),  # velho demais (> 180 dias)
        coleta("Americas", "2027-01-05"),  # futuro
        coleta("Europe", "2026-12-11"),  # região auxiliar, mesmo patch
        coleta("Europe", "2026-10-13"),  # região auxiliar, patch anterior: fora
        coleta("Asia", "2026-12-11"),  # região fora da lista
    ]
    inicio = date(2026, 12, 11)
    atual, fontes = c3.seleciona_fontes(salvas, "Americas", inicio, ["Europe"])
    assert atual is salvas[0]
    assert [(f["regiao"], f["inicio_do_patch"]) for f in fontes] == [
        ("Americas", "2026-10-13"),
        ("Europe", "2026-12-11"),
    ]
    _atual, fontes = c3.seleciona_fontes(
        salvas, "Americas", inicio, ["Europe"], com_historico=False
    )
    assert [f["regiao"] for f in fontes] == ["Europe"]
    assert c3.seleciona_fontes(salvas, "Americas", date(2026, 12, 20), [])[0] is None


def test_tierdata_converte_e_ignora_o_que_saiu_do_projeto():
    herois, slugs = ["Ana", "Soldier: 76", "Hudson"], ["ilios", "busan"]
    paginas = {
        c3.PAGINA_AGREGADA: {
            "Ana": [50.0, 10.0],
            "Soldier: 76": [-1, -1],
            "Herói Removido": [99.0, 99.0],
        },
        "ilios": {"Ana": [55.0, 12.0], "Soldier: 76": [None, 3.0]},
        "mapa-removido": {"Ana": [1.0, 1.0]},
    }
    td = c3.tierdata(paginas, herois, slugs)
    assert td.wr_all[0] == 50.0 and td.pr_all[0] == 10.0
    assert np.isnan(td.wr_all[1]) and np.isnan(td.pr_all[1])  # -1 = sem dado
    assert np.isnan(td.wr_all[2])  # Hudson: herói novo, sem dado antigo
    assert td.wr[0, 0] == 55.0 and td.pr[1, 0] == 3.0 and np.isnan(td.wr[1, 0])
    assert np.isnan(td.wr[:, 1]).all()  # busan sem página


# ---------------------------------------------------------------------------
# Pipeline completo (servidor falso)
# ---------------------------------------------------------------------------
def test_pipeline_coleta_salva_estima_e_grava(mundo_pequeno, tmp_path):
    destino, pasta = tmp_path / "stats_inputs.csv", tmp_path / "hist"
    blizzard = _Blizzard()
    argv = [str(destino), "--historico", str(pasta), "--regioes-aux", "EU"]
    assert c3.main(argv, hoje=HOJE, baixa=blizzard, pausa=_sem_pausa) == 0

    assert sorted(p.name for p in pasta.iterdir()) == [
        "2026-12-11_Americas.json",
        "2026-12-11_Europe.json",
    ]
    assert set(c3.le_coleta(pasta / "2026-12-11_Europe.json")["tiers"]) == {"Master", "Grandmaster"}
    linhas = _le_csv(destino)
    herois = [h for hs in HEROIS_TESTE.values() for h in hs]
    assert [(r["map_slug"], r["hero"]) for r in linhas] == [
        (s, h) for _n, s, _t in MAPAS_TESTE for h in herois
    ]
    assert all(r["winrate"] and r["pickrate"] for r in linhas)
    assert list(linhas[0]) == cs2.CSV_FIELDS

    # Reestimar com as coletas salvas dá exatamente o mesmo CSV.
    antes = destino.read_bytes()
    assert c3.main([*argv, "--sem-coleta"], hoje=HOJE, baixa=_Blizzard(notas=None)) == 0
    assert destino.read_bytes() == antes


def test_pipeline_usa_o_patch_anterior_salvo(mundo_pequeno, tmp_path):
    destino, pasta = tmp_path / "stats_inputs.csv", tmp_path / "hist"
    velho = _Blizzard(epoca="season 5", desvio={"Hanzo": 4.0})
    argv = [str(destino), "--historico", str(pasta), "--regioes-aux", ""]
    assert (
        c3.main(
            [*argv, "--inicio-patch", "2026-10-13"],
            hoje=date(2026, 10, 30),
            baixa=velho,
            pausa=_sem_pausa,
        )
        == 0
    )
    assert c3.main(argv, hoje=HOJE, baixa=_Blizzard(), pausa=_sem_pausa) == 0
    assert sorted(p.name for p in pasta.iterdir()) == [
        "2026-10-13_Americas.json",
        "2026-12-11_Americas.json",
    ]
    # sem-histórico muda o resultado (o patch anterior estava entrando)
    com = destino.read_bytes()
    assert c3.main([*argv, "--sem-coleta", "--sem-historico"], hoje=HOJE) == 0
    assert destino.read_bytes() != com


def test_regiao_alvo_incompleta_nao_mexe_em_nada(mundo_pequeno, tmp_path):
    destino, pasta = tmp_path / "stats_inputs.csv", tmp_path / "hist"
    destino.write_text("conteúdo anterior", encoding="utf-8")
    quebrados = {("Americas", "Grandmaster", c3.PAGINA_AGREGADA): "nada"}
    argv = [str(destino), "--historico", str(pasta), "--regioes-aux", ""]
    assert c3.main(argv, hoje=HOJE, baixa=_Blizzard(quebrados=quebrados), pausa=_sem_pausa) == 1
    assert destino.read_text(encoding="utf-8") == "conteúdo anterior"
    assert not pasta.exists() or not any(pasta.iterdir())


def test_regiao_auxiliar_ruim_e_so_descartada(mundo_pequeno, tmp_path):
    destino, pasta = tmp_path / "stats_inputs.csv", tmp_path / "hist"
    quebrados = {("Asia", t, c3.PAGINA_AGREGADA): "nada" for t in ("Master", "Grandmaster")}
    argv = [str(destino), "--historico", str(pasta), "--regioes-aux", "Asia"]
    assert c3.main(argv, hoje=HOJE, baixa=_Blizzard(quebrados=quebrados), pausa=_sem_pausa) == 0
    assert [p.name for p in pasta.iterdir()] == ["2026-12-11_Americas.json"]


def test_sem_data_de_patch_pede_o_inicio_manual(mundo_pequeno, tmp_path):
    argv = [str(tmp_path / "x.csv"), "--historico", str(tmp_path / "h")]
    assert c3.main(argv, hoje=HOJE, baixa=_Blizzard(notas=None), pausa=_sem_pausa) == 2
    assert c3.main([*argv, "--sem-coleta"], hoje=HOJE) == 2  # nada salvo


# ---------------------------------------------------------------------------
# Arquivos publicados no repositório
# ---------------------------------------------------------------------------
def test_stats_inputs_publicado_e_saida_completa_do_estimador():
    linhas = _le_csv(_RAIZ / "data" / "stats_inputs.csv")
    por_role = heroes.load_heroes_roles()
    role_de = {h: r for r, hs in por_role.items() for h in hs}
    herois = [h for hs in por_role.values() for h in hs]
    assert list(linhas[0]) == cs2.CSV_FIELDS
    assert [(r["map"], r["map_type"], r["map_slug"], r["hero"]) for r in linhas] == [
        (n, t, s, h) for n, s, t in heroes.MAPS_DATA for h in herois
    ]
    assert all(r["role"] == role_de[r["hero"]] for r in linhas)
    lo, hi = c3.sb.WR_LIMITES
    assert all(lo <= float(r["winrate"]) <= hi for r in linhas)  # nenhuma vazia
    somas: dict[tuple[str, str], float] = {}
    for r in linhas:
        chave = (r["map_slug"], r["role"])
        somas[chave] = somas.get(chave, 0.0) + float(r["pickrate"])
    for (_slug, role), soma in somas.items():
        assert soma == pytest.approx(100.0 * heroes.SLOTS[role], abs=0.1)


def test_historico_publicado_e_valido():
    pasta = _RAIZ / "data" / "stats_history"
    salvas = {p.name: c3.le_coleta(p) for p in sorted(pasta.glob("*.json"))}
    assert salvas, "data/stats_history/ vazio"
    for nome, dados in salvas.items():
        assert nome == c3.nome_do_arquivo(
            date.fromisoformat(dados["inicio_do_patch"]), dados["regiao"]
        )
    alvo = [d for d in salvas.values() if d["regiao"] == cs2.DEFAULT_REGION]
    mais_recente = max(alvo, key=lambda d: d["inicio_do_patch"])
    assert set(c3.TIERS_ALVO) <= set(mais_recente["tiers"])


def test_historico_fica_fora_do_executavel():
    spec = (_RAIZ / "packaging" / "overwatch.spec").read_text(encoding="utf-8")
    assert "stats_history" not in spec
