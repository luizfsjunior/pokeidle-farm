"""Melhor captor (docs/design/melhor-captor.md)."""

from pokeidle_farm.model.captor import captor_dict, rank_captors
from pokeidle_farm.model.combat import STATS, Rules

from .test_combat_model import RAW, TABLE, WELCOME_RULES, _raw

RAW2 = {
    **RAW,
    # um pokémon de Água com golpe de Água: super efetivo contra Fogo
    7: _raw(
        7,
        "WATER",
        None,
        (44, 48, 65, 50, 64, 43),
        [
            {
                "name": "Water Gun",
                "power": 56,
                "type": "WATER",
                "category": "SPECIAL",
                "cooldownMs": 19600,
                "learnLevel": 1,
            }
        ],
    ),
}
IVS = {s: 20 for s in STATS}


def _mon(pid, sid, level, slot=None):
    return {"id": pid, "speciesId": sid, "level": level, "ivs": IVS, "quality": 1.2, "slot": slot}


def test_type_advantage_wins_and_repeats_count_once():
    mons = [
        _mon(1, 1, 30, slot=0),  # Bulba: Planta contra Fogo, pouco efetivo
        _mon(2, 7, 30),  # Squirtle: Água contra Fogo
        _mon(3, 7, 30),  # repetido: conta uma vez
        {"id": 4, "speciesId": 999, "level": 50},  # fora da Pokédex: fica de fora
    ]
    rules = Rules(table=TABLE)
    out = rank_captors(mons, 4, 20, RAW2, WELCOME_RULES, rules, n=20)
    assert [r.pokemon_id for r in out] == [2, 1]
    best = captor_dict(out[0])
    assert best["best_move"] == "Water Gun" and best["best_eff"] > 1
    assert out[0].fight_s < out[1].fight_s
    assert out[1].slot == 0


def test_limit_keeps_team_first():
    mons = [_mon(i, 7, 10 + i) for i in range(1, 6)] + [_mon(99, 1, 5, slot=0)]
    out = rank_captors(mons, 4, 20, RAW2, WELCOME_RULES, Rules(table=TABLE), limit=2, n=10)
    assert {r.pokemon_id for r in out} == {99, 5}  # a equipe e o de nível mais alto
