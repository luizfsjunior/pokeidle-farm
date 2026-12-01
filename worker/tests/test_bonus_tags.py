"""Etiquetas de bônus do plano (docs/design/etiquetas-de-bonus.md)."""

from datetime import UTC, datetime

import pytest

from pokeidle_farm.bonus_tags import bonus_tags, loot_mult, trainer_xp_mult, xp_parts

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
MS = NOW.timestamp() * 1000
VIP = {"id": "vip", "tr": 1.5, "pk": 1.5, "ate": MS + 3_600_000}


def test_xp_parts_drop_expired_and_keep_the_rest_as_others():
    old = {"id": "boostXp", "tr": 1.5, "pk": 1, "ate": MS - 1}
    # total 1,5 × 1,5 × 1,1: o 1,1 não tem parte (vira "outros")
    b = {"tr": 1.5 * 1.5 * 1.1, "pk": 1.5 * 1.1, "partes": [VIP, old]}
    parts = {p["id"]: p for p in xp_parts(b, NOW)}
    assert set(parts) == {"vip", "outros"}
    assert parts["outros"]["tr"] == pytest.approx(1.1)
    assert trainer_xp_mult(b, NOW) == pytest.approx(1.5 * 1.1)
    assert trainer_xp_mult(None, NOW) is None
    assert trainer_xp_mult({"tr": 1, "pk": 1, "partes": []}, NOW) == 1.0


def test_loot_boost_multiplier():
    rules = {"tiposBoost": [{"chave": "loot", "mult": 2}, {"chave": "xp", "mult": 1.5}]}
    on = {"boosts": {"loot": MS + 60_000}}
    assert loot_mult(on, rules, NOW) == 2.0
    assert loot_mult({"boosts": {"loot": MS - 1}}, rules, NOW) == 1.0  # acabou
    assert loot_mult(None, rules, NOW) == 1.0
    assert loot_mult(on, {}, NOW) is None  # ativo, multiplicador desconhecido


def _tags(**kw):
    base = dict(
        objective="xp", xp_bonus=None, shop=None, rules=None, season=None, shield=False, now=NOW
    )
    return {t["id"]: t for t in bonus_tags(**{**base, **kw})}


def test_xp_plan_counts_xp_bonuses_and_not_loot():
    shop = {"boosts": {"loot": MS + 60_000}, "medianaServidor": 1160}
    rules = {"tiposBoost": [{"chave": "loot", "mult": 2, "nome": "Loot Boost"}]}
    b = {"tr": 1.5, "pk": 1.5, "partes": [VIP]}
    t = _tags(xp_bonus=b, shop=shop, rules=rules, season="FIRE", shield=True)
    assert t["vip"]["status"] == "counted" and t["vip"]["effect"] == "+50% XP"
    assert t["vip"]["until"] is not None
    assert t["boost:loot"]["status"] == "na"
    assert t["season"]["status"] == "counted"
    assert t["shield"]["status"] == "counted" and "1160" in t["shield"]["note"]


def test_outland_plan_counts_loot_and_tier_not_xp():
    shop = {"boosts": {"loot": MS + 60_000}}
    b = {"tr": 1.5, "pk": 1.5, "partes": [VIP]}
    t = _tags(objective="outland", xp_bonus=b, shop=shop, rules={}, tier_mult=1.1)
    assert t["vip"]["status"] == "na"
    assert t["boost:loot"]["status"] == "missing"  # sem tiposBoost
    assert t["tier"]["status"] == "counted" and t["tier"]["effect"] == "×1,1"
    t = _tags(objective="outland", shop=shop, rules={"tiposBoost": [{"chave": "loot", "mult": 2}]})
    assert t["boost:loot"]["status"] == "counted" and t["boost:loot"]["effect"] == "×2"


def test_shield_without_season_changes_nothing():
    t = _tags(shield=True, shop={"medianaServidor": 1160})
    assert t["shield"]["status"] == "na"
