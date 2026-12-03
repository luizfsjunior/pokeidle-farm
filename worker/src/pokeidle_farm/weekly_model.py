"""Regras do Prey, da raid Gigantamax e do Sacrifício, portadas do código público do jogo.

Ver docs/design/raids-oferenda-prey-sacrificio.md. Fontes (lidas em 03/12/2026): `shared/prey.mjs`,
`shared/raid.mjs`, `shared/sacrificio.mjs`, `shared/dia-sazonal.mjs` e `shared/fuso-brasilia.mjs`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
BRT_MS = 3 * HOUR_MS  # FUSO_BRASILIA_MS
SEASON_SHIFT_MS = BRT_MS - 6 * HOUR_MS  # o dia sazonal vira às 18:00 de Brasília


# --- Prey (prey.mjs) ------------------------------------------------------------------------

PREY_ROLL_ALL = "tudo"  # roletada inteira: grátis, uma por dia por cartela
PREY_VALUE = {
    "dano": (10, 20, 30, 40, 50),
    "defesa": (10, 20, 30, 40, 50),
    "captura": (2, 4, 6, 8, 10),
    "spawn": (1, 2, 3, 4, 5),
}
# Quanto cada bônus mexe nos abates por hora. O jogo não diz: é uma estimativa conservadora até haver
# medição. Dano +v% abate mais rápido, mas a espera entre as ondas não muda, então conta a metade;
# cada selvagem extra por onda conta 5%. Defesa e captura não mudam o ritmo.
PREY_DAMAGE_WEIGHT = 0.5
PREY_SPAWN_WEIGHT = 0.05


def season_day(ms: float) -> str:
    """chaveDoDiaSazonal: o dia do Prey (vira às 18:00 de Brasília = 21:00 UTC)."""
    return datetime.fromtimestamp((ms - SEASON_SHIFT_MS) / 1000, UTC).strftime("%Y-%m-%d")


@dataclass(frozen=True)
class PreyCard:
    options: tuple[int, ...]  # as 9 espécies sorteadas (vazio: ainda não roletou)
    pick: int | None
    bonus: str | None
    stars: int | None


def prey_card(automation: Any, day: str, card: int = 0) -> PreyCard | None:
    """A cartela `card` de hoje (normalizarPrey). None: ainda não roletou hoje."""
    prey = automation.get("prey") if isinstance(automation, dict) else None
    if not isinstance(prey, dict) or prey.get("dia") != day:
        return None
    cards = prey.get("cartelas")
    c = cards[card] if isinstance(cards, list) and len(cards) > card else None
    return parse_card(c)


def parse_card(c: Any) -> PreyCard | None:
    if not isinstance(c, dict):
        return None
    options = tuple(int(x) for x in c.get("lista") or [] if _pos_int(x))
    if not options:
        return None
    pick = int(c["pk"]) if _pos_int(c.get("pk")) and int(c["pk"]) in options else None
    stars = c.get("est") if isinstance(c.get("est"), int) and 1 <= c["est"] <= 5 else None
    bonus = c.get("bonus") if c.get("bonus") in PREY_VALUE else None
    return PreyCard(options=options, pick=pick, bonus=bonus, stars=stars)


def prey_value(bonus: str | None, stars: int | None) -> int:
    if bonus not in PREY_VALUE or not isinstance(stars, int) or not 1 <= stars <= 5:
        return 0
    return PREY_VALUE[bonus][stars - 1]


def prey_kph_mult(card: PreyCard | None) -> float:
    """O ganho estimado de abates/h na hunt da espécie escolhida (1,0 sem bônus que mexa no ritmo)."""
    if card is None or card.pick is None:
        return 1.0
    v = prey_value(card.bonus, card.stars)
    if card.bonus == "dano":
        return 1 + PREY_DAMAGE_WEIGHT * v / 100
    if card.bonus == "spawn":
        return 1 + PREY_SPAWN_WEIGHT * v
    return 1.0


def pick_prey(options: tuple[int, ...], xp_by_species: dict[int, float]) -> int | None:
    """A espécie da lista cuja melhor hunt alcançável rende mais XP/h (o bônus é o mesmo para as 9,
    então quem decide é a hunt). None: nenhuma das 9 tem hunt alcançável."""
    best: tuple[float, int] | None = None
    for sp in options:
        xph = xp_by_species.get(sp)
        if xph is None or xph <= 0:
            continue
        if best is None or xph > best[0]:
            best = (xph, sp)
    return best[1] if best else None


# --- raid Gigantamax (raid.mjs) -----------------------------------------------------------

RAID_TOKEN_ID = 70000  # Bronze Boss Token, o mesmo dos bosses
RAID_SINCE = datetime(2026, 10, 26, tzinfo=UTC)  # RAID_DESDE (segunda-feira)


@dataclass(frozen=True)
class RaidEdition:
    id: str  # gx-AAAA-MM-DD (a segunda-feira da batalha)
    number: int
    signup_from: datetime  # terça 12:00 de Brasília
    signup_until: datetime  # segunda 16:00 de Brasília
    battle_at: datetime  # segunda 20:00 de Brasília

    def signup_open(self, now: datetime) -> bool:
        return self.signup_from <= now < self.signup_until


def raid_of(monday: datetime) -> RaidEdition:
    day = datetime(monday.year, monday.month, monday.day, tzinfo=UTC)

    def at(hour: int, days: int = 0) -> datetime:
        return day + timedelta(days=days, hours=hour) + timedelta(milliseconds=BRT_MS)

    return RaidEdition(
        id=f"gx-{day:%Y-%m-%d}",
        number=round((day - RAID_SINCE) / timedelta(days=7)) + 1,
        signup_from=at(12, -6),
        signup_until=at(16),
        battle_at=at(20),
    )


def raid_now(now: datetime) -> RaidEdition:
    """raidDaVez: a edição da semana (a semana vira na terça 12:00 de Brasília)."""
    if now < raid_of(RAID_SINCE).signup_from:
        return raid_of(RAID_SINCE)
    s = now - timedelta(milliseconds=BRT_MS) - timedelta(hours=12)
    since_tuesday = (s.weekday() - 1) % 7  # weekday(): segunda = 0
    tuesday = datetime(s.year, s.month, s.day, tzinfo=UTC) - timedelta(days=since_tuesday)
    return raid_of(tuesday + timedelta(days=6))


# --- Sacrifício (sacrificio.mjs) ----------------------------------------------------------

SACRIFICE_GRADE_MIN = 3.5
SACRIFICE_BATCH_MAX = 50
SACRIFICE_BONE_ID = 70018  # Osso de Sacrifício: 10 pontos cada
SACRIFICE_BONE_POINTS = 10
SACRIFICE_CAP = 1000
# (nível, pontos, horas de XP ×1,2)
SACRIFICE_LEVELS = ((1, 50, 8), (2, 125, 24), (3, 250, 60), (4, 500, 144), (5, 1000, 336))
SACRIFICE_BOOST_CAP_MS = 30 * DAY_MS


def sacrifice_state(automation: Any) -> tuple[int, int]:
    """(pontos na barra, boost até em ms) de `automation.sacrificio` ({pts, ate, n})."""
    s = automation.get("sacrificio") if isinstance(automation, dict) else None
    s = s if isinstance(s, dict) else {}
    pts = s.get("pts")
    ate = s.get("ate")
    return (
        int(min(max(pts, 0), SACRIFICE_CAP)) if isinstance(pts, int | float) else 0,
        int(ate) if isinstance(ate, int | float) and ate > 0 else 0,
    )


def sacrifice_level(pts: int) -> tuple[int, int, int] | None:
    reached = None
    for lv in SACRIFICE_LEVELS:
        if pts >= lv[1]:
            reached = lv
    return reached


def can_redeem(pts: int, boost_until_ms: int, now_ms: int, min_level: int) -> bool:
    """Resgatar troca a barra pelo nível alcançado e zera os pontos. Só a partir de `min_level`, ou
    com a barra cheia (o que passar de 1.000 se perde), e se o boost somado não passa do teto."""
    lv = sacrifice_level(pts)
    if lv is None or (lv[0] < min_level and pts < SACRIFICE_CAP):
        return False
    end = max(boost_until_ms, now_ms) + lv[2] * HOUR_MS
    return end - now_ms <= SACRIFICE_BOOST_CAP_MS


def _pos_int(x: Any) -> bool:
    try:
        return int(x) > 0
    except (TypeError, ValueError):
        return False
