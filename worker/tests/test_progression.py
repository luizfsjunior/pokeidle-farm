"""Simulador, camada 2 (docs/design/simulador-2-progressao.md) e o Progress do foco XP."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from pokeidle_farm.actions import ActionGateway, ActionMode, PokemonEvolve, RateLimiter
from pokeidle_farm.bus import EventBus
from pokeidle_farm.model.progression import (
    Account,
    Bonus,
    HuntRef,
    gold_per_kill,
    plan_to,
)
from pokeidle_farm.plugins.base import AccountStateView, PluginContext
from pokeidle_farm.progress import Progress, bonuses_from_state, farm_pct_from_event
from pokeidle_farm.store.memory import MemoryStore
from pokeidle_farm.xp_model import total_xp

STATS = ("hp", "atk", "def", "spAtk", "spDef", "speed")
KEYS = ("baseHp", "baseAtk", "baseDef", "baseSpAtk", "baseSpDef", "baseSpeed")
NOW = datetime(2026, 11, 16, tzinfo=UTC)


def _raw(pid, t1, base, attacks=(), to=None, evo=None):
    return {
        "pokeId": pid,
        "type1": t1,
        **dict(zip(KEYS, base, strict=True)),
        "attacks": list(attacks),
        "evolvesToId": to,
        "evolveLevel": evo,
    }


LEAF = {
    "name": "Razor Leaf",
    "power": 56,
    "type": "GRASS",
    "category": "SPECIAL",
    "cooldownMs": 19600,
    "learnLevel": 1,
}
BIG = {
    "name": "Solar Beam",
    "power": 160,
    "type": "GRASS",
    "category": "SPECIAL",
    "cooldownMs": 33600,
    "learnLevel": 1,
}
RAW = {
    1: _raw(1, "GRASS", (45, 49, 49, 65, 65, 45), [LEAF], to=2, evo=12),
    2: _raw(2, "GRASS", (80, 82, 83, 100, 100, 80), [LEAF, BIG]),
    116: _raw(116, "WATER", (30, 40, 70, 70, 25, 60)),
    4: _raw(4, "FIRE", (39, 52, 43, 60, 50, 65)),
}
RULES = {
    "tabelaTipos": {
        "GRASS": {"WATER": 2, "FIRE": 0.5},
        "WATER": {"FIRE": 2, "GRASS": 0.5},
        "FIRE": {"GRASS": 2, "WATER": 0.5},
    },
    "ampliacaoHunt": 1.5,
    "multHpSelvagem": 5,
    "multDanoSelvagem": 1.8,
    "potencias": [{"n": 1, "bonus": 0, "chance": 100}],
}
HUNTS = [
    HuntRef("water1", 1, 116),
    HuntRef("fire1", 1, 4),
    HuntRef("water10", 10, 116),
    HuntRef("fire10", 10, 4),
]


def _account(level=5, stones=None, bonuses=()):
    prof = {
        "speciesId": 1,
        "level": level,
        "ivs": {s: 27 for s in STATS},
        "quality": 1.6,
        "potencia": 1,
    }
    return Account(level, total_xp(level), prof, total_xp(level), stones or {}, bonuses)


def test_gold_per_kill_matches_the_game_curve():
    assert round(gold_per_kill(1)) == round(36 * 1.15)
    assert 240 < gold_per_kill(20) < 260  # medido na Kabuto: ~250 por abate


def test_plan_reaches_goal_on_type_advantage_and_evolves():
    plan = plan_to(20, _account(stones={"Leaf Stone": 1}), HUNTS, RAW, RULES, NOW, n_kills=30)
    assert plan.stuck_at is None and plan.hours > 0
    assert {p.hunt for p in plan.phases} <= {"water1", "water10"}  # vantagem de tipo
    assert plan.evolutions == [{"level": 12, "from": 1, "to": 2, "stone": "Leaf Stone"}]
    assert plan.phases[-1].to_level == 20 and plan.phases[0].from_level == 5
    d = plan.as_dict(NOW)
    assert datetime.fromisoformat(d["eta"]) > NOW


def test_without_stone_there_is_no_evolution_and_it_is_slower():
    with_stone = plan_to(20, _account(stones={"Leaf Stone": 1}), HUNTS, RAW, RULES, NOW, n_kills=30)
    without = plan_to(20, _account(), HUNTS, RAW, RULES, NOW, n_kills=30)
    assert without.evolutions == [] and without.hours > with_stone.hours


def test_bonus_counts_until_it_expires():
    forever = plan_to(15, _account(bonuses=(Bonus(2.0, None),)), HUNTS, RAW, RULES, NOW, n_kills=30)
    none = plan_to(15, _account(), HUNTS, RAW, RULES, NOW, n_kills=30)
    # o dobro de XP corta o tempo pela metade, fora as trocas de hunt (tempo fixo)
    assert 1.8 < none.hours / forever.hours <= 2.0
    soon = Bonus(2.0, NOW + timedelta(minutes=1))
    expiring = plan_to(15, _account(bonuses=(soon,)), HUNTS, RAW, RULES, NOW, n_kills=30)
    assert forever.hours < expiring.hours <= none.hours


def test_hunts_that_lose_gold_are_skipped():
    # só a hunt de fogo (desvantagem): ou se paga, ou o plano trava ali
    plan = plan_to(12, _account(), [HuntRef("fire1", 1, 4)], RAW, RULES, NOW, n_kills=30)
    for p in plan.phases:
        assert p.net_gold_per_hour >= 0


def test_bonuses_and_event_from_state():
    b = bonuses_from_state(
        {
            "tr": 2.1,
            "partes": [
                {"id": "vip", "tr": 1.5, "ate": 1797118357218},
                {"id": "evento", "tr": 1.4, "ate": None},
            ],
        }
    )
    assert [x.mult for x in b] == [1.5, 1.4] and b[0].until.year == 2026 and b[1].until is None
    ev = {"farmPct": 5, "terminaEm": int((NOW + timedelta(hours=1)).timestamp() * 1000)}
    assert farm_pct_from_event(ev, NOW) == 5
    assert farm_pct_from_event(ev, NOW + timedelta(hours=2)) == 0
    assert farm_pct_from_event(None, NOW) == 0


def test_evolve_wire():
    assert PokemonEvolve(pokemon_id=7, target_id=2).to_wire() == {
        "t": "pokemon.evoluir",
        "pokemonId": 7,
        "alvoId": 2,
    }


class _Species:
    raw = RAW


class _Store(MemoryStore):
    async def stone_items(self) -> dict[int, str]:
        return {76: "Leaf Stone", 70023: "Grass Shiny Stone"}


def _ctx(level: int, items: dict[str, int], sent: list[dict[str, Any]]) -> PluginContext:
    async def send(payload: dict[str, Any]) -> None:
        sent.append(payload)

    async def record(_t: str, _d: dict[str, Any]) -> None:
        return None

    state = AccountStateView(level=level, items=items)
    state.active_pokemon = {"id": 7, "speciesId": 1, "level": level}
    return PluginContext(
        account_id=uuid4(),
        nick="farm1",
        config=None,
        bus=EventBus(),
        actions=ActionGateway(
            "acc",
            ActionMode.ENABLED,
            send=send,
            record=record,
            limiter=RateLimiter(clock=lambda: NOW.timestamp()),
        ),
        state=state,
        store=_Store(),
        settings=None,
        log=logging.getLogger("t"),
        species=_Species(),
    )


async def test_evolves_when_level_and_stone_are_there_once():
    sent: list[dict[str, Any]] = []
    p = Progress(_ctx(12, {"76": 1}, sent), source="gems", now=lambda: NOW)
    await p.maybe_evolve()
    await p.maybe_evolve()  # não repete antes de evolve_retry_min
    assert sent == [{"t": "pokemon.evoluir", "pokemonId": 7, "alvoId": 2}]


async def test_does_not_evolve_without_stone_or_level():
    sent: list[dict[str, Any]] = []
    await Progress(_ctx(12, {}, sent), source="gems", now=lambda: NOW).maybe_evolve()
    await Progress(_ctx(11, {"76": 1}, sent), source="gems", now=lambda: NOW).maybe_evolve()
    assert sent == []


async def test_shiny_needs_the_shiny_stone_of_its_type():
    # 04/12: o Phanpy shiny tentava evoluir com Earth Stone a cada 10 min e falhava
    sent: list[dict[str, Any]] = []
    ctx = _ctx(12, {"76": 1}, sent)
    ctx.state.active_pokemon["shiny"] = True
    p = Progress(ctx, source="gems", now=lambda: NOW)
    await p.maybe_evolve()
    assert sent == []  # a Leaf Stone comum não serve
    assert await p.missing_stone() is None  # e não sai buscando: a Shiny Stone não cai em hunt
    ctx.state.items = {"70023": 1}
    await p.maybe_evolve()
    assert sent == [{"t": "pokemon.evoluir", "pokemonId": 7, "alvoId": 2}]


def test_plan_for_a_shiny_waits_for_the_shiny_stone():
    acc = _account(stones={"Leaf Stone": 1})
    acc.active["shiny"] = True
    assert plan_to(20, acc, HUNTS, RAW, RULES, NOW, n_kills=30).evolutions == []
    acc = _account(stones={"Grass Shiny Stone": 1})
    acc.active["shiny"] = True
    plan = plan_to(20, acc, HUNTS, RAW, RULES, NOW, n_kills=30)
    assert [e["stone"] for e in plan.evolutions] == ["Grass Shiny Stone"]


async def test_plan_waits_for_data_without_burning_the_interval():
    sent: list[dict[str, Any]] = []
    ctx = _ctx(12, {}, sent)
    ctx.state.active_pokemon = None
    p = Progress(ctx, source="gems", now=lambda: NOW)
    p.maybe_plan("start")
    await p.task
    assert p.last_plan_at is None  # sem o ativo: não conta como plano feito


async def test_evolution_is_confirmed_or_reported_failed():
    sent: list[dict[str, Any]] = []
    clock = [NOW]
    ctx = _ctx(12, {"76": 1}, sent)
    notes: list[tuple[str, dict[str, Any]]] = []

    async def note(t: str, d: dict[str, Any]) -> None:
        notes.append((t, d))

    ctx.actions.note = note  # type: ignore[method-assign]
    p = Progress(ctx, source="gems", now=lambda: clock[0])
    await p.maybe_evolve()
    assert p.evolving is not None
    ctx.state.active_pokemon = {"id": 7, "speciesId": 2, "level": 12}  # o jogo trocou a espécie
    await p.check_evolution()
    assert ("progress.evolved", {"pokemon_id": 7, "from": 1, "to": 2, "level": 12}) in notes
    # um pedido que não muda nada em 2 min vira falha
    ctx.state.active_pokemon = {"id": 8, "speciesId": 1, "level": 12}
    p.evolving = (8, 1, 2, NOW)
    clock[0] = NOW + timedelta(minutes=3)
    await p.check_evolution()
    assert notes[-1][0] == "progress.evolve_failed" and notes[-1][1]["species_now"] == 1


def test_plan_switch_overhead_and_potion_in_phases():
    plan = plan_to(20, _account(stones={"Leaf Stone": 1}), HUNTS, RAW, RULES, NOW, n_kills=30)
    assert all(p.potion_id == 200 for p in plan.phases)  # HP baixo: Small Potion


def test_xp_first_spends_gold_while_it_lasts():
    # só a hunt de fogo (desvantagem, gasta mais em poção do que rende): o foco é XP,
    # então vale enquanto o saldo aguenta; sem saldo informado, só hunts que se pagam
    fire = [HuntRef("fire10", 10, 4)]
    acc = _account(level=10)
    acc.gold = 10_000_000
    rich = plan_to(12, acc, fire, RAW, RULES, NOW, n_kills=30)
    assert rich.stuck_at is None and rich.phases[0].net_gold_per_hour < 0
    assert rich.phases[-1].gold_end < 10_000_000
    acc.gold = 5_000  # na reserva: não dá para gastar
    assert plan_to(12, acc, fire, RAW, RULES, NOW, n_kills=30).stuck_at == 10


# --- busca da pedra (docs/design/foco-xp-pedra.md) ---------------------------------

RAW_GRASS = {**RAW, 43: _raw(43, "GRASS", (45, 50, 55, 75, 65, 30))}  # Oddish: dropa Leaf Stone


def test_plan_farms_the_missing_stone_then_evolves():
    hunts = [*HUNTS, HuntRef("grass1", 1, 43)]
    plan = plan_to(20, _account(level=10), hunts, RAW_GRASS, RULES, NOW, n_kills=30)
    assert plan.stuck_at is None
    (ev,) = plan.evolutions
    assert ev["stone"] == "Leaf Stone" and ev["level"] >= 12 and ev["farm_hours"] > 0
    farm = [p for p in plan.phases if p.stone == "Leaf Stone"]
    assert farm and {p.hunt for p in farm} == {"grass1"}
    # depois da pedra, volta para a hunt de XP
    assert plan.phases[-1].hunt != "grass1" and plan.phases[-1].species_id == 2


def test_plan_starts_the_search_before_the_level_with_lead():
    hunts = [*HUNTS, HuntRef("grass1", 1, 43)]
    acc = _account(level=8)
    acc.stone_lead = 3  # busca a partir do 9
    plan = plan_to(20, acc, hunts, RAW_GRASS, RULES, NOW, n_kills=30)
    first_farm = next(p for p in plan.phases if p.stone)
    assert first_farm.from_level == 9
    assert plan.evolutions[0]["level"] == 12  # a pedra já estava na bolsa no 12


def test_plan_without_a_stone_hunt_keeps_the_xp_route():
    plan = plan_to(20, _account(level=10), HUNTS, RAW, RULES, NOW, n_kills=30)
    assert plan.evolutions == [] and all(p.stone is None for p in plan.phases)


async def test_missing_stone():
    sent: list[dict[str, Any]] = []
    assert await Progress(_ctx(12, {}, sent), source="g", now=lambda: NOW).missing_stone() == (
        "Leaf Stone",
        12,
    )
    assert (
        await Progress(_ctx(12, {"76": 1}, sent), source="g", now=lambda: NOW).missing_stone()
        is None
    )
    assert await Progress(_ctx(10, {}, sent), source="g", now=lambda: NOW).missing_stone() is None
    assert await Progress(_ctx(10, {}, sent), source="g", now=lambda: NOW).missing_stone(2) == (
        "Leaf Stone",
        12,
    )


# --- plugin evolve: evolução em qualquer foco -----------------------------------------


async def test_evolve_plugin_works_without_the_xp_focus():
    from pokeidle_farm.events import Event
    from pokeidle_farm.plugins.evolve import EvolveConfig, EvolvePlugin

    sent: list[dict[str, Any]] = []
    ctx = _ctx(12, {"76": 1}, sent)
    ctx.config = EvolveConfig()
    plugin = EvolvePlugin()
    plugin.now = lambda: NOW
    await plugin.start(ctx)
    ev = Event(account_id=uuid4(), session_id=uuid4(), type="kill", data={})
    await plugin.on_event(ev)
    await plugin.on_event(ev)
    assert sent == [{"t": "pokemon.evoluir", "pokemonId": 7, "alvoId": 2}]


async def test_evolve_plugin_waits_for_species_and_can_be_off():
    from pokeidle_farm.events import Event
    from pokeidle_farm.plugins.evolve import EvolveConfig, EvolvePlugin

    ev = Event(account_id=uuid4(), session_id=uuid4(), type="state.patch", data={})
    sent: list[dict[str, Any]] = []
    ctx = _ctx(12, {"76": 1}, sent)
    ctx.config = EvolveConfig(active=False)
    off = EvolvePlugin()
    await off.start(ctx)
    await off.on_event(ev)
    ctx2 = _ctx(12, {"76": 1}, sent)
    ctx2.config = EvolveConfig()
    ctx2.species = None  # a Pokedex ainda não carregou
    early = EvolvePlugin()
    await early.start(ctx2)
    await early.on_event(ev)
    assert sent == []


async def test_no_plan_when_the_trainer_is_past_the_goal():
    """20/11: a conta nível 439 com marco 150 gravava um progress.plan vazio a cada reinício."""
    sent: list[dict[str, Any]] = []
    ctx = _ctx(439, {}, sent)
    notes: list[str] = []

    async def note(t: str, _d: dict[str, Any]) -> None:
        notes.append(t)

    ctx.actions.note = note  # type: ignore[method-assign]
    p = Progress(ctx, source="gems", now=lambda: NOW, goal=150)
    p.maybe_plan("start")
    await p.task
    assert notes == [] and p.last_plan_at is None
