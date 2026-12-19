"""team_format.py — Formato da partida (5v5 ou 6v6): composição dos slots. Puro.

Na scoreboard do TAB os jogadores de cada time saem SEMPRE na ordem tank, DPS,
suporte, e a posição do slot decide contra qual pasta de templates ele é
comparado. O que muda entre os formatos é quantos slots cada role ocupa:

  5v5: 1 tank,  2 DPS, 2 suportes  (ally1..ally5 / enemy1..enemy5)
  6v6: 2 tanks, 2 DPS, 2 suportes  (ally1..ally6 / enemy1..enemy6)

A GEOMETRIA de cada formato (coordenadas) fica no layout versionado
(data/layouts/ow_hero_select.json); quem decide o formato de uma captura é
infra.format_detect.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TeamFormat:
    """Formato da partida: nome e slots por role, na ordem da scoreboard."""

    name: str
    roles: tuple[str, ...]  # categoria (pasta de templates) de cada slot do time

    @property
    def team_size(self) -> int:
        return len(self.roles)

    def slot_categories(self) -> dict[str, str]:
        """{"ally1.png": "tank", ..., "enemy5.png": "sup"}."""
        return {
            f"{team}{i}.png": category
            for team in ("ally", "enemy")
            for i, category in enumerate(self.roles, start=1)
        }

    def player_slot(self, role: str | None) -> str | None:
        """Slot do PRÓPRIO jogador: o jogo o lista primeiro entre os da sua role.

        Fila Aberta (ALL) cai no primeiro slot do time; sem role, None.
        """
        if role == "ALL":
            return "ally1.png"
        category = (role or "").lower()
        if category not in self.roles:
            return None
        return f"ally{self.roles.index(category) + 1}.png"


FORMAT_5V5 = TeamFormat("5v5", ("tank", "dps", "dps", "sup", "sup"))
FORMAT_6V6 = TeamFormat("6v6", ("tank", "tank", "dps", "dps", "sup", "sup"))
