"""Aceitação do DPS Hudson (v1.2.19) — herói de primeira classe.

Entrou no jogo com a Season 6 (08/12/2026). Segue o gabarito da D.Mon e do
Doctrine (tests/test_dmon.py, tests/test_doctrine.py): fonte de verdade,
normalização, templates de lineup nos dois bancos, ícone de ban, matrizes,
regras de dupla, stats e o scoring rodando com ele dos dois lados.

Classes (definidas pelo autor): dano **Médio**, estilo **Flex** e **flanker** —
as mesmas do Genji. Na escala do DPS prioritário, Y(Mercy, Hudson) = **-2**.

Matrizes — pesquisa da v1.2.19 (DOCUMENTACAO.md, "Tabela do Hudson"):

- **counters** contra os outros 54 heróis: counter rating do counterwatch.gg na
  Season 6 (16.746 partidas), convertido com os limiares calibrados na D.Mon
  (|r| < 3.0 -> 0, < 11.5 -> ±1, >= 11.5 -> ±2) e espelhado (antissimétrico).
  Nenhum guia teve 2 fontes independentes contra o rating. O único ajuste é a
  **Domina**: rating +2.6, abaixo do limiar, mas +1 por decisão do autor (ela
  leva vantagem sobre o Hudson). A diagonal vale 0, como na maior parte da
  planilha;
- **sinergias** só contra Tanks e Suportes: dado de dupla do counterwatch (2
  pontos) e guias (1 ponto); sem evidência, a média dos DPS de perfil mais
  próximo (Venture, Shion, Genji, Reaper, Vendetta), arredondada para o neutro.
  O bloco DPS x DPS fica **vazio** (a dupla de DPS é a coluna DUO), e
  Y(Mercy, Hudson) segue a escala do DPS prioritário.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from owpick.core import heroes, resolution, scoring
from owpick.core.duo import duo_terms
from owpick.core.heroes import normalize_hero_name
from owpick.core.models import Hero
from owpick.infra import datasource, matching, validation
from owpick.infra.resources import resource_path

HERO = "Hudson"
KEY = "hudson"
ROLE = "DPS"
ASSETS = Path(resource_path("assets/heroes"))
DPS_720P_SIZE = (41, 41)  # formato nativo do banco 720p
# DPS de perfil mais próximo no counterwatch (distância L1 em POKE/RUSH/DIVE <= 50).
FALLBACK_DPS = ("Venture", "Shion", "Genji", "Reaper", "Vendetta")


def _repo_stats() -> pd.DataFrame:
    """stats_inputs.csv DO REPOSITÓRIO (não o override do usuário em %APPDATA%)."""
    return datasource.read_stats_inputs(resource_path(datasource.STATS_FILE))


def _matrices():
    return datasource.get_ally_matrix(), datasource.get_enemy_matrix()


def _k(name: str) -> str:
    return normalize_hero_name(name)


def _keys(*roles: str) -> set[str]:
    return {_k(h) for r in roles for h in heroes.HEROES_ROLES[r]}


def _meta(mapa: str = "Ilios") -> dict[str, float]:
    return scoring.load_meta_strength(_repo_stats(), mapa)


# ---------------------------------------------------------------------------
# Herói: fonte de verdade e normalização
# ---------------------------------------------------------------------------
def test_hudson_registrado_como_dps():
    assert HERO in heroes.HEROES_ROLES[ROLE]
    assert heroes.get_hero_role(HERO) == ROLE
    assert heroes.HEROES_ROLES[ROLE] == sorted(heroes.HEROES_ROLES[ROLE])  # ordem alfabética


def test_normalizacao_do_nome_e_chave_unica():
    assert normalize_hero_name(HERO) == KEY
    keys = [normalize_hero_name(h) for h in heroes.get_all_heroes()]
    assert keys.count(KEY) == 1


def test_hero_from_name():
    hero = Hero.from_name(HERO)
    assert (hero.name, hero.key, hero.role) == (HERO, KEY, ROLE)


def test_pickrate_neutra_do_dps_acompanha_a_contagem():
    pr = heroes.get_role_neutral_pickrates()
    assert pr[ROLE] == pytest.approx(heroes.SLOTS[ROLE] / len(heroes.HEROES_ROLES[ROLE]))
    assert pr[ROLE] == pytest.approx(2 / 24)


# ---------------------------------------------------------------------------
# Templates do lineup e ícone de ban
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("banco", ["720p", "2k"])
def test_templates_nos_dois_bancos_em_rgb(banco):
    """Os dois recortes (`.png` fundo azul / `.jpg` fundo vermelho), sem alfa."""
    meus = sorted(
        p.name for p in (ASSETS / banco / "dps").iterdir() if normalize_hero_name(p.stem) == KEY
    )
    assert meus == ["Hudson.jpg", "Hudson.png"], meus
    for name in meus:
        with Image.open(ASSETS / banco / "dps" / name) as im:
            assert im.mode == "RGB", f"{banco}/{name}: modo {im.mode}"
            assert im.format == "PNG"  # a extensão .jpg do banco é histórica


def test_template_720p_no_formato_nativo_do_banco():
    """Só havia captura 2K (replay do OBS): o 720p é o recorte 2K reduzido com
    LANCZOS ao tamanho nativo do banco, como o do Doctrine."""
    for name in ("Hudson.png", "Hudson.jpg"):
        with Image.open(ASSETS / "720p" / "dps" / name) as im:
            assert im.size == DPS_720P_SIZE, f"{name}: {im.size}"


def test_recortes_azul_e_vermelho_sao_distintos():
    """O `.png` é o slot ALIADO (fundo azul) e o `.jpg` o INIMIGO (fundo
    vermelho): os dois recortes precisam ser imagens diferentes."""
    with (
        Image.open(ASSETS / "2k" / "dps" / "Hudson.png") as azul,
        Image.open(ASSETS / "2k" / "dps" / "Hudson.jpg") as vermelho,
    ):
        assert azul.tobytes() != vermelho.tobytes()
        r_azul, _g, b_azul = np.asarray(azul, dtype=float).mean(axis=(0, 1))
        r_verm, _g2, b_verm = np.asarray(vermelho, dtype=float).mean(axis=(0, 1))
        assert b_azul - r_azul > b_verm - r_verm  # o aliado puxa para o azul


@pytest.mark.parametrize("full_w", [1280, 1920, 2560])
def test_banco_carregado_em_cada_resolucao_contem_hudson(full_w):
    banco = resolution.template_bank_for_resolution(full_w)
    crop_size, window_h = matching.compute_dims(resolution.resolution_scale(full_w))
    templates = matching.load_all_templates(
        matching.templates_base_dir / banco, (crop_size[0], window_h)
    )
    nomes = {normalize_hero_name(name) for name, _arr in templates["dps"]}
    assert KEY in nomes, f"[{full_w}px -> {banco}] Hudson fora do banco de DPS"
    assert KEY not in {normalize_hero_name(n) for n, _ in templates["sup"] + templates["tank"]}


def test_icone_de_ban():
    p = ASSETS / "bans" / "Hudson.png"
    with Image.open(p) as im:
        assert (im.size, im.mode) == ((128, 128), "RGB")
    assert validation._has_template(ASSETS / "bans", KEY)


# ---------------------------------------------------------------------------
# Matrizes: counters
# ---------------------------------------------------------------------------
def test_presente_nos_cabecalhos_das_duas_matrizes():
    for reader in (datasource.read_synergies_data, datasource.read_counters_data):
        df = reader()
        assert KEY in {normalize_hero_name(str(i)) for i in df.index}
        assert KEY in {normalize_hero_name(str(c)) for c in df.columns}


def test_counters_completos_antissimetricos_e_na_escala():
    _ally, enemy = _matrices()
    todos = {_k(h) for h in heroes.get_all_heroes()}
    assert set(enemy[KEY]) == todos  # a diagonal vale 0 (não fica vazia)
    assert {h for h, row in enemy.items() if KEY in row} == todos
    assert enemy[KEY][KEY] == 0
    for x in todos - {KEY}:
        assert enemy[KEY][x] == -enemy[x][KEY], x
        assert -2 <= enemy[x][KEY] <= 2, x


@pytest.mark.parametrize(
    "heroi,valor",
    [
        # Quem mais pune o Hudson (rating +6.5 / +6.0 / +4.5 / +4.5).
        ("Symmetra", 1),
        ("Brigitte", 1),
        ("Shion", 1),
        ("Moira", 1),
        ("D.Mon", 1),
        ("Sombra", 1),
        ("Junkrat", 1),
        ("Kiriko", 1),
        ("Reinhardt", 1),  # rating +3.0, exatamente no limiar
        # Rating +2.6 (abaixo do limiar, daria 0): +1 por decisão do autor.
        ("Domina", 1),
        # Abaixo do limiar. Cassidy e Doomfist (games.gg) e Zenyatta, Ana e
        # Widowmaker (dexerto) têm uma fonte só: não movem o valor.
        ("Anran", 0),
        ("Wuyang", 0),
        ("Lifeweaver", 0),  # -2.7
        ("Cassidy", 0),
        ("Doomfist", 0),
        ("Zenyatta", 0),
        ("Ana", 0),
        ("Widowmaker", 0),
        # Quem ele pune.
        ("D.Va", -1),  # -3.1, logo acima do limiar
        ("Zarya", -1),
        ("Soldier: 76", -1),
        ("Jetpack Cat", -1),
        ("Mercy", -1),
        ("Mauga", -1),
        ("Echo", -1),
        ("Hazard", -1),
        ("Doctrine", -1),  # -9.8
        ("Wrecking Ball", -2),  # -16.2, o único ±2
    ],
)
def test_counters_ancorados_na_pesquisa(heroi, valor):
    """C(X, Hudson) = quanto X countera o Hudson (positivo = X leva vantagem)."""
    _ally, enemy = _matrices()
    assert enemy[_k(heroi)][KEY] == valor
    assert enemy[KEY][_k(heroi)] == -valor


# ---------------------------------------------------------------------------
# Matrizes: sinergias
# ---------------------------------------------------------------------------
def test_bloco_dps_x_dps_fica_vazio():
    """A dupla de DPS é tratada pela coluna DUO (data/dps_duo_rules.json), não
    pela matriz de sinergias: nenhuma célula Hudson x DPS é preenchida."""
    ally, _enemy = _matrices()
    for x in _keys("DPS") - {KEY}:
        assert x not in ally[KEY], x
        assert KEY not in ally[x], x
    assert ally[KEY][KEY] == -11  # diagonal segue a convenção


def test_sinergias_completas_contra_tanks_e_suportes_na_escala():
    ally, _enemy = _matrices()
    for x in _keys("TANK", "SUP"):
        assert x in ally[KEY] and KEY in ally[x], x
        assert -2 <= ally[KEY][x] <= 2 and -2 <= ally[x][KEY] <= 2, x


@pytest.mark.parametrize(
    "heroi,valor",
    [
        # Dado de dupla do counterwatch acima do esperado (2 pontos): na página do
        # Hudson (Zarya +1.6, Winston +1.3, Reinhardt +1.0, Sombra +1.1, Ana +1.0,
        # Lifeweaver +0.9) ou na do parceiro (Moira +0.7).
        ("Zarya", 1),
        ("Winston", 1),
        ("Reinhardt", 1),
        ("Sombra", 1),
        ("Ana", 1),
        ("Lifeweaver", 1),
        ("Moira", 1),
        # Um guia (dexerto, 1 ponto) — confiança baixa.
        ("Kiriko", 1),
        ("Lúcio", 1),
    ],
)
def test_sinergias_com_evidencia_valem_nos_dois_sentidos(heroi, valor):
    ally, _enemy = _matrices()
    assert ally[KEY][_k(heroi)] == valor
    assert ally[_k(heroi)][KEY] == valor


@pytest.mark.parametrize(
    "heroi,linha,coluna",
    [
        # Sem evidência: linha = média das linhas dos DPS de perfil próximo,
        # coluna = média das colunas — as assimetrias da planilha se repetem.
        ("D.Mon", 1, 1),
        ("D.Va", 0, 1),
        ("Roadhog", 1, 1),
        ("Sigma", 0, 1),
        ("Domina", 0, 0),
        ("Wrecking Ball", 0, 0),
        ("Baptiste", 1, 0),
        ("Brigitte", 0, -1),
        ("Jetpack Cat", 1, 0),
        ("Wuyang", 0, -1),
        ("Zenyatta", 0, 1),
        ("Doctrine", 1, 1),
    ],
)
def test_sinergias_sem_evidencia_seguem_os_dps_de_perfil_proximo(heroi, linha, coluna):
    ally, _enemy = _matrices()
    x = _k(heroi)
    assert ally[KEY][x] == linha
    assert ally[x][KEY] == coluna
    # A regra que gerou os valores: |média| <= 0.5 -> 0, senão arredonda.
    fb = [_k(n) for n in FALLBACK_DPS]
    media_linha = sum(ally[n][x] for n in fb) / len(fb)
    media_coluna = sum(ally[x][n] for n in fb) / len(fb)
    assert linha == (0 if abs(media_linha) <= 0.5 else round(media_linha))
    assert coluna == (0 if abs(media_coluna) <= 0.5 else round(media_coluna))


def test_mercy_x_hudson_segue_a_escala_do_dps_prioritario():
    """Y(Mercy, Hudson) = -2 (escolha do autor: não é DPS prioritário) e o
    Hudson fica fora das listas da regra de pocket/prioridade da Mercy."""
    ally, _enemy = _matrices()
    assert ally["mercy"][KEY] == -2
    assert ally[KEY]["mercy"] == 0  # direção inversa: média dos vizinhos (+0.4)
    assert KEY not in scoring.MERCY_POCKET_PRIORITY
    assert KEY not in scoring.MERCY_SYNERGY_PRIORITY_DPS


# ---------------------------------------------------------------------------
# Regras de dupla (coluna DUO)
# ---------------------------------------------------------------------------
def test_classes_de_dupla():
    rules = datasource.load_duo_rules()
    assert rules.classes["dano"][KEY] == "Médio"
    assert rules.classes["estilo"][KEY] == "Flex"
    assert KEY in rules.flanker


@pytest.mark.parametrize("tank", ["Winston", "Zarya", "D.Va", "Wrecking Ball", "Sigma", "Mauga"])
@pytest.mark.parametrize("parceiro", ["Ashe", "Tracer", "Mei", "Cassidy", "Reaper"])
def test_dupla_do_hudson_vale_a_do_genji(tank, parceiro):
    """Mesmas classes (Médio + Flex + flanker) => a coluna DUO do Hudson é a do
    Genji para qualquer parceiro e tank inimigo."""
    rules = datasource.load_duo_rules()

    def valor(candidato: str) -> float:
        return sum(v for v, _ in duo_terms(candidato, [parceiro], [tank], ROLE, rules))

    assert valor(HERO) == valor("Genji")


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------
def test_stats_em_todos_os_mapas_como_dps():
    df = _repo_stats()
    meus = df[df["hero"] == HERO]
    assert len(meus) == len(heroes.get_map_names())
    assert set(meus["role"]) == {ROLE}
    assert len(set(meus["map"])) == len(meus)
    for col in ("winrate", "pickrate"):
        assert all(pd.isna(v) or 0.0 <= float(v) <= 100.0 for v in meus[col]), col
    # Desde a v1.2.19 o estimador (tools/coletar_stats3.py) preenche todas as
    # células — inclusive as do Hudson, que não tem patch anterior.
    assert all(pd.notna(v) for v in meus["winrate"])


def test_meta_strength_do_hudson_existe_e_fica_no_limite():
    meta = _meta()
    assert KEY in meta
    assert abs(meta[KEY]) <= scoring.ALPHA * scoring.MMAX


# ---------------------------------------------------------------------------
# Scoring — Hudson inimigo, aliado e candidato
# ---------------------------------------------------------------------------
def test_hudson_inimigo_vira_ameaca_contra_quem_ele_countera():
    ally, enemy = _matrices()
    meta = _meta()
    allies = ["Wrecking Ball", "Doctrine"]  # C(Hudson, ·) = +2 e +1
    w = scoring.compute_threat_weights([HERO], enemy, allies, meta, synergy_matrix=ally)
    assert w[KEY] > scoring.NEUTRAL_WEIGHT

    # Symmetra countera o Hudson (C = +1): pontua pela ameaça dele.
    data = scoring.calculate_hero_score("Symmetra", ally, enemy, allies, [HERO], w, meta)
    assert data["counter_score"] == pytest.approx(scoring.DEFAULT_WEIGHTS.beta_ctr * w[KEY])
    reasons = data["reasons"]
    assert isinstance(reasons, list)
    assert any(r.startswith(f"countera {HERO}") for r in reasons)


def test_hudson_aliado_soma_sinergia():
    ally, enemy = _matrices()
    meta = _meta()
    beta = scoring.DEFAULT_WEIGHTS.beta_syn
    for candidato, y in (("Zarya", 1), ("D.Va", 1), ("Brigitte", -1), ("Wuyang", -1)):
        com = scoring.calculate_hero_score(candidato, ally, enemy, [HERO, "Ana"], [], {}, meta)
        sem = scoring.calculate_hero_score(candidato, ally, enemy, ["Ana"], [], {}, meta)
        delta = float(com["synergy_score"]) - float(sem["synergy_score"])  # pyright: ignore[reportArgumentType]
        assert delta == pytest.approx(y * beta), candidato


def test_mercy_candidata_com_hudson_aliado_usa_o_peso_mercy_x_dps():
    """Hudson não é prioritário: a Mercy soma o -2 dele com o peso fixo do par
    Mercy x DPS (nenhum DPS é descartado)."""
    ally, enemy = _matrices()
    beta_m = scoring.DEFAULT_WEIGHTS.beta_syn_mercy_dps
    assert beta_m is not None
    com = scoring.calculate_hero_score("Mercy", ally, enemy, [HERO, "Ana"], [], {}, {})
    sem = scoring.calculate_hero_score("Mercy", ally, enemy, ["Ana"], [], {}, {})
    delta = float(com["synergy_score"]) - float(sem["synergy_score"])  # pyright: ignore[reportArgumentType]
    assert delta == pytest.approx(-2 * beta_m)


def test_hudson_candidato_pontua_counter_sinergia_e_entra_no_ranking():
    ally, enemy = _matrices()
    meta = _meta()
    enemies, allies = ["Wrecking Ball"], ["Zarya", "Ana"]
    w = scoring.compute_threat_weights(enemies, enemy, allies, meta, synergy_matrix=ally)
    data = scoring.calculate_hero_score(HERO, ally, enemy, allies, enemies, w, meta)
    weights = scoring.DEFAULT_WEIGHTS
    assert data["counter_score"] == pytest.approx(weights.beta_ctr * 2 * w[_k("Wrecking Ball")])
    assert data["synergy_score"] == pytest.approx((1 + 1) * weights.beta_syn)  # Zarya +1, Ana +1
    soma = sum(
        float(data[k])  # pyright: ignore[reportArgumentType]
        for k in ("meta_score", "counter_score", "synergy_score", "duo_score")
    )
    assert data["total"] == pytest.approx(soma)

    recs, _excluded = scoring.rank_heroes(
        heroes.HEROES_ROLES[ROLE], allies, enemies, ally, enemy, w, meta
    )
    assert HERO in [r.hero.name for r in recs]
