"""Testes de tools/stats_bayes.py — o estimador das stats de meta (v1.2.19).

Os dados são SINTÉTICOS, gerados pelo próprio modelo (winrate verdadeiro
p = W + D, ruído var = K·q/(s·pickrate^γ)): assim dá para medir o erro contra a
verdade, coisa impossível com os dados reais.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

_PATH = Path(__file__).resolve().parent.parent / "tools" / "stats_bayes.py"
if "stats_bayes" in sys.modules:
    sb = sys.modules["stats_bayes"]
else:
    _spec = importlib.util.spec_from_file_location("stats_bayes", _PATH)
    assert _spec and _spec.loader
    sb = importlib.util.module_from_spec(_spec)
    sys.modules["stats_bayes"] = sb  # as dataclasses exigem o módulo registrado
    _spec.loader.exec_module(sb)

ROLES = ["TANK"] * 4 + ["DPS"] * 10 + ["SUP"] * 10
VAGAS = {"TANK": 1, "DPS": 2, "SUP": 2}
H, M = len(ROLES), 10
GAMMA = 0.75
COLETA = date(2026, 12, 12)
INICIO = date(2026, 12, 11)


def _por_role(x: np.ndarray) -> np.ndarray:
    """Normaliza pickrates para somar 100·vagas por role (em cada coluna)."""
    x = np.array(x, dtype=float)
    papeis = np.asarray(ROLES)
    for role, n in VAGAS.items():
        linhas = papeis == role
        x[linhas] *= 100.0 * n / x[linhas].sum(axis=0)
    return x


def _mundo(seed=0, k=(20.0, 45.0), tau_w=1.5, beta=1.0, tau_mapa=0.0, ruido_pr=0.3):
    """Mundo sintético: verdade + tier All (sem ruído) + Mestre/GM ruidosos."""
    rng = np.random.default_rng(seed)
    shares = rng.dirichlet(np.full(M, 3.0))
    pr_true = _por_role(rng.gamma(2.0, 1.0, H)[:, None] * np.exp(rng.normal(0, 0.15, (H, M))))
    peso = shares[None, :] * pr_true

    def centra(d):  # efeito de mapa com média ponderada zero: all-maps = nível
        return d - (d * peso).sum(axis=1, keepdims=True) / peso.sum(axis=1, keepdims=True)

    w = 50.0 + rng.normal(0, 3.0, H)
    delta = centra(rng.normal(0, 2.0, (H, M)))
    d = centra(beta * delta + (rng.normal(0, tau_mapa, (H, M)) if tau_mapa else 0.0))
    p_true = w[:, None] + d
    w_a = w + rng.normal(0, tau_w, H)
    pr_all = pr_true @ shares
    ref = sb.TierData(w_a[:, None] + delta, pr_true.copy(), w_a.copy(), pr_all.copy())

    def observa(kk):
        q = sb._q(w)
        var_m = kk * q[:, None] / (shares[None, :] * pr_true**GAMMA)
        var_a = kk * q / pr_all**GAMMA
        wr = np.clip(p_true + rng.normal(0, 1, (H, M)) * np.sqrt(var_m), 0, 100)
        wr_all = np.clip(w + rng.normal(0, 1, H) * np.sqrt(var_a), 0, 100)
        pr = pr_true * np.exp(rng.normal(0, ruido_pr, (H, M)))
        return sb.TierData(wr, pr, wr_all, pr @ shares)

    tiers = {"All": ref, "Master": observa(k[0]), "Grandmaster": observa(k[1])}
    return {"p": p_true, "w": w, "shares": shares, "tiers": tiers, "observa": observa}


def _snap(tiers, inicio=INICIO, coleta=COLETA, regiao="Americas"):
    return sb.Snapshot(coleta, inicio, tiers, regiao)


def _rmse(a, b):
    return float(np.sqrt(np.nanmean((a - b) ** 2)))


@pytest.fixture(scope="module")
def base():
    mundo = _mundo(seed=1)
    res = sb.estima(_snap(mundo["tiers"]), [], ROLES, VAGAS)
    return mundo, res


# ---------------------------------------------------------------------------
# Peças
# ---------------------------------------------------------------------------
def test_participacao_mapas_recupera_as_fatias():
    mundo = _mundo(seed=2)
    s = sb.participacao_mapas(mundo["tiers"]["Master"])
    assert s.sum() == pytest.approx(1.0)
    assert np.max(np.abs(s - mundo["shares"])) < 0.01


def test_participacao_sem_agregado_e_uniforme():
    td = _mundo(seed=2)["tiers"]["Master"]
    td = replace(td, pr_all=np.full(H, np.nan))
    assert np.allclose(sb.participacao_mapas(td), 1.0 / M)


def test_peso_robusto():
    peso = sb._peso_robusto(np.array([0.0, 1.0, 10.0, np.nan]), np.ones(4))
    nu = sb.NU_ROBUSTO
    assert peso[0] == 1.0 and peso[1] == 1.0  # dentro do esperado: peso cheio
    assert peso[2] == pytest.approx((nu + 1) / (nu + 100))  # 10 desvios: quase nada
    assert peso[3] == 1.0  # sem dado: neutro


def test_fator_de_recencia_dobra_a_cada_meia_vida():
    assert sb._fator_recencia(0.0) == 1.0
    assert sb._fator_recencia(sb.MEIA_VIDA_DIAS) == pytest.approx(2.0)
    assert sb._fator_recencia(2 * sb.MEIA_VIDA_DIAS) == pytest.approx(4.0)
    assert sb._fator_recencia(-5.0) == 1.0


def test_combina_ignora_quem_nao_tem_dado():
    media, var = sb._combina(
        [np.array([1.0, np.nan, 5.0]), np.array([3.0, 2.0, np.nan])],
        [np.array([1.0, 1.0, 1.0]), np.array([1.0, np.inf, 4.0])],
    )
    assert media[0] == pytest.approx(2.0) and var[0] == pytest.approx(0.5)
    assert np.isnan(media[1]) and np.isinf(var[1])  # nenhuma fonte válida
    assert media[2] == pytest.approx(5.0) and var[2] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Estimador
# ---------------------------------------------------------------------------
def test_encolhimento_erra_muito_menos_que_o_gm_cru(base):
    mundo, res = base
    erro_cru = _rmse(mundo["tiers"]["Grandmaster"].wr, mundo["p"])
    erro_est = _rmse(res.wr, mundo["p"])
    assert erro_est < 0.4 * erro_cru, (erro_est, erro_cru)


def test_usa_o_alto_rank_para_corrigir_a_ancora_de_todos_os_ranks():
    # Alto rank bem diferente de todos os ranks (τ_W = 3 pp) e amostra boa:
    # o estimador tem de sair melhor que copiar o tier All.
    mundo = _mundo(seed=3, k=(3.0, 6.0), tau_w=3.0)
    res = sb.estima(_snap(mundo["tiers"]), [], ROLES, VAGAS)
    erro_all = _rmse(mundo["tiers"]["All"].wr, mundo["p"])
    assert _rmse(res.wr, mundo["p"]) < 0.7 * erro_all
    assert 2.0 < res.diagnostico["tau_heroi"] < 4.5  # verdade: 3 pp (24 heróis)


def test_com_muita_amostra_o_dado_observado_manda():
    # Efeito de mapa do alto rank bem diferente do de todos os ranks (τ = 3 pp)
    # e ruído pequeno: o prior erra, então o dado por mapa tem de dominar.
    mundo = _mundo(seed=4, k=(0.05, 0.1), tau_mapa=3.0)
    res = sb.estima(_snap(mundo["tiers"]), [], ROLES, VAGAS)
    assert res.diagnostico["peso_medio"]["obs_mapa_patch_atual"] > 0.8
    assert _rmse(res.wr, mundo["p"]) < 0.6


def test_recupera_a_escala_do_ruido(base):
    _mundo_, res = base
    k = {t: info["K"] for t, info in res.diagnostico["tiers"].items()}
    assert k["Master"] == pytest.approx(20.0, rel=0.5)
    assert k["Grandmaster"] == pytest.approx(45.0, rel=0.5)
    assert k["Master"] < k["Grandmaster"]  # GM tem menos partidas


def test_celula_sem_dado_cai_no_prior():
    mundo = _mundo(seed=5)
    tiers = dict(mundo["tiers"])
    for t in ("Master", "Grandmaster"):
        td = tiers[t]
        wr, pr = td.wr.copy(), td.pr.copy()
        wr[0, :3], pr[0, :3] = np.nan, np.nan  # "--" da Blizzard
        tiers[t] = replace(td, wr=wr, pr=pr)
    res = sb.estima(_snap(tiers), [], ROLES, VAGAS)
    assert np.all(np.isfinite(res.wr)) and np.all(np.isfinite(res.pr))
    assert np.max(np.abs(res.wr[0, :3] - mundo["p"][0, :3])) < 5.0


def test_winrates_e_pickrates_validos(base):
    _mundo_, res = base
    lo, hi = sb.WR_LIMITES
    assert np.all((res.wr >= lo) & (res.wr <= hi))
    papeis = np.asarray(ROLES)
    for role, n in VAGAS.items():
        assert np.allclose(res.pr[papeis == role].sum(axis=0), 100.0 * n)
    assert np.all(res.pr >= 0)


def test_extremos_de_0_e_100_nao_passam_crus():
    mundo = _mundo(seed=6)
    tiers = dict(mundo["tiers"])
    gm = tiers["Grandmaster"]
    wr = gm.wr.copy()
    wr[1, 0], wr[2, 1] = 0.0, 100.0  # winrates de começo de patch
    tiers["Grandmaster"] = replace(gm, wr=wr)
    res = sb.estima(_snap(tiers), [], ROLES, VAGAS)
    assert 30 < res.wr[1, 0] < 70 and 30 < res.wr[2, 1] < 70


def test_exige_o_tier_de_referencia_e_um_tier_alto():
    tiers = _mundo(seed=7)["tiers"]
    with pytest.raises(ValueError, match="referência"):
        sb.estima(_snap({t: v for t, v in tiers.items() if t != "All"}), [], ROLES, VAGAS)
    with pytest.raises(ValueError, match="tiers"):
        sb.estima(_snap({"All": tiers["All"]}), [], ROLES, VAGAS)


# ---------------------------------------------------------------------------
# Fontes auxiliares: recência, região, robustez
# ---------------------------------------------------------------------------
def _historico(mundo, idade_dias, desvio=None):
    """Coleta 'antiga' do mesmo mundo (só GM), de um dia `idade_dias` antes do
    início do patch atual. `desvio` soma pp por herói (buff/nerf desde então)."""
    gm = mundo["observa"](45.0)
    if desvio is not None:
        gm = replace(gm, wr=gm.wr + desvio[:, None], wr_all=gm.wr_all + desvio)
    dia = INICIO - timedelta(days=idade_dias)
    return _snap({"Grandmaster": gm}, inicio=dia, coleta=dia)


def test_patch_mais_antigo_pesa_menos():
    mundo = _mundo(seed=8)
    atual = _snap(mundo["tiers"])
    pesos = {}
    for idade in (14, 112):
        res = sb.estima(atual, [_historico(mundo, idade)], ROLES, VAGAS)
        (fonte,) = res.diagnostico["historico"]
        assert fonte["fator_recencia"] == pytest.approx(
            2.0 ** (fonte["idade_dias"] / sb.MEIA_VIDA_DIAS)
        )
        pesos[idade] = res.diagnostico["peso_medio"]["heroi_patches_anteriores"]
    assert pesos[112] < 0.5 * pesos[14]


def test_mesma_regiao_e_mesma_janela_nao_e_historico_mas_outra_regiao_e():
    mundo = _mundo(seed=9)
    atual = _snap(mundo["tiers"])
    gemea = _snap({"Grandmaster": mundo["observa"](45.0)})  # mesma região, mesma janela
    europa = _snap({"Grandmaster": mundo["observa"](45.0)}, regiao="Europe")
    res = sb.estima(atual, [gemea, europa], ROLES, VAGAS)
    (fonte,) = res.diagnostico["historico"]
    assert fonte["regiao"] == "Europe" and fonte["outra_regiao"] is True
    assert fonte["idade_dias"] == 0.0 and fonte["fator_recencia"] == 1.0
    assert res.diagnostico["peso_medio"]["heroi_outras_regioes"] > 0.05


def test_deriva_tem_piso():
    mundo = _mundo(seed=10)
    europa = _snap({"Grandmaster": mundo["observa"](45.0)}, regiao="Europe")
    res = sb.estima(_snap(mundo["tiers"]), [europa], ROLES, VAGAS)
    (fonte,) = res.diagnostico["historico"]
    assert fonte["deriva_heroi"] >= sb.DERIVA_MIN - 1e-9
    assert fonte["deriva_mapa"] >= sb.DERIVA_MIN - 1e-9


def test_fonte_que_destoa_num_heroi_nao_arrasta_a_estimativa():
    # Um herói levou "nerf" desde a coleta antiga: lá ele estava 25 pp acima.
    # O peso robusto corta a influência dessa fonte NAQUELE herói.
    mundo = _mundo(seed=11)
    atual = _snap(mundo["tiers"])
    desvio = np.zeros(H)
    desvio[5] = 25.0
    sem = sb.estima(atual, [_historico(mundo, 10)], ROLES, VAGAS)
    com = sb.estima(atual, [_historico(mundo, 10, desvio=desvio)], ROLES, VAGAS)
    puxao = float(np.mean(com.wr[5] - sem.wr[5]))
    assert puxao < 2.0, puxao  # sem robustez seria uma fração grande dos 25 pp
    outros = np.delete(np.arange(H), 5)
    assert np.max(np.abs(com.wr[outros] - sem.wr[outros])) < 1.0


def test_regiao_que_joga_diferente_recebe_deriva_alta_e_pesa_pouco():
    mundo = _mundo(seed=12)
    rng = np.random.default_rng(120)
    atual = _snap(mundo["tiers"])
    parecida = _snap({"Grandmaster": mundo["observa"](45.0)}, regiao="Europe")
    gm = mundo["observa"](45.0)
    meta_propria = rng.normal(0, 6.0, H)  # meta bem diferente
    diferente = _snap(
        {
            "Grandmaster": replace(
                gm, wr=gm.wr + meta_propria[:, None], wr_all=gm.wr_all + meta_propria
            )
        },
        regiao="Asia",
    )
    res = sb.estima(atual, [parecida, diferente], ROLES, VAGAS)
    fontes = {f["regiao"]: f for f in res.diagnostico["historico"]}
    assert fontes["Asia"]["deriva_heroi"] > 3.0
    assert fontes["Asia"]["peso_heroi"] < fontes["Europe"]["peso_heroi"]
