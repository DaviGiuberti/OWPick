"""Testes do 6v6: formato da partida, geometria própria e silhueta "?".

As fixtures 2k/full3.png e 2k/full4.png são quadros de um replay real de 6v6
(2560x1440), capturados ANTES de a partida começar: os seis inimigos ainda são a
silhueta "?" e a tabela não tem coluna de perk. O que esse replay não mostra —
retratos inimigos e a tabela alargada pelos perks — é coberto por MONTAGENS
feitas sobre ele (`_com_inimigos`, `_tabela_deslocada`), não por captura real.
"""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from owpick import paths, pipeline
from owpick.core.heroes import normalize_hero_name
from owpick.core.team_format import FORMAT_5V5, FORMAT_6V6
from owpick.infra import capture, datasource, format_detect, map_detect, matching, player_hero
from owpick.infra import storage as storage_mod

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
CAPTURAS_5V5 = [
    "720p/full1.png",
    "720p/full2.png",
    "720p/full3.png",
    "720p/full4.jpeg",
    "1080p/full1.png",
    "1080p/full2.jpeg",
    "1080p/full3.png",
    "2k/full1.png",
    "2k/full2.jpg",
]
CAPTURAS_6V6 = [("2k/full3.png", "2k/expected3.json"), ("2k/full4.png", "2k/expected4.json")]
LARGURAS = [1280, 1600, 1920, 2560, 3840]


