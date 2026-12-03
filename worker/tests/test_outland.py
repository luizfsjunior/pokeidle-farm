"""Estimativa de gemas na Outland (docs/design/outland-potencial.md)."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest

from pokeidle_farm.actions import ActionGateway, ActionMode, RateLimiter
from pokeidle_farm.bus import EventBus
from pokeidle_farm.outland_model import (
    COMMISSION,
    FRAGMENT_CHANCE,
    TOKEN_CHANCE,
    final_form,
    item_value,
    outland_options,
    tier_mult_at,
)
from pokeidle_farm.plugins.base import AccountStateView, PluginContext
from pokeidle_farm.plugins.market_prices import compute_outland
from pokeidle_farm.store.memory import MemoryStore

from .test_progression import NOW, RAW, RULES, STATS

PROFILE = {
    "speciesId": 1,
    "level": 30,
    "ivs": {s: 27 for s in STATS},
    "quality": 1.6,
    "potencia": 1,
}
PRICES = {
    "Key Fragment": 222.0,
    "Shiny Stone Fragment": 89.0,
    "Bicycle Fragment": 178.0,
    "Bronze Boss Token": 3.0,
}
HUNTS = [("out_water", "Goldeen", 150, 116), ("out_fire", "Vulpix", 150, 4)]


def test_final_form_evolves_up_to_the_level():
    assert final_form(PROFILE, RAW, 150)["speciesId"] == 2
    assert final_form(PROFILE, RAW, 11)["speciesId"] == 1  # evolui no 12
    assert final_form(PROFILE, RAW, 150)["level"] == 150


def test_item_value_per_kill():
    gems, items = item_value(PRICES, 1.0)
    frag = FRAGMENT_CHANCE * (222 + 89 + 178)
    assert gems == pytest.approx((frag + TOKEN_CHANCE * 3) * (1 - COMMISSION))
    assert items == pytest.approx(3 * FRAGMENT_CHANCE + TOKEN_CHANCE)
    top, _ = item_value(PRICES, 2.0)  # o tier multiplica todos os raros, inclusive o token
    assert top == pytest.approx(2 * gems)
    assert item_value({}, 1.0)[0] == 0  # sem preço não conta


TIERS = {
    "outlandTiers": [
        {"mult": 1, "nivel": 150, "rotulo": "Outland 1"},
        {"mult": 1.1, "nivel": 500, "rotulo": "Outland 2"},
        {"mult": 2, "nivel": 2250, "rotulo": "Outland 9"},
    ]
}


def test_tier_mult_by_trainer_level():
    assert tier_mult_at(TIERS, 150) == (1.0, "Outland 1")
    assert tier_mult_at(TIERS, 499) == (1.0, "Outland 1")
    assert tier_mult_at(TIERS, 600) == (1.1, "Outland 2")
    assert tier_mult_at(TIERS, 99999) == (2.0, "Outland 9")
    assert tier_mult_at({}, 600) == (1.0, None)
    assert tier_mult_at(TIERS, None) == (1.0, None)


def test_outland_options_rank_by_gems():
    proj, opts = outland_options(HUNTS, PROFILE, RAW, RULES, PRICES, n_kills=20)
    assert proj["speciesId"] == 2 and opts
    assert opts[0].slug == "out_water"  # Grama contra Água: mais abates por hora
    o = opts[0]
    assert o.gems_per_hour == pytest.approx(o.kills_per_hour * item_value(PRICES, 1.0)[0])
    assert o.gems_per_hour_top == pytest.approx(o.gems_per_hour)  # sem tiers nas regras: ×1


async def test_compute_outland_uses_real_sale_medians():
    store = MemoryStore()
    store.reference = {
        "Key Fragment": {"median": 222.0},
        "shiny stone fragment": {"median": 89.0},  # o nome casa sem diferenciar maiúsculas
        "Water Stone": {"median": 2.0},
    }
    hunts = {
        "out_water": SimpleNamespace(
            slug="out_water",
            name=None,
            species_name="Goldeen",
            level=150,
            species_id=116,
            area="outland",
        ),
        "kanto_water": SimpleNamespace(
            slug="kanto_water",
            name=None,
            species_name="Goldeen",
            level=10,
            species_id=116,
            area="kanto",
        ),
    }
    state = AccountStateView(level=40)
    state.active_pokemon = PROFILE

    async def send(_p):
        return None

    async def record(_t, _d):
        return None

    ctx = PluginContext(
        account_id=uuid4(),
        nick="farm1",
        config=None,
        bus=EventBus(),
        actions=ActionGateway(
            "a",
            ActionMode.ENABLED,
            send=send,
            record=record,
            limiter=RateLimiter(clock=lambda: NOW.timestamp()),
        ),
        state=state,
        store=store,
        settings=None,
        log=logging.getLogger("t"),
        catalog=SimpleNamespace(hunts=hunts, rules=RULES),
        species=SimpleNamespace(raw=RAW),
    )
    pot = await compute_outland(ctx, NOW)
    assert pot["hunts"] == 1 and [o["slug"] for o in pot["options"]] == ["out_water"]
    assert pot["prices"]["Key Fragment"]["gems"] == 222.0
    assert pot["prices"]["Shiny Stone Fragment"]["gems"] == 89.0
    assert pot["prices"]["Bicycle Fragment"]["gems"] is None
    assert pot["active_species_id"] == 2 and pot["top_tier_mult"] == 1.0
    # etiquetas (epicoE): o tier entra; o dia sazonal e os boosts do momento não entram na estimativa
    tags = {t["id"]: t for t in pot["bonuses"]}
    assert tags["tier"]["status"] == "counted"
    assert all(t["status"] != "counted" for k, t in tags.items() if k != "tier")


def test_potential_tags_drop_what_is_temporary():
    from pokeidle_farm.plugins.market_prices import potential_tags

    tags = potential_tags(
        [
            {"id": "season", "status": "counted", "note": "x"},
            {"id": "shield", "status": "counted", "note": "x"},
            {"id": "boost:loot", "status": "counted", "note": "x"},
            {"id": "boost:captura", "status": "missing", "note": "o plano ainda não usa"},
            {"id": "tier", "status": "counted", "note": "x"},
        ]
    )
    assert [t["status"] for t in tags] == ["na", "na", "na", "missing", "counted"]


def test_active_above_150_is_simulated_at_its_own_level():
    """Quem já passou do 150 luta na Outland com o nível que tem (antes a estimativa usava o 150)."""
    from pokeidle_farm.outland_model import outland_options

    hunts = [("out_water", "Goldeen", 150, 116)]
    prices = {"Key Fragment": 200.0}
    low, lo = outland_options(hunts, PROFILE, RAW, RULES, prices, n_kills=20)
    high, hi = outland_options(hunts, {**PROFILE, "level": 400}, RAW, RULES, prices, n_kills=20)
    assert low["level"] == 150 and high["level"] == 400
    assert hi[0].kills_per_hour > lo[0].kills_per_hour
