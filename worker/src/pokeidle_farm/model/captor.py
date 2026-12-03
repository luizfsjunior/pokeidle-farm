"""Melhor captor (épico E3; docs/design/melhor-captor.md).

Para capturar, o selvagem precisa cair (a bola vai no corpo): quem derruba mais rápido tenta mais vezes por
hora. Para cada pokémon da conta, simula a hunt da espécie escolhida com o simulador de combate (camada 1)
e mede o tempo médio de luta por selvagem, os abates/h com o ritmo das ondas e o dano sofrido por hora.
O golpe de maior dano contra o selvagem diz de onde vem a vantagem.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from .combat import (
    Attacker,
    Fighter,
    Rules,
    SpeciesData,
    combat_hp,
    effectiveness,
    random_wild,
    simulate_hunt,
)
from .predict import fighter_from_profile

SLOW_FIGHT_S = 60.0  # luta mais longa que isso: o pokémon é medido com poucas lutas
SLOW_SAMPLES = 5


@dataclass(frozen=True)
class CaptorResult:
    pokemon_id: Any
    species_id: int
    name: str | None
    level: int
    shiny: bool
    slot: int | None
    fight_s: float  # tempo médio de luta por selvagem (sem a caminhada)
    kills_per_hour: float
    damage_per_hour: float  # HP que o pokémon perde por hora
    hp: float  # HP de combate dele (para comparar com o dano/h)
    best_move: str | None
    best_type: str | None
    best_eff: float  # efetividade do golpe de mais dano contra o selvagem


def fight_seconds(
    fighter: Fighter, wild: SpeciesData, level: int, rules: Rules, n: int = 40, seed: int = 7
) -> float:
    """Tempo médio de luta (do primeiro golpe ao abate) contra `n` selvagens sorteados."""
    rng = random.Random(seed)
    att = Attacker(fighter, rules)
    t = total = 0.0
    for _ in range(n):
        w = random_wild(wild, level, rules, rng)
        end = att.kill(w, t)
        if end == float("inf"):
            return float("inf")
        total += end - t
        t = end + 2.0  # a caminhada até o próximo (as recargas continuam)
    return total / n


def _best_move(
    fighter: Fighter, wild: SpeciesData, rules: Rules
) -> tuple[str | None, str | None, float]:
    best: tuple[float, str | None, str | None, float] = (0.0, None, None, 0.0)
    for m in fighter.species.moves:
        if m.learn_level > fighter.level:
            continue
        eff = effectiveness(m.type, wild.types, rules.table, rules.amplification)
        stab = 1.5 if m.type in fighter.species.types else 1.0
        score = m.power * eff * stab
        if score > best[0]:
            best = (score, m.name, m.type, eff)
    return best[1], best[2], best[3]


def rank_captors(
    profiles: list[dict[str, Any]],
    wild_id: int,
    hunt_level: int,
    raw_species: dict[int, dict[str, Any]],
    rules_raw: dict[str, Any],
    rules: Rules,
    *,
    limit: int = 30,
    n: int = 40,
) -> list[CaptorResult]:
    """Os pokémon da conta do mais rápido para o mais lento contra a espécie `wild_id` no nível da hunt.

    Só os `limit` de nível mais alto entram (simular a coleção inteira demoraria); repetidos de mesma
    espécie, nível e qualidade contam uma vez."""
    wild = SpeciesData.from_raw(raw_species[wild_id])
    seen: set[tuple[Any, ...]] = set()
    cands = sorted(
        (p for p in profiles if isinstance(p.get("level"), int)),
        key=lambda p: (p.get("slot") is None, -int(p["level"])),
    )
    out: list[CaptorResult] = []
    for p in cands:
        if len(seen) >= limit:
            break
        key = (
            p.get("speciesId"),
            p.get("level"),
            p.get("quality"),
            p.get("potencia"),
            p.get("shiny"),
        )
        if key in seen:
            continue
        f = fighter_from_profile(p, raw_species, rules_raw)
        if f is None:
            continue
        seen.add(key)
        # quem leva mais de SLOW_FIGHT_S para derrubar um selvagem não serve para capturar: poucas
        # lutas bastam para medir, e cada uma dessas tem milhares de batidas (era o que fazia o
        # simulado levar quase 1 min na hunt nível 500)
        probe = fight_seconds(f, wild, hunt_level, rules, n=1)
        k = n if probe <= SLOW_FIGHT_S else min(n, SLOW_SAMPLES)
        secs = probe if k == 1 else fight_seconds(f, wild, hunt_level, rules, n=k)
        sim = simulate_hunt(f, wild, hunt_level, rules, n_kills=k)
        move, mtype, eff = _best_move(f, wild, rules)
        out.append(
            CaptorResult(
                pokemon_id=p.get("id"),
                species_id=f.species.id,
                name=f.species.name,
                level=f.level,
                shiny=bool(p.get("shiny")),
                slot=p.get("slot") if isinstance(p.get("slot"), int) else None,
                fight_s=secs,
                kills_per_hour=sim.kills_per_hour,
                damage_per_hour=sim.damage_per_hour,
                hp=combat_hp(f.stats()["hp"]),
                best_move=move,
                best_type=mtype,
                best_eff=eff,
            )
        )
    out.sort(key=lambda r: (r.fight_s, -r.level))
    return out


def captor_dict(r: CaptorResult) -> dict[str, Any]:
    return {
        "pokemon_id": r.pokemon_id,
        "species_id": r.species_id,
        "name": r.name,
        "level": r.level,
        "shiny": r.shiny,
        "slot": r.slot,
        "fight_s": None if r.fight_s == float("inf") else round(r.fight_s, 2),
        "kills_per_hour": round(r.kills_per_hour, 1),
        "damage_per_hour": round(r.damage_per_hour),
        "hp": round(r.hp),
        "best_move": r.best_move,
        "best_type": r.best_type,
        "best_eff": round(r.best_eff, 2),
    }
