"""Etiquetas de bônus do plano (épico E; docs/design/etiquetas-de-bonus.md).

O jogo manda os bônus de XP prontos em `estado.bonusXp` ({tr, pk, partes: [{id, tr, pk, ate}]}): VIP,
XP Boost do treinador e do pokémon, banco da guild, Twitch/Kick, Boost dos Atrasados, Sacrifício, guild
(ranking + Boss Raid), evento, raid... O `tr` do total pode trazer um resto sem parte ("outros"), como o
`bonusXpAgora` do app.js. Os boosts da Loja que não são de XP (Loot Boost...) ficam em
`estado.loja.boosts` ({chave: até quando, em ms}), e o multiplicador de cada um vem no `welcome`
(`tiposBoost`: [{chave, mult, nome...}]).

Cada etiqueta diz se o número do plano contou o bônus (`counted`), não contou (`missing`) ou se ele não
muda aquele plano (`na`): um bônus de XP não muda as gemas da Outland, o Loot Boost não muda o XP.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

# nomes das fontes de XP (FONTES_BONUS_XP do app.js; os ids que o servidor manda em `partes`)
XP_SOURCE_NAMES = {
    "vip": "VIP",
    "boostXp": "XP Boost do treinador",
    "boostPokexp": "XP Boost do pokémon",
    "guildBoost": "Banco da guild",
    "twitch": "Twitch",
    "kick": "Kick",
    "atrasados": "Boost dos Atrasados",
    "sacrificio": "Sacrifício",
    "sacrificioShiny": "Sacrifício shiny",
    "guild": "Guild (ranking e Boss Raid)",
    "evento": "Evento",
    "raid": "Raid",
    "outros": "Outros bônus de XP",
}

Tag = dict[str, Any]


def _ms(now: datetime) -> float:
    return now.timestamp() * 1000


def _iso(ms: Any) -> str | None:
    return (
        datetime.fromtimestamp(ms / 1000, UTC).isoformat()
        if isinstance(ms, int | float) and ms > 0
        else None
    )


def _num(x: Any, default: float = 1.0) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return v if v > 0 else default


def xp_parts(xp_bonus: dict[str, Any] | None, now: datetime) -> list[dict[str, Any]] | None:
    """As partes de XP valendo agora, mais o resto sem parte ("outros"); None sem `bonusXp`.

    Igual ao `bonusXpAgora` do app.js: tira as partes vencidas e põe o resto (total ÷ produto de todas
    as partes) como "outros" quando ele não é 1."""
    if not isinstance(xp_bonus, dict) or not isinstance(xp_bonus.get("partes"), list):
        return None
    raw = [p for p in xp_bonus["partes"] if isinstance(p, dict)]
    out = [p for p in raw if not (_num(p.get("ate"), 0) > 0) or _num(p.get("ate"), 0) > _ms(now)]
    for key in ("tr", "pk"):
        prod = 1.0
        for p in raw:
            prod *= _num(p.get(key))
        rest = _num(xp_bonus.get(key)) / prod
        if abs(rest - 1) >= 1e-4:
            other = next((p for p in out if p.get("id") == "outros"), None)
            if other is None:
                other = {"id": "outros", "tr": 1.0, "pk": 1.0}
                out.append(other)
            other[key] = rest
    return out


def trainer_xp_mult(xp_bonus: dict[str, Any] | None, now: datetime) -> float | None:
    """O multiplicador do XP do treinador agora (produto dos `tr` valendo); None sem `bonusXp`."""
    parts = xp_parts(xp_bonus, now)
    if parts is None:
        return None
    m = 1.0
    for p in parts:
        m *= _num(p.get("tr"))
    return m


def active_boosts(shop: dict[str, Any] | None, now: datetime) -> dict[str, float]:
    """Os boosts da Loja valendo agora: chave -> até quando (ms)."""
    boosts = (shop or {}).get("boosts")
    if not isinstance(boosts, dict):
        return {}
    return {
        str(k): float(v) for k, v in boosts.items() if isinstance(v, int | float) and v > _ms(now)
    }


def boost_type(rules: dict[str, Any] | None, key: str) -> dict[str, Any] | None:
    for t in (rules or {}).get("tiposBoost") or []:
        if isinstance(t, dict) and t.get("chave") == key:
            return t
    return None


def loot_key(shop: dict[str, Any] | None, rules: dict[str, Any] | None) -> str | None:
    """A chave do Loot Boost (a primeira com "loot" no nome, nos boosts ou nos tipos do welcome)."""
    keys = list(((shop or {}).get("boosts") or {}).keys()) + [
        str(t.get("chave")) for t in (rules or {}).get("tiposBoost") or [] if isinstance(t, dict)
    ]
    return next((k for k in keys if "loot" in k.lower()), None)


def loot_mult(
    shop: dict[str, Any] | None, rules: dict[str, Any] | None, now: datetime
) -> float | None:
    """O multiplicador do Loot Boost valendo agora: 1,0 sem boost; None com boost de multiplicador
    desconhecido (o `tiposBoost` do welcome não trouxe)."""
    key = loot_key(shop, rules)
    if key is None or key not in active_boosts(shop, now):
        return 1.0
    t = boost_type(rules, key)
    mult = t.get("mult") if t else None
    return float(mult) if isinstance(mult, int | float) and mult > 0 else None


def _pct(m: float) -> str:
    v = (m - 1) * 100
    txt = f"{v:.1f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"+{txt}%" if v >= 0 else f"{txt}%"


def _xp_effect(p: dict[str, Any]) -> str:
    tr, pk = _num(p.get("tr")), _num(p.get("pk"))
    if abs(tr - pk) < 1e-9:
        return f"{_pct(tr)} XP"
    if abs(pk - 1) < 1e-9:
        return f"{_pct(tr)} XP do treinador"
    if abs(tr - 1) < 1e-9:
        return f"{_pct(pk)} XP do pokémon"
    return f"{_pct(tr)} treinador / {_pct(pk)} pokémon"


def bonus_tags(
    *,
    objective: str,
    xp_bonus: dict[str, Any] | None,
    shop: dict[str, Any] | None,
    rules: dict[str, Any] | None,
    season: str | None,
    shield: bool,
    now: datetime,
    tier_mult: float | None = None,
) -> list[Tag]:
    """As etiquetas do plano `objective` ("xp" ou "outland"), na ordem em que aparecem no card."""
    tags: list[Tag] = []
    xp = objective == "xp"

    for p in xp_parts(xp_bonus, now) or []:
        pid = str(p.get("id") or "outros")
        tr = _num(p.get("tr"))
        alvo = p.get("alvo")
        if not xp:
            status, note = "na", "não muda as gemas da Outland"
        elif abs(tr - 1) < 1e-9:
            status, note = "na", "só o XP do pokémon: o plano segue o XP do treinador"
        else:
            status, note = "counted", "no XP por abate de todas as hunts"
        if pid == "atrasados" and isinstance(alvo, int | float):
            note += f" (vale até o nível {int(alvo)})"
        tags.append(
            {
                "id": pid,
                "label": XP_SOURCE_NAMES.get(pid, pid),
                "effect": _xp_effect(p),
                "until": _iso(p.get("ate")),
                "status": status,
                "note": note,
            }
        )

    boosts = active_boosts(shop, now)
    lkey = loot_key(shop, rules)
    for key, until in sorted(boosts.items()):
        if key in ("xp", "pokexp"):  # já vêm em bonusXp (boostXp / boostPokexp)
            continue
        t = boost_type(rules, key) or {}
        mult = t.get("mult") if isinstance(t.get("mult"), int | float) else None
        name = t.get("nome") if isinstance(t.get("nome"), str) else None
        is_loot = key == lkey
        label = name or ("Loot Boost" if is_loot else f"Boost {key}")
        effect = f"×{mult:g}".replace(".", ",") if mult else None
        if is_loot and not xp:
            status = "counted" if mult else "missing"
            note = (
                "nos drops raros da Outland"
                if mult
                else "multiplicador desconhecido: o welcome não trouxe o tiposBoost"
            )
        elif is_loot:
            status, note = "na", "não muda o XP (só os drops e o ouro extra)"
        else:
            status, note = "missing", "o plano ainda não usa este boost"
        tags.append(
            {
                "id": f"boost:{key}",
                "label": label,
                "effect": effect,
                "until": _iso(until),
                "status": status,
                "note": note,
            }
        )

    if season:
        tags.append(
            {
                "id": "season",
                "label": f"Dia sazonal ({season.title()})",
                "effect": "×2 para quem é do tipo",
                "until": None,
                "status": "counted",
                "note": "no ritmo de abates pelo simulador de combate",
            }
        )
    alvo = (shop or {}).get("medianaServidor")
    if shield:
        tags.append(
            {
                "id": "shield",
                "label": "Shield do Novato",
                "effect": "o selvagem do tipo do dia não fica mais forte",
                "until": None,
                "status": "counted" if season else "na",
                "note": (
                    f"abaixo do nível {int(alvo)}"
                    if isinstance(alvo, int | float)
                    else "abaixo da mediana"
                )
                + ("" if season else "; sem dia sazonal agora, não muda nada"),
            }
        )
    if not xp and tier_mult is not None:
        tags.append(
            {
                "id": "tier",
                "label": "Tier da Outland",
                "effect": f"×{tier_mult:g}".replace(".", ","),
                "until": None,
                "status": "counted",
                "note": "nos cinco drops raros",
            }
        )
    return tags
