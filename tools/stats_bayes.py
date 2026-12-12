"""stats_bayes.py — Estimador bayesiano das stats de meta por mapa (Mestre + GM).

Ferramenta OFFLINE de publicação, usada por `tools/coletar_stats3.py`. Puro (só
numpy, sem I/O) e fora do executável. Ver DOCUMENTACAO.md, "Stats de meta
(Mestre + GM, estimador bayesiano)".

O problema
----------
A página de rates da Blizzard só mostra dados desde o início do patch MAIS
RECENTE, e em Mestre/Grão-Mestre a amostra POR MAPA é pequena — no começo de um
patch aparecem winrates de 0% e 100%. Usados crus, esses números fazem o ruído
decidir o MetaStrength (z-score do winrate dentro da role).

O modelo
--------
O winrate do herói h no mapa m, em Mestre+GM, é decomposto em

    p(h, m) = W(h) + D(h, m)

- **W(h)**, a força geral do herói no alto rank (todos os mapas juntos: ~30x a
  amostra de um mapa). Fontes, cada uma com peso = 1/variância:
    * o agregado "all-maps" de Mestre e de GM do patch atual;
    * o winrate do herói em TODOS os ranks no patch atual, como âncora — com
      variância τ_W² = o quanto o alto rank costuma se afastar dele;
    * Mestre/GM de OUTRAS regiões no mesmo patch e os patches anteriores
      ("fontes auxiliares", abaixo).
- **D(h, m)**, o efeito do mapa. Prior: o efeito do mapa medido em todos os
  ranks (amostra enorme), escalado por β; observações: os dados por mapa de
  Mestre/GM do patch atual e das fontes auxiliares.

Todas as variâncias saem dos próprios dados, por máxima verossimilhança:

- **ruído amostral**: var = K_tier · q / (s_mapa · pickrate^γ). `s_mapa` é a
  fatia do tempo de jogo do tier naquele mapa, estimada pela identidade
  `pickrate_all-maps = Σ_mapas s · pickrate_mapa` (NNLS); o número de partidas
  cresce LINEARMENTE com ela. `q` = p(1-p) normalizado. γ < 1 é o achado
  empírico de que herói de pickrate baixa (troca no meio da partida) aparece em
  mais partidas do que o tempo de jogo dele sugere;
- **variâncias verdadeiras** (τ_W², τ² do mapa): componentes de variância;
- **fontes auxiliares**: cada uma soma ao próprio ruído amostral a sua DERIVA,
  estimada à parte — o quanto aquela fonte se afasta do presente na região-alvo
  (mudança de patch, diferença de meta entre regiões), com piso DERIVA_MIN.
  Uma região que joga diferente (a Ásia, por exemplo) recebe deriva alta e
  pesa pouco, sem precisar de regra manual;
- **recência**: a variância do dado de um patch anterior ainda é multiplicada
  por 2^(idade / MEIA_VIDA_DIAS). Quanto mais velho, menos pesa — e o dado
  atual passa a dominar sozinho à medida que a amostra do patch cresce. Além
  disso, a combinação é ROBUSTA: uma fonte que destoa muito do presente num
  herói (buff/nerf) perde peso NAQUELE herói na proporção da discrepância (peso
  Student-t, ν = 4), em vez de puxar a estimativa.

Onde há muita amostra, o número observado manda; onde há pouca, o estimador
puxa para o que as fontes mais confiáveis indicam, na medida que os dados
justificam. A pickrate passa pelo mesmo tratamento (prior = pickrate geral do
herói no alto rank x popularidade relativa do mapa em todos os ranks) e é
renormalizada para somar 100% por vaga em cada role e mapa.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

import numpy as np

TIERS_ALTOS: tuple[str, ...] = ("Master", "Grandmaster")
TIER_REFERENCIA = "All"

GAMMAS: tuple[float, ...] = (0.5, 0.625, 0.75, 0.875, 1.0)
BETAS: tuple[float, ...] = tuple(float(b) for b in np.linspace(0.0, 1.5, 16))
TAU_MAPA_MIN = 1.0  # pp — piso do desvio verdadeiro do mapa no alto rank (ver estima())
TAU_HEROI_MIN = 0.5  # pp — piso do desvio do alto rank em relação a todos os ranks
DERIVA_MIN = 0.5  # pp — piso do desvio de uma fonte auxiliar em relação ao presente
MEIA_VIDA_DIAS = 28.0  # recência: a cada 28 dias o dado antigo vale metade
NU_ROBUSTO = 4.0  # graus de liberdade do peso Student-t do dado antigo
SHARE_MIN = 0.001  # fatia mínima de um mapa (NNLS pode zerar um mapa com dados)
Q_MIN = 0.2
WR_LIMITES = (1.0, 99.0)

_GRADE_TAU2 = np.concatenate(([0.0], np.geomspace(1e-3, 400.0, 48)))
# Escala do ruído: nunca exatamente 0 (variância 0 seria lida como "sem dado"
# por _combina e quebraria 1/K). O mínimo, 1e-7, já é "praticamente sem ruído":
# o dado observado manda.
_GRADE_K = np.geomspace(1e-7, 1e4, 81)


# ---------------------------------------------------------------------------
# Estruturas
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TierData:
    """Rates de UM tier: herói x mapa e o agregado de todos os mapas.

    Winrate e pickrate em %, NaN = sem dado ("--" da Blizzard ou página ausente).
    `wr_all`/`pr_all` são NaN quando a página "all-maps" não existe.
    """

    wr: np.ndarray  # (H, M)
    pr: np.ndarray  # (H, M)
    wr_all: np.ndarray  # (H,)
    pr_all: np.ndarray  # (H,)


@dataclass(frozen=True)
class Snapshot:
    """Coleta da Blizzard de um patch: janela [inicio_patch, coletado_em].

    `regiao` vazia = mesma região da coleta atual (útil nos testes).
    """

    coletado_em: date
    inicio_patch: date
    tiers: dict[str, TierData]
    regiao: str = ""

    @property
    def meio(self) -> float:
        """Meio da janela de dados, em dias (ordinal) — base da idade."""
        return (self.inicio_patch.toordinal() + self.coletado_em.toordinal()) / 2.0

    def outra_regiao(self, outro: Snapshot) -> bool:
        return bool(self.regiao and outro.regiao and self.regiao != outro.regiao)


@dataclass
class Resultado:
    wr: np.ndarray  # (H, M) winrate estimado, %
    pr: np.ndarray  # (H, M) pickrate estimada, %
    diagnostico: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Peças
# ---------------------------------------------------------------------------
def participacao_mapas(td: TierData, iteracoes: int = 5000) -> np.ndarray:
    """Fatia do tempo de jogo de cada mapa no tier (soma 1).

    Resolve `pr_all ≈ pr @ s`, s >= 0, por atualizações multiplicativas (NNLS
    com dados não negativos). Sem agregado "all-maps" utilizável, devolve fatias
    iguais. Mapa com fatia estimada ~0 recebe o piso SHARE_MIN.
    """
    m = td.pr.shape[1]
    linhas = np.isfinite(td.pr_all)
    if linhas.sum() < max(m // 2, 1):
        return np.full(m, 1.0 / m)
    p = np.nan_to_num(td.pr[linhas], nan=0.0)
    alvo = td.pr_all[linhas]
    s = np.full(m, 1.0 / m)
    ptp = p.T @ p
    pta = p.T @ alvo
    for _ in range(iteracoes):
        s *= pta / np.maximum(ptp @ s, 1e-12)
    s = np.maximum(s / max(s.sum(), 1e-12), SHARE_MIN)
    return s / s.sum()


def _q(wr: np.ndarray) -> np.ndarray:
    """p(1-p) normalizado (1 em 50%), com piso para winrates extremos."""
    wr = np.where(np.isfinite(wr), wr, 50.0)
    return np.clip(wr * (100.0 - wr) / 2500.0, Q_MIN, 1.0)


def _melhor_na_grade(
    r2: np.ndarray,
    z1: np.ndarray,
    z2: np.ndarray,
    base: np.ndarray,
    grade_a: np.ndarray,
    grade_c: np.ndarray,
) -> tuple[float, float, float]:
    """(log-verossimilhança, a, c) do melhor ponto da grade, var = base + a·z1 + c·z2."""
    top = (-np.inf, 0.0, 0.0)
    for a in grade_a:
        v = np.maximum(base[None, :] + a * z1[None, :] + grade_c[:, None] * z2[None, :], 1e-9)
        ll = -0.5 * (np.log(v) + r2[None, :] / v).sum(axis=1)
        i = int(np.argmax(ll))
        if ll[i] > top[0]:
            top = (float(ll[i]), float(a), float(grade_c[i]))
    return top


def _vizinhanca(x: float, grade: np.ndarray) -> np.ndarray:
    """Grade fina em escala log ao redor de x (ou perto de zero, se x == 0)."""
    if x <= 0.0:
        return np.concatenate(([0.0], np.geomspace(grade[1] / 10, grade[1] * 2, 12)))
    return np.geomspace(x / 1.6, x * 1.6, 15)


def _ml_dois(
    r2: np.ndarray, z1: np.ndarray, z2: np.ndarray, base: np.ndarray | float = 0.0
) -> tuple[float, float, float]:
    """Máxima verossimilhança gaussiana de var = base + a·z1 + c·z2 (a, c >= 0).

    Grade em duas etapas (grossa + refinamento local em escala log). Devolve
    (a, c, log-verossimilhança).
    """
    b = np.broadcast_to(np.asarray(base, dtype=float), r2.shape)
    _ll, a, c = _melhor_na_grade(r2, z1, z2, b, _GRADE_TAU2, _GRADE_K)
    ll, a, c = _melhor_na_grade(
        r2, z1, z2, b, _vizinhanca(a, _GRADE_TAU2), _vizinhanca(c, _GRADE_K)
    )
    return a, c, ll


def _ml_tau2(r2: np.ndarray, base: np.ndarray) -> float:
    """Máxima verossimilhança de τ² em var = base + τ² (base conhecida)."""
    um, zero, c0 = np.ones_like(r2), np.zeros_like(r2), np.zeros(1)
    b = np.broadcast_to(np.asarray(base, dtype=float), r2.shape)
    _ll, a, _c = _melhor_na_grade(r2, um, zero, b, _GRADE_TAU2, c0)
    _ll, a, _c = _melhor_na_grade(r2, um, zero, b, _vizinhanca(a, _GRADE_TAU2), c0)
    return a


def _combina(
    valores: Sequence[np.ndarray], variancias: Sequence[np.ndarray]
) -> tuple[np.ndarray, np.ndarray]:
    """Média ponderada por precisão (1/var), ignorando entradas sem dado."""
    prec = np.zeros(np.shape(valores[0]))
    soma = np.zeros(np.shape(valores[0]))
    for v, var in zip(valores, variancias, strict=True):
        ok = np.isfinite(v) & np.isfinite(var) & (var > 0)
        prec += np.where(ok, 1.0 / np.where(ok, var, 1.0), 0.0)
        soma += np.where(ok, np.where(ok, v, 0.0) / np.where(ok, var, 1.0), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        media = np.where(prec > 0, soma / prec, np.nan)
        var = np.where(prec > 0, 1.0 / prec, np.inf)
    return media, var


@dataclass(frozen=True)
class AjusteTier:
    beta: float
    tau2: float
    k: float
    ll: float
    shares: np.ndarray


def _validos(td: TierData) -> np.ndarray:
    return (
        np.isfinite(td.wr)
        & np.isfinite(td.pr)
        & (td.pr > 0)
        & (np.isfinite(td.wr_all) & np.isfinite(td.pr_all) & (td.pr_all > 0))[:, None]
    )


def _x_mapa(td: TierData, shares: np.ndarray, gamma: float) -> np.ndarray:
    """Escala do ruído de um winrate por mapa: q / (s · pr^γ)."""
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        return _q(td.wr_all)[:, None] / (shares[None, :] * td.pr**gamma)


def _x_heroi(td: TierData, gamma: float) -> np.ndarray:
    """Escala do ruído do winrate all-maps (s = 1): q / pr_all^γ."""
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        return _q(td.wr_all) / td.pr_all**gamma


def _ajusta_tier(
    td: TierData, shares: np.ndarray, delta: np.ndarray, gamma: float, betas: Sequence[float]
) -> AjusteTier:
    """Ruído (K) e desvio verdadeiro (τ²) do tier, com o efeito de mapa β·Δ."""
    ok = _validos(td)
    if ok.sum() < 30:
        return AjusteTier(1.0, 0.0, np.inf, -np.inf, shares)
    # resíduo mapa - all-maps: o ruído dos dois soma
    xg = (_x_mapa(td, shares, gamma) + _x_heroi(td, gamma)[:, None])[ok]
    melhor = AjusteTier(1.0, 0.0, np.inf, -np.inf, shares)
    for beta in betas:
        r2 = ((td.wr - td.wr_all[:, None] - beta * delta)[ok]) ** 2
        tau2, k, ll = _ml_dois(r2, np.ones_like(r2), xg)
        if ll > melhor.ll:
            melhor = AjusteTier(float(beta), tau2, k, ll, shares)
    return melhor


def _var_obs_mapa(td: TierData, aj: AjusteTier, gamma: float) -> np.ndarray:
    var = aj.k * _x_mapa(td, aj.shares, gamma)
    return np.where(np.isfinite(td.wr) & np.isfinite(var) & (td.pr > 0), var, np.inf)


def _var_obs_heroi(td: TierData, aj: AjusteTier, gamma: float) -> np.ndarray:
    var = aj.k * _x_heroi(td, gamma)
    return np.where(np.isfinite(td.wr_all) & np.isfinite(var) & (td.pr_all > 0), var, np.inf)


def _completa_agregado(td: TierData, shares: np.ndarray) -> TierData:
    """Sem página "all-maps": reconstrói o agregado pela média dos mapas pesada
    por fatia x pickrate (a mesma identidade usada nas fatias)."""
    if np.isfinite(td.wr_all).any():
        return td
    peso = np.where(np.isfinite(td.wr) & np.isfinite(td.pr), td.pr * shares[None, :], 0.0)
    soma = peso.sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        wr_all = np.where(soma > 0, (peso * np.nan_to_num(td.wr)).sum(axis=1) / soma, np.nan)
        pr_all = np.where(soma > 0, soma, np.nan)
    return TierData(td.wr, td.pr, wr_all, pr_all)


def _fator_recencia(idade_dias: float, meia_vida: float = MEIA_VIDA_DIAS) -> float:
    return float(2.0 ** (max(idade_dias, 0.0) / meia_vida))


def _peso_robusto(discrepancia: np.ndarray, var_total: np.ndarray) -> np.ndarray:
    """Peso Student-t (<= 1) de uma observação antiga pela discrepância padronizada.

    z² = discrepância² / variância esperada; peso = (ν + 1) / (ν + z²), limitado a
    1. A variância da observação é DIVIDIDA pelo peso: quem destoa pesa menos.
    """
    with np.errstate(divide="ignore", invalid="ignore"):
        z2 = np.where(np.isfinite(discrepancia) & (var_total > 0), discrepancia**2 / var_total, 0.0)
    return np.minimum((NU_ROBUSTO + 1.0) / (NU_ROBUSTO + z2), 1.0)


# ---------------------------------------------------------------------------
# Estimador
# ---------------------------------------------------------------------------
def estima(
    atual: Snapshot,
    historico: Sequence[Snapshot],
    roles: Sequence[str],
    vagas: dict[str, int],
    meia_vida: float = MEIA_VIDA_DIAS,
) -> Resultado:
    """Winrate e pickrate por herói x mapa em Mestre+GM (ver docstring do módulo).

    `roles[i]` é a role do herói da linha i; `vagas` = vagas por time em cada
    role (para a renormalização da pickrate). `historico` são as fontes
    auxiliares: coletas de patches ANTERIORES da mesma região e coletas de
    OUTRAS regiões (de qualquer patch). Uma coleta da mesma região que não seja
    mais antiga que a atual é ignorada.

    Cada fonte auxiliar entra como uma observação a mais do herói (agregado) e
    do efeito de cada mapa, com variância = ruído amostral + desvio estimado
    daquela fonte em relação ao presente (deriva temporal e/ou diferença
    regional, por máxima verossimilhança), x fator de recência, / peso robusto.
    """
    if TIER_REFERENCIA not in atual.tiers:
        raise ValueError(f"a coleta atual precisa do tier de referência '{TIER_REFERENCIA}'")
    altos = [t for t in TIERS_ALTOS if t in atual.tiers]
    if not altos:
        raise ValueError(f"a coleta atual não tem nenhum dos tiers {TIERS_ALTOS}")

    ref = atual.tiers[TIER_REFERENCIA]
    n_herois, _n_mapas = ref.wr.shape
    roles_arr = np.asarray(roles)
    diag: dict = {"tiers": {}, "historico": []}

    # --- efeito de mapa em todos os ranks (Δ) e âncora do herói (W_A) --------
    delta = np.nan_to_num(ref.wr - ref.wr_all[:, None], nan=0.0)
    w_ref = np.where(np.isfinite(ref.wr_all), ref.wr_all, 50.0)

    # --- ruído de cada tier alto: γ comum, (β, τ², K) por tier ---------------
    tds = {t: atual.tiers[t] for t in altos}
    shares = {t: participacao_mapas(td) for t, td in tds.items()}
    melhor_gamma, melhor_ll, ajustes = GAMMAS[-1], -np.inf, {}
    for gamma in GAMMAS:
        aj = {t: _ajusta_tier(td, shares[t], delta, gamma, BETAS) for t, td in tds.items()}
        ll = sum(a.ll for a in aj.values())
        if ll > melhor_ll:
            melhor_gamma, melhor_ll, ajustes = gamma, ll, aj
    gamma = melhor_gamma
    ajustes = {t: a for t, a in ajustes.items() if np.isfinite(a.k)}
    if not ajustes:
        raise ValueError("amostra insuficiente nos tiers altos para estimar o ruído")
    diag["gamma"] = gamma
    for t, a in ajustes.items():
        top = np.argsort(-a.shares)[:3]
        diag["tiers"][t] = {
            "K": a.k,
            "log_verossimilhanca": a.ll,
            "beta": a.beta,
            "tau": float(np.sqrt(a.tau2)),
            "amostra_relativa": 1.0 / a.k,
            "mapas_mais_jogados": [int(i) for i in top],
        }

    # --- observações atuais combinadas (Mestre + GM) -------------------------
    y_mapa, v_mapa = _combina(
        [tds[t].wr for t in ajustes], [_var_obs_mapa(tds[t], ajustes[t], gamma) for t in ajustes]
    )
    y_heroi, v_heroi = _combina(
        [tds[t].wr_all for t in ajustes],
        [_var_obs_heroi(tds[t], ajustes[t], gamma) for t in ajustes],
    )

    # --- nível do herói, patch atual: âncora W_A + agregado do alto rank -----
    ok = np.isfinite(y_heroi)
    tau2_w = max(
        _ml_tau2((y_heroi[ok] - w_ref[ok]) ** 2, v_heroi[ok]) if ok.sum() >= 5 else 0.0,
        TAU_HEROI_MIN**2,
    )
    w0, v_w0 = _combina([w_ref, y_heroi], [np.full(n_herois, tau2_w), v_heroi])
    diag["tau_heroi"] = float(np.sqrt(tau2_w))

    # --- fontes auxiliares (patches anteriores, outras regiões) --------------
    epocas = []
    for snap in historico:
        outra_regiao = snap.outra_regiao(atual)
        idade = atual.meio - snap.meio
        if idade <= 0 and not outra_regiao:
            continue  # mesma região e mesma janela (ou futura): não é histórico
        idade = max(idade, 0.0)
        tiers_ep = [t for t in TIERS_ALTOS if t in snap.tiers]
        if not tiers_ep:
            continue
        ys_m, vs_m, ys_h, vs_h = [], [], [], []
        for t in tiers_ep:
            sh = participacao_mapas(snap.tiers[t])
            td = _completa_agregado(snap.tiers[t], sh)
            beta_t = ajustes[t].beta if t in ajustes else 1.0
            aj = _ajusta_tier(td, sh, delta, gamma, [beta_t])
            if not np.isfinite(aj.k):
                continue
            ys_m.append(td.wr - td.wr_all[:, None])  # desvio do mapa na época
            vs_m.append(_var_obs_mapa(td, aj, gamma) + _var_obs_heroi(td, aj, gamma)[:, None])
            ys_h.append(td.wr_all)
            vs_h.append(_var_obs_heroi(td, aj, gamma))
        if not ys_h:
            continue
        d_ep, v_d_ep = _combina(ys_m, vs_m)
        y_ep, v_ep = _combina(ys_h, vs_h)
        fator = _fator_recencia(idade, meia_vida)
        # Deriva do herói: o quanto a força geral mudou de lá para cá (ou difere
        # entre as regiões). Piso DERIVA_MIN: nenhuma fonte é cópia do presente.
        okh = np.isfinite(y_ep) & np.isfinite(v_ep)
        deriva_w_ml = (
            _ml_tau2((y_ep[okh] - w0[okh]) ** 2, v_ep[okh] + v_w0[okh])
            if okh.sum() >= 5
            else np.inf
        )
        deriva_w = max(deriva_w_ml, DERIVA_MIN**2)
        peso_w = _peso_robusto(y_ep - w0, deriva_w + v_ep + v_w0)
        epocas.append(
            {
                "snap": snap,
                "outra_regiao": outra_regiao,
                "idade": idade,
                "fator": fator,
                "y_heroi": y_ep,
                "var_heroi": (deriva_w + v_ep) * fator / peso_w,
                "d_mapa": d_ep,
                "v_d_mapa": v_d_ep,
                "deriva_w": deriva_w,
                "deriva_w_ml": deriva_w_ml,
            }
        )

    # --- nível do herói final -------------------------------------------------
    w_hat, v_w = _combina(
        [w_ref, y_heroi] + [e["y_heroi"] for e in epocas],
        [np.full(n_herois, tau2_w), v_heroi] + [e["var_heroi"] for e in epocas],
    )

    # --- nível do mapa: τ² e β no patch atual ---------------------------------
    okm = np.isfinite(y_mapa) & np.isfinite(v_mapa)
    melhor = (-np.inf, 1.0, TAU_MAPA_MIN**2)
    for beta in BETAS:
        r2 = ((y_mapa - w_hat[:, None] - beta * delta)[okm]) ** 2
        base = (v_mapa + v_w[:, None])[okm]
        tau2 = _ml_tau2(r2, base)
        v = np.maximum(base + tau2, 1e-9)
        ll = float(-0.5 * (np.log(v) + r2 / v).sum())
        if ll > melhor[0]:
            melhor = (ll, float(beta), tau2)
    _ll, beta, tau2_mapa_ml = melhor
    tau2_mapa = max(tau2_mapa_ml, TAU_MAPA_MIN**2)
    diag.update(
        {
            "beta_mapa": beta,
            "tau_mapa": float(np.sqrt(tau2_mapa)),
            "tau_mapa_ml": float(np.sqrt(tau2_mapa_ml)),
        }
    )

    # Deriva do efeito de mapa de cada época: o quanto o desvio do mapa mudou.
    for e in epocas:
        d, v_d = e["d_mapa"], e["v_d_mapa"]
        oke = np.isfinite(d) & np.isfinite(v_d)
        r2 = ((d - beta * delta)[oke]) ** 2
        deriva_d_ml = _ml_tau2(r2, v_d[oke] + tau2_mapa) if oke.sum() >= 30 else np.inf
        deriva_d = max(deriva_d_ml, DERIVA_MIN**2)
        peso_d = _peso_robusto(d - beta * delta, deriva_d + v_d + tau2_mapa)
        e["var_d_mapa"] = (deriva_d + v_d) * e["fator"] / peso_d
        e["deriva_d"] = deriva_d
        e["deriva_d_ml"] = deriva_d_ml

    # --- posterior do mapa e do winrate final ---------------------------------
    d_tilde, v_d_tilde = _combina(
        [beta * delta] + [e["d_mapa"] for e in epocas],
        [np.full(delta.shape, tau2_mapa)] + [e["var_d_mapa"] for e in epocas],
    )
    p_prior = w_hat[:, None] + d_tilde
    v_prior = v_w[:, None] + v_d_tilde
    wr, v_post = _combina([p_prior, y_mapa], [v_prior, v_mapa])
    wr = np.clip(wr, *WR_LIMITES)

    # --- pickrate --------------------------------------------------------------
    pr = _estima_pickrate(tds, ajustes, ref, roles_arr, vagas)

    # --- diagnóstico: de onde veio cada número ---------------------------------
    def _precisao(var: np.ndarray) -> np.ndarray:
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(np.isfinite(var) & (var > 0), 1.0 / np.where(var > 0, var, 1.0), 0.0)

    def _soma(arrays: list[np.ndarray], forma: tuple[int, ...]) -> np.ndarray:
        return sum(arrays, np.zeros(forma))

    # Nível do herói: fração da precisão de Ŵ vinda de cada fonte.
    prec_ancora = np.full(n_herois, 1.0 / tau2_w)
    prec_alto = _precisao(v_heroi)
    prec_ant = _soma(
        [_precisao(e["var_heroi"]) for e in epocas if not e["outra_regiao"]], (n_herois,)
    )
    prec_reg = _soma([_precisao(e["var_heroi"]) for e in epocas if e["outra_regiao"]], (n_herois,))
    prec_w_total = prec_ancora + prec_alto + prec_ant + prec_reg
    # Efeito do mapa: fração da precisão de D̃ vinda do prior (todos os ranks) e das fontes.
    forma = delta.shape
    prec_d_prior = np.full(forma, 1.0 / tau2_mapa)
    prec_d_ant = _soma([_precisao(e["var_d_mapa"]) for e in epocas if not e["outra_regiao"]], forma)
    prec_d_reg = _soma([_precisao(e["var_d_mapa"]) for e in epocas if e["outra_regiao"]], forma)
    prec_d_total = prec_d_prior + prec_d_ant + prec_d_reg
    diag["peso_medio"] = {
        "obs_mapa_patch_atual": float(
            np.mean(np.where(np.isfinite(y_mapa), v_post * _precisao(v_mapa), 0.0))
        ),
        "heroi_ancora_todos_os_ranks": float(np.mean(prec_ancora / prec_w_total)),
        "heroi_alto_rank_patch_atual": float(np.mean(prec_alto / prec_w_total)),
        "heroi_patches_anteriores": float(np.mean(prec_ant / prec_w_total)),
        "heroi_outras_regioes": float(np.mean(prec_reg / prec_w_total)),
        "mapa_efeito_todos_os_ranks": float(np.mean(prec_d_prior / prec_d_total)),
        "mapa_patches_anteriores": float(np.mean(prec_d_ant / prec_d_total)),
        "mapa_outras_regioes": float(np.mean(prec_d_reg / prec_d_total)),
    }
    for e in epocas:
        diag["historico"].append(
            {
                "regiao": e["snap"].regiao,
                "outra_regiao": e["outra_regiao"],
                "inicio_patch": e["snap"].inicio_patch.isoformat(),
                "coletado_em": e["snap"].coletado_em.isoformat(),
                "idade_dias": e["idade"],
                "fator_recencia": e["fator"],
                "deriva_heroi": float(np.sqrt(e["deriva_w"])),
                "deriva_heroi_ml": float(np.sqrt(e["deriva_w_ml"])),
                "deriva_mapa": float(np.sqrt(e["deriva_d"])),
                "deriva_mapa_ml": float(np.sqrt(e["deriva_d_ml"])),
                "peso_heroi": float(np.mean(_precisao(e["var_heroi"]) / prec_w_total)),
                "peso_mapa": float(np.mean(_precisao(e["var_d_mapa"]) / prec_d_total)),
            }
        )
    diag["incerteza_mediana_pp"] = float(np.median(np.sqrt(v_post)))
    return Resultado(wr=wr, pr=pr, diagnostico=diag)


def _estima_pickrate(
    tds: dict[str, TierData],
    ajustes: dict[str, AjusteTier],
    ref: TierData,
    roles: np.ndarray,
    vagas: dict[str, int],
) -> np.ndarray:
    """Pickrate por mapa em Mestre+GM, encolhida para a pickrate geral do herói
    no alto rank x popularidade relativa do mapa em todos os ranks."""
    # Amostra relativa de cada tier por mapa: fatia / K (K ∝ 1/amostra).
    num = np.zeros(ref.pr.shape)
    den = np.zeros(ref.pr.shape)
    num_all = np.zeros(ref.pr.shape[0])
    den_all = np.zeros(ref.pr.shape[0])
    for t, aj in ajustes.items():
        td = tds[t]
        n_tm = np.broadcast_to(aj.shares[None, :] / aj.k, td.pr.shape)
        ok = np.isfinite(td.pr)
        num += np.where(ok, n_tm * np.nan_to_num(td.pr), 0.0)
        den += np.where(ok, n_tm, 0.0)
        oka = np.isfinite(td.pr_all)
        num_all += np.where(oka, np.nan_to_num(td.pr_all) / aj.k, 0.0)
        den_all += np.where(oka, 1.0 / aj.k, 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        pr_obs = np.where(den > 0, num / den, np.nan)
        pr_heroi = np.where(den_all > 0, num_all / den_all, np.nan)
        razao = np.where(
            np.isfinite(ref.pr) & (ref.pr_all[:, None] > 0), ref.pr / ref.pr_all[:, None], 1.0
        )
    pr_heroi = np.where(np.isfinite(pr_heroi), pr_heroi, np.nan_to_num(ref.pr_all, nan=1.0))
    prior = np.maximum(pr_heroi[:, None] * razao, 0.01)

    ok = np.isfinite(pr_obs) & (den > 0)
    if ok.sum() >= 30:
        r2 = ((pr_obs - prior)[ok]) ** 2
        z1 = (prior**2)[ok]  # desvio verdadeiro relativo do mapa
        z2 = (prior / np.where(den > 0, den, 1.0))[ok]  # ruído multinomial ~ π/n
        a, c, _ll = _ml_dois(r2, z1, z2)
        with np.errstate(divide="ignore", invalid="ignore"):
            sinal = a * prior**2
            ruido = c * prior / np.where(den > 0, den, np.inf)
            lam = np.where(ok, sinal / np.maximum(sinal + ruido, 1e-12), 0.0)
        pr = prior + lam * np.where(ok, pr_obs - prior, 0.0)
    else:
        pr = prior

    # Renormaliza: em cada mapa, as pickrates de uma role somam 100% por vaga.
    pr = np.maximum(pr, 0.0)
    for role, n in vagas.items():
        linhas = roles == role
        if not linhas.any():
            continue
        soma = pr[linhas].sum(axis=0)
        pr[linhas] = np.where(
            soma > 0, pr[linhas] * (100.0 * n) / np.where(soma > 0, soma, 1.0), pr[linhas]
        )
    return pr
