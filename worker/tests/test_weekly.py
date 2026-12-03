"""Prey, raid Gigantamax e Sacrifício (docs/design/raids-oferenda-prey-sacrificio.md)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from pokeidle_farm.actions import ActionGateway, ActionMode, RateLimiter
from pokeidle_farm.bus import EventBus
from pokeidle_farm.events import Event
from pokeidle_farm.plugins.base import AccountStateView, PluginContext
from pokeidle_farm.plugins.prey import PreyConfig, PreyPlugin
from pokeidle_farm.plugins.raid import RaidConfig, RaidPlugin
from pokeidle_farm.plugins.sacrifice import SacrificeConfig, SacrificePlugin
from pokeidle_farm.store.memory import MemoryStore
from pokeidle_farm.weekly_model import (
    can_redeem,
    parse_card,
    pick_prey,
    prey_card,
    prey_kph_mult,
    raid_now,
    sacrifice_state,
    season_day,
)

# --- modelo ------------------------------------------------------------------------------


def _ms(dt: datetime) -> float:
    return dt.timestamp() * 1000


def test_season_day_turns_at_six_pm_brasilia():
    assert season_day(_ms(datetime(2026, 12, 3, 20, 59, tzinfo=UTC))) == "2026-12-03"
    assert season_day(_ms(datetime(2026, 12, 3, 21, 0, tzinfo=UTC))) == "2026-12-04"


def test_prey_card_only_counts_today():
    auto = {
        "prey": {
            "dia": "2026-12-03",
            "cartelas": [{"lista": [10, 25], "pk": 25, "bonus": "dano", "est": 3}],
        }
    }
    card = prey_card(auto, "2026-12-03")
    assert card is not None and card.options == (10, 25) and card.pick == 25
    assert prey_card(auto, "2026-12-04") is None
    assert prey_card({}, "2026-12-03") is None


def test_prey_kph_mult():
    assert prey_kph_mult(
        parse_card({"lista": [1], "pk": 1, "bonus": "dano", "est": 3})
    ) == pytest.approx(1.15)
    assert prey_kph_mult(
        parse_card({"lista": [1], "pk": 1, "bonus": "spawn", "est": 5})
    ) == pytest.approx(1.25)
    assert prey_kph_mult(parse_card({"lista": [1], "pk": 1, "bonus": "defesa", "est": 5})) == 1.0
    assert (
        prey_kph_mult(parse_card({"lista": [1], "bonus": "dano", "est": 5})) == 1.0
    )  # sem escolha


def test_pick_prey_takes_the_best_reachable_hunt():
    assert pick_prey((10, 25, 99), {10: 5000.0, 25: 9000.0}) == 25
    assert pick_prey((99, 98), {10: 5000.0}) is None


def test_raid_window():
    # quinta 03/12/2026: semana da raid de segunda 07/12
    ed = raid_now(datetime(2026, 12, 3, 12, tzinfo=UTC))
    assert ed.id == "gx-2026-12-07"
    assert ed.signup_from == datetime(2026, 12, 1, 15, tzinfo=UTC)  # terça 12:00 BRT
    assert ed.signup_until == datetime(2026, 12, 7, 19, tzinfo=UTC)  # segunda 16:00 BRT
    assert ed.number == 7
    # segunda depois das 16:00 BRT: fechou, mas ainda é a mesma edição até terça 12:00
    late = datetime(2026, 12, 7, 20, tzinfo=UTC)
    assert raid_now(late).id == "gx-2026-12-07" and not raid_now(late).signup_open(late)
    assert raid_now(datetime(2026, 12, 8, 15, 1, tzinfo=UTC)).id == "gx-2026-12-14"


def test_redeem_rule():
    now = 1_000_000_000_000
    assert not can_redeem(130, 0, now, 3)  # nível 2, quer 3
    assert can_redeem(260, 0, now, 3)
    assert can_redeem(1000, 0, now, 5)
    # o boost somado passaria de 30 dias
    assert not can_redeem(1000, now + 20 * 86_400_000, now, 5)
    assert sacrifice_state({"sacrificio": {"pts": 260, "ate": 5}}) == (260, 5)


# --- plugins -----------------------------------------------------------------------------

NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)  # dia sazonal 2026-12-03


class Rig:
    def __init__(self, plugin: Any, config: Any, state: AccountStateView) -> None:
        self.sent: list[dict[str, Any]] = []
        self.notes: list[tuple[str, dict[str, Any]]] = []
        self.t = 1000.0

        async def send(p: dict[str, Any]) -> None:
            self.sent.append(p)

        async def record(t: str, d: dict[str, Any]) -> None:
            self.notes.append((t, d))

        self.state = state
        self.plugin = plugin
        plugin.clock = lambda: self.t
        plugin.now = lambda: NOW
        self.store = MemoryStore()
        self.ctx = PluginContext(
            account_id=uuid4(),
            nick="farm1",
            config=config,
            bus=EventBus(),
            actions=ActionGateway(
                "acc",
                ActionMode.ENABLED,
                send=send,
                record=record,
                limiter=RateLimiter(clock=lambda: self.t),
            ),
            state=state,
            store=self.store,
            settings=None,
            log=logging.getLogger("t"),
            catalog=SimpleNamespace(rules={}),
        )

    async def event(
        self,
        type_: str = "state.patch",
        raw: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        await self.plugin.on_event(
            Event(
                account_id=uuid4(), session_id=uuid4(), type=type_, data=data or {}, raw=raw or {}
            )
        )

    def note(self, t: str) -> list[dict[str, Any]]:
        return [d for k, d in self.notes if k == t]


async def test_prey_rolls_then_picks_the_best_species():
    st = AccountStateView(automation={}, xp_by_species={10: 100.0, 25: 900.0})
    r = Rig(PreyPlugin(), PreyConfig(dry_run=False), st)
    await r.plugin.start(r.ctx)
    await r.event()
    assert r.sent == [
        {"t": "prey.roletar", "cartela": 0, "categoria": "tudo", "dia": "2026-12-03", "n": 0}
    ]
    r.t += 5
    await r.event(
        "battle.preyRoletou",
        raw={
            "k": "preyRoletou",
            "cartela": 0,
            "c": {"lista": [10, 25, 77], "bonus": "dano", "est": 2},
        },
    )
    assert r.sent[-1] == {"t": "prey.escolher", "cartela": 0, "dia": "2026-12-03", "pk": 25}
    # o estado confirma a escolha: nada mais é mandado
    st.automation = {
        "prey": {
            "dia": "2026-12-03",
            "cartelas": [{"lista": [10, 25, 77], "pk": 25, "bonus": "dano", "est": 2}],
        }
    }
    r.t += 120
    await r.event()
    assert len(r.sent) == 2 and r.note("prey.done")


async def test_prey_waits_for_the_xp_plan_and_skips_unreachable():
    auto = {
        "prey": {"dia": "2026-12-03", "cartelas": [{"lista": [10, 25], "bonus": "spawn", "est": 1}]}
    }
    st = AccountStateView(automation=auto)
    r = Rig(PreyPlugin(), PreyConfig(dry_run=False), st)
    await r.plugin.start(r.ctx)
    await r.event()
    assert r.sent == []  # sem o plano do foco XP ainda
    st.xp_by_species = {99: 1.0}
    r.t += 120
    await r.event()
    assert r.sent == [] and r.note("prey.no_pick")[0]["options"] == [10, 25]


async def test_prey_dry_run_only_notes():
    r = Rig(PreyPlugin(), PreyConfig(), AccountStateView(automation={}))
    await r.plugin.start(r.ctx)
    await r.event()
    r.t += 120
    await r.event()
    assert r.sent == [] and len(r.note("prey.would")) == 1


async def test_raid_asks_then_joins_with_a_token():
    st = AccountStateView(items={"70000": 1})
    r = Rig(RaidPlugin(), RaidConfig(dry_run=False), st)
    await r.plugin.start(r.ctx)
    await r.event()
    assert r.sent == [{"t": "raid.info"}]
    await r.event("raid.info", data={"edition": "gx-2026-12-07", "joined": False})
    assert r.sent[-1] == {"t": "raid.inscrever"}
    await r.event(
        "raid.info", data={"edition": "gx-2026-12-07", "joined": True, "action": "inscreveu"}
    )
    r.t += 10_000
    await r.event()
    assert len(r.sent) == 2 and r.note("raid.joined")


async def test_raid_without_token_does_nothing():
    r = Rig(RaidPlugin(), RaidConfig(dry_run=False), AccountStateView(items={"70000": 0}))
    await r.plugin.start(r.ctx)
    await r.event()
    assert r.sent == [] and r.note("raid.skipped")[0]["reason"] == "sem_token"


def _mon(pid: int, nota: float, level: int, **kw: Any) -> dict[str, Any]:
    return {"id": pid, "nome": f"P{pid}", "nota": nota, "level": level, "slot": None, **kw}


async def test_sacrifice_picks_only_unprotected_high_grades_below_market_level():
    st = AccountStateView(items={"70018": 3})
    plugin = SacrificePlugin()
    r = Rig(plugin, SacrificeConfig(dry_run=False), st)
    await plugin.start(r.ctx)
    plugin._task.cancel()
    mons = [
        _mon(1, 4.4, 20),  # entra
        _mon(2, 3.4, 20),  # nota baixa
        _mon(3, 4.0, 60),  # nível do Mercado: fica com o pokemon_seller
        _mon(4, 5.0, 20, shiny=True),  # shiny: nunca
        _mon(5, 4.0, 20, slot=0),  # equipe
        _mon(6, 4.0, 20),  # Coleção
        _mon(7, 4.0, 20),  # protegido no painel
        _mon(8, 4.0, 20, starter=True),
    ]
    await r.event(
        "state.snapshot",
        raw={
            "estado": {
                "pokemons": mons,
                "activeId": 99,
                "automation": {"pokemonTravado": [6], "sacrificio": {"pts": 120}},
            }
        },
    )
    r.store.protected = {r.ctx.account_id: {7}}
    await plugin.cycle()
    sac = [s for s in r.sent if s["t"] == "sacrificio.sacrificar"]
    assert sac == [{"t": "sacrificio.sacrificar", "pokemonIds": [1]}]
    assert {"t": "sacrificio.osso", "qtd": 3} in r.sent
    assert not any(s["t"] == "sacrificio.resgatar" for s in r.sent)  # 120 pontos: nível 1, quer 3