@pytest.fixture(autouse=True)
def _dados_isolados(tmp_path, monkeypatch):
    """Sem Roles.txt/settings da máquina: APPDATA e cache apontam para o tmp."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))


def _abre(nome: str, largura: int | None = None) -> Image.Image:
    with Image.open(FIXTURES_DIR / nome) as img:
        full = img.convert("RGB")
    if largura and largura != full.width:
        full = full.resize((largura, largura * 9 // 16), Image.Resampling.LANCZOS)
    return full


def _gabarito(nome: str) -> dict:
    return json.loads((FIXTURES_DIR / nome).read_text(encoding="utf-8"))


def _norm(nomes):
    return [normalize_hero_name(n) for n in nomes]


# ---------------------------------------------------------------------------
# Composição dos formatos
# ---------------------------------------------------------------------------
def test_composicao_dos_formatos():
    assert FORMAT_5V5.roles == ("tank", "dps", "dps", "sup", "sup")
    assert FORMAT_6V6.roles == ("tank", "tank", "dps", "dps", "sup", "sup")
    assert len(FORMAT_5V5.slot_categories()) == 10
    slots = FORMAT_6V6.slot_categories()
    assert len(slots) == 12
    assert [slots[f"enemy{i}.png"] for i in range(1, 7)] == list(FORMAT_6V6.roles)


@pytest.mark.parametrize(
    "role,slot_5v5,slot_6v6",
    [
        ("TANK", "ally1.png", "ally1.png"),
        ("DPS", "ally2.png", "ally3.png"),
        ("SUP", "ally4.png", "ally5.png"),
        ("ALL", "ally1.png", "ally1.png"),
        (None, None, None),
    ],
)
def test_slot_do_jogador_e_o_primeiro_da_role(role, slot_5v5, slot_6v6):
    assert FORMAT_5V5.player_slot(role) == slot_5v5
    assert FORMAT_6V6.player_slot(role) == slot_6v6


# ---------------------------------------------------------------------------
# Detecção do formato
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("largura", [None, *LARGURAS])
@pytest.mark.parametrize("nome", CAPTURAS_5V5)
def test_capturas_5v5_continuam_5v5(nome, largura):
    assert format_detect.detect(_abre(nome, largura)) is FORMAT_5V5


@pytest.mark.parametrize("largura", LARGURAS)
@pytest.mark.parametrize("nome", [c[0] for c in CAPTURAS_6V6])
def test_capturas_6v6_sao_6v6(nome, largura):
    assert format_detect.detect(_abre(nome, largura)) is FORMAT_6V6


@pytest.mark.parametrize(
    "nome,esperado", [("2k/full2.jpg", FORMAT_5V5), ("2k/full3.png", FORMAT_6V6)]
)
def test_formato_nao_depende_da_cor_do_time(nome, esperado):
    """Opções de daltonismo trocam a cor dos times: com R e B invertidos a tabela
    inimiga fica azul e a decisão é a mesma."""
    r, g, b = _abre(nome).split()
    assert format_detect.detect(Image.merge("RGB", (b, g, r))) is esperado


@pytest.mark.parametrize("cor", [(0, 0, 0), (30, 30, 30), (255, 255, 255)])
def test_sem_scoreboard_vale_5v5(cor):
    assert format_detect.detect(Image.new("RGB", (1920, 1080), cor)) is FORMAT_5V5


def test_borda_da_tabela_medida_no_cabecalho():
    layout = datasource.load_layout()
    assert format_detect.table_left(_abre("2k/full3.png"), layout) == pytest.approx(252.5, abs=0.5)
    assert format_detect.table_left(Image.new("RGB", (1280, 720)), layout) is None


# ---------------------------------------------------------------------------
# Golden 6v6
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("largura", LARGURAS)
@pytest.mark.parametrize("nome,gabarito", CAPTURAS_6V6)
def test_golden_lineup_6v6(nome, gabarito, largura):
    esperado = _gabarito(gabarito)
    cap = capture.crop_capture(_abre(nome, largura), role=None)
    lineup, slots = matching.match_lineup(cap)

    assert cap.team_format.name == esperado["format"]
    assert len(slots) == 12
    assert _norm(lineup.ally_names()) == _norm(esperado["allies"])
    assert lineup.enemy_names() == []
    assert [s[:-4] for s in sorted(slots) if slots[s].hidden] == esperado["hidden"]


@pytest.mark.parametrize("nome,gabarito", CAPTURAS_6V6)
def test_golden_bans_mapa_e_jogador_6v6(nome, gabarito):
    esperado = _gabarito(gabarito)
    full = _abre(nome)
    cap = capture.crop_capture(full, role=None)
    assert _norm(matching.match_bans(cap).names()) == _norm(esperado["bans"])
    assert map_detect.detect(full).name == esperado["map"]
    hero = player_hero.detect(full)
    assert hero is not None and hero.key == normalize_hero_name(esperado["player_hero"])


@pytest.mark.parametrize("largura", [1280, 1600, 1920])
def test_dva_no_6v6_em_resolucao_menor(largura):
    """Com a altura da região do 5v5, o OCR da captura em 900p lia "Emre"."""
    hero = player_hero.detect(_abre("2k/full4.png", largura))
    assert hero is not None and hero.key == "dva"


@pytest.mark.parametrize("role,slot", [("TANK", "ally1"), ("DPS", "ally3"), ("SUP", "ally5")])
def test_recorte_6v6_pula_o_slot_do_jogador(role, slot):
    cap = capture.crop_capture(_abre("2k/full3.png"), role=role)
    for crops in cap.portraits.values():
        assert len(crops) == 11
        assert f"{slot}.png" not in crops


# ---------------------------------------------------------------------------
# Montagens: o que o replay não mostra
# ---------------------------------------------------------------------------
def _com_inimigos(full: Image.Image) -> tuple[Image.Image, list[str]]:
    """Cola no time inimigo do 6v6 os retratos de 2k/full2.jpg (5v5), reduzidos."""
    origem = _abre("2k/full2.jpg")
    # (topo do retrato na captura 5v5, herói): 86x86 px a partir de x=433.
    retratos = [
        (793, "Junker Queen"),
        (251, "Doomfist"),
        (881, "Freja"),
        (969, "Emre"),
        (1057, "Wuyang"),
        (1145, "Kiriko"),
    ]
    full = full.copy()
    for i, (topo, _heroi) in enumerate(retratos):
        retrato = origem.crop((433, topo, 433 + 86, topo + 86))
        full.paste(retrato.resize((73, 73), Image.Resampling.LANCZOS), (536, 782 + 75 * i))
    return full, [h for _t, h in retratos]


def _tabela_deslocada(full: Image.Image, dx: int) -> Image.Image:
    """Desloca a tabela `dx` px para a esquerda, como quando ela ganha perks."""
    tabela = full.crop((505, 209, 1436, 1232))
    full = full.copy()
    full.paste(tabela, (505 - dx, 209))
    return full


def test_retratos_inimigos_no_6v6():
    full, esperado = _com_inimigos(_abre("2k/full3.png"))
    lineup, slots = matching.match_lineup(capture.crop_capture(full, role="TANK"))
    assert _norm(lineup.enemy_names()) == _norm(esperado)
    assert not any(mr.hidden for mr in slots.values())
    assert len(lineup.allies) == 5  # sem o próprio jogador


@pytest.mark.parametrize("dx", [22, 31, 40, 56])
def test_tabela_alargada_pelos_perks(dx):
    """22, 31 e 56 px são as variações previstas; 40 não é nenhuma delas e só a
    borda medida na captura acerta."""
    full, inimigos = _com_inimigos(_abre("2k/full3.png"))
    cap = capture.crop_capture(_tabela_deslocada(full, dx), role=None)
    lineup, _slots = matching.match_lineup(cap)
    assert _norm(lineup.ally_names()) == _norm(_gabarito("2k/expected3.json")["allies"])
    assert _norm(lineup.enemy_names()) == _norm(inimigos)


# ---------------------------------------------------------------------------
# Silhueta "?"
# ---------------------------------------------------------------------------
def test_silhueta_passaria_no_limiar_sem_o_template_dela(monkeypatch):
    """Por que o template existe: sem ele o time inimigo inteiro vira fantasma."""
    cap = capture.crop_capture(_abre("2k/full3.png"), role=None)
    monkeypatch.setattr(matching, "load_hidden_templates", lambda *_a: [])
    lineup, _slots = matching.match_lineup(cap)
    assert len(lineup.enemies) == 6


@pytest.mark.parametrize("nome", CAPTURAS_5V5)
def test_silhueta_nao_rouba_retrato_real(nome):
    _lineup, slots = matching.match_lineup(capture.crop_capture(_abre(nome), role=None))
    assert not any(mr.hidden for mr in slots.values())


# ---------------------------------------------------------------------------
# Pipeline e fluxo por arquivos
# ---------------------------------------------------------------------------
def test_pipeline_6v6_ponta_a_ponta(monkeypatch):
    full, inimigos = _com_inimigos(_abre("2k/full3.png"))
    monkeypatch.setattr(capture, "grab_screen", lambda: full)
    monkeypatch.setattr(storage_mod, "read_playable_heroes", lambda _r: ["Winston", "Sigma"])
    mensagens: list[str] = []
    result = pipeline.run_pipeline(report=mensagens.append)

    assert result is not None
    assert result.role == "TANK"  # Orisa, lida no painel deslocado do 6v6
    assert _norm(result.allies) == _norm(["Sigma", "Echo", "Widowmaker", "Ana", "Sombra"])
    assert _norm(result.enemies) == _norm(inimigos)
    assert [r.hero.name for r in result.recommendations] == ["Winston"]  # Sigma já é aliado
    assert any("6v6" in m for m in mensagens)


def test_silhuetas_saem_numa_linha_so(monkeypatch):
    monkeypatch.setattr(capture, "grab_screen", lambda: _abre("2k/full3.png"))
    mensagens: list[str] = []
    lineup, _bans, _mapa = pipeline.analyze(role="TANK", report=mensagens.append)
    assert lineup.enemies == []
    assert sum("enemy" in m for m in mensagens) == 1


@pytest.mark.parametrize("role", ["DPS", "SUP", "TANK"])
def test_duo_continua_zero_no_6v6(role):
    """Decisão do autor: com 2 tanks inimigos a regra de dupla não se aplica."""
    result = pipeline.rank(
        role=role,
        playable=["Ashe", "Zenyatta", "Winston"],
        allies=["Sigma", "Cassidy", "Ana"] + (["Sojourn"] if role != "DPS" else ["Orisa"]),
        enemies=["Mauga", "Reinhardt", "Genji", "Tracer", "Lúcio", "Kiriko"],
        banned=[],
        mapa="UNKNOWN",
    )
    assert result.recommendations
    assert all(r.duo == 0 for r in result.recommendations)


def test_fluxo_por_arquivos_6v6_e_sobras_no_5v5():
    cap = capture.crop_capture(_abre("2k/full3.png"), role="TANK")
    capture.save_debug_artifacts(cap)
    matching.executar()
    allies, enemies = storage_mod.read_lineup()
    assert _norm(allies) == _norm(["Sigma", "Echo", "Widowmaker", "Ana", "Sombra"])
    assert enemies == []

    # Uma captura 5v5 depois: os ally6/enemy6 que sobraram em print/ não entram.
    capture.save_debug_artifacts(capture.crop_capture(_abre("2k/full1.png"), role=None))
    assert (Path(paths.cache_file("print")) / "0perk" / "enemy6.png").exists()
    relido = matching.load_capture_from_dir()
    assert relido is not None and relido.team_format is FORMAT_5V5
    assert all(len(crops) == 10 for crops in relido.portraits.values())


def test_read_lineup_separa_os_times_pelo_numero_de_slots(tmp_path):
    arquivo = tmp_path / "lineup.txt"
    storage_mod.write_lineup([f"a{i}" for i in range(4)] + [f"e{i}" for i in range(5)], arquivo)
    assert [len(t) for t in storage_mod.read_lineup(arquivo)] == [4, 5]
    storage_mod.write_lineup([f"a{i}" for i in range(5)] + [f"e{i}" for i in range(6)], arquivo)
    allies, enemies = storage_mod.read_lineup(arquivo)
    assert allies == [f"a{i}" for i in range(5)]
    assert enemies == [f"e{i}" for i in range(6)]


def test_silhueta_tem_a_proporcao_dos_retratos():
    pasta = matching.templates_base_dir / matching.HIDDEN_TEMPLATES_DIR_NAME
    arquivos = list(pasta.iterdir())
    assert len(arquivos) == 1
    with Image.open(arquivos[0]) as img:
        assert img.mode == "RGB"
        assert np.asarray(img).std() > 10
