"""Plugin pokemon_seller (épico B7, docs/design/seller-de-pokemon.md)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import uuid4

from pokeidle_farm.actions import ActionGateway, ActionMode, MarketCreatePokemon, RateLimiter
from pokeidle_farm.bus import EventBus
from pokeidle_farm.events import Event
from pokeidle_farm.plugins.base import AccountStateView, PluginContext
from pokeidle_farm.plugins.pokemon_seller import (
    PokemonSellerConfig,
    PokemonSellerPlugin,
    net_gems,
)
from pokeidle_farm.store.memory import MemoryStore


def mon(pid: int, **kw: Any) -> dict[str, Any]:
    base = {
        "id": pid,
        "nome": f"Mon{pid}",
        "level": 200,
        "nota": 4.0,
        "potencia": 4,
        "shiny": False,
    }
    return {**base, **kw}


def price(
    fair: float, quick: float | None = None, confidence: str = "ok", **kw: Any
) -> dict[str, Any]:
    return {
        "fair": fair,
        "quick": quick if quick is not None else fair * 0.8,
        "patient": fair * 1.3,
        "sales": 12,
        "confidence": confidence,
        **kw,
    }


class Rig:
    def __init__(
        self,
        mons: list[dict[str, Any]],
        prices: dict[int, dict[str, Any]],
        *,
        manual: set[int] | None = None,
        mine: list[dict[str, Any]] | None = None,
        estado: dict[str, Any] | None = None,
        **cfg: Any,
    ) -> None:
        self.sent: list[dict[str, Any]] = []
        self.recorded: list[tuple[str, dict[str, Any]]] = []
        self.mine = mine or []
        self.plugin = PokemonSellerPlugin()
        self.plugin.clock = lambda: 1e6

        self.t = 0.0

        async def sleep(s: float) -> None:
            self.t += s
            await asyncio.sleep(0)

        self.plugin.sleep = sleep

        async def send(p: dict[str, Any]) -> None:
            self.sent.append(p)
            if p["t"] == "market.meus":  # o jogo responde na hora
                asyncio.get_running_loop().call_soon(
                    lambda: asyncio.ensure_future(
                        self.plugin.on_event(
                            _ev("market.reply", {"aba": "meus"}, {"linhas": self.mine})
                        )
                    )
                )

        async def record(t: str, d: dict[str, Any]) -> None:
            self.recorded.append((t, d))

        store = MemoryStore()
        self.account_id = uuid4()
        store.protected[self.account_id] = set(manual or ())
        store.prices = {self.account_id: prices}  # type: ignore[attr-defined]
        self.ctx = PluginContext(
            account_id=self.account_id,
            nick="farm1",
            config=PokemonSellerConfig.model_validate(cfg),
            bus=EventBus(),
            actions=ActionGateway(
                "acc",
                ActionMode.ENABLED,
                send=send,
                record=record,
                limiter=RateLimiter(clock=lambda: self.t),
            ),
            state=AccountStateView(),
            store=store,
            settings=None,
            log=logging.getLogger("test"),
        )
        self.plugin.ctx = self.ctx
        self.plugin.cfg = self.ctx.config  # type: ignore[assignment]
        estado = {
            "gold": 50_000_000,
            "activeId": 1,
            "automation": {"pokemonTravado": []},
            "pokemons": mons,
            **(estado or {}),
        }
        self.plugin.profile.apply_snapshot(estado)

    def notes(self, t: str) -> list[dict[str, Any]]:
        return [d for tt, d in self.recorded if tt == t]

    def plan(self) -> dict[str, Any]:
        return self.notes("seller.pokemon_plan")[-1]

    def by_id(self) -> dict[int, dict[str, Any]]:
        return {d["pokemon_id"]: d for d in self.plan().get("pokemon", [])}


def _ev(type_: str, data: dict[str, Any], raw: dict[str, Any]) -> Event:
    return Event(account_id=uuid4(), session_id=uuid4(), type=type_, data=data, raw=raw)


def test_wire_igual_ao_navegador():
    assert MarketCreatePokemon(pokemonId=42, preco=150, dias=7).to_wire() == {
        "t": "market.criar",
        "tipo": "pokemon",
        "pokemonId": 42,
        "casaId": None,
        "bicicletaId": None,
        "qtd": 1,
        "preco": 150,
        "moeda": "orb",
        "dias": 7,
    }


def test_net_gems_por_faixa():
    assert net_gems(100) == 87
    assert net_gems(2000) == 1785  # o exemplo das regras do jogo
    assert net_gems(6000) == 6000 - 65 - 450 - 75


async def test_ensaio_anuncia_so_quem_vale_e_nao_e_protegido():
    mons = [
        mon(1),  # o ativo
        mon(2, shiny=True),
        mon(3, slot=0),  # equipe
        mon(4),  # marcado no painel
        mon(5),  # na Coleção
        mon(6, starter=True),
        mon(7, nota=3.0),
        mon(8, level=40),  # abaixo do nível do Mercado: nem aparece
        mon(9),  # vale pouco
        mon(10),  # poucas referências
        mon(11),  # o bom
        mon(12),  # o melhor
    ]
    prices = {i: price(500) for i in range(1, 9)}
    prices |= {9: price(40), 10: price(900, confidence="low"), 11: price(200), 12: price(300)}
    r = Rig(mons, prices, manual={4}, estado={"automation": {"pokemonTravado": [5]}})
    await r.plugin.cycle()
    by = r.by_id()
    assert by[1]["decision"] == "protegido" or by[1]["decision"] == "ativo"
    assert by[2]["protected"] == ["shiny"]
    assert by[3]["protected"] == ["equipe"]
    assert by[4]["protected"] == ["manual"]
    assert by[5]["protected"] == ["colecao"]
    assert by[6]["decision"] == "inicial"
    assert by[7]["decision"] == "nota_baixa"
    assert 8 not in by
    assert by[9]["decision"] == "vale_pouco"
    assert by[10]["decision"] == "poucas_referencias"
    # um por ciclo, o de maior líquido primeiro
    assert by[12]["decision"] == "anunciado" and by[11]["decision"] == "vitrine_cheia"
    (would,) = r.notes("seller.would")
    assert would["input"]["pokemonId"] == 12 and would["input"]["preco"] == 300
    assert would["input"]["dias"] == 7
    assert not any(p["t"] == "market.criar" for p in r.sent)  # ensaio: nada sai


async def test_nunca_abaixo_do_rapido_e_patient():
    r = Rig([mon(20)], {20: price(100, quick=120)})
    await r.plugin.cycle()
    assert r.by_id()[20]["price"] == 120
    r = Rig([mon(21)], {21: price(100, quick=80)}, price="patient")
    await r.plugin.cycle()
    assert r.by_id()[21]["price"] == 130


async def test_de_verdade_manda_e_respeita_vitrine_e_coins():
    mons = [mon(30), mon(31), mon(32)]
    prices = {30: price(300), 31: price(250), 32: price(200)}
    mine = [{"id": 900, "tipo": "pokemon", "pokemonId": 99, "estado": "aberto"}]
    r = Rig(mons, prices, mine=mine, dry_run=False, per_cycle=5, max_listed=3)
    await r.plugin.cycle()
    criar = [p for p in r.sent if p["t"] == "market.criar"]
    assert [p["pokemonId"] for p in criar] == [30, 31]  # 1 já na vitrine + 2 = max_listed
    assert r.by_id()[32]["decision"] == "vitrine_cheia"
    assert len(r.notes("seller.pokemon_listed")) == 2

    poor = Rig([mon(40)], {40: price(300)}, estado={"gold": 1_200_000}, dry_run=False)
    await poor.plugin.cycle()
    assert poor.by_id()[40]["decision"] == "sem_coins"
    assert not any(p["t"] == "market.criar" for p in poor.sent)


async def test_nao_repete_o_mesmo_logo_depois():
    r = Rig([mon(50)], {50: price(300)})
    await r.plugin.cycle()
    r.t += 3600
    await r.plugin.cycle()
    assert len(r.notes("seller.would")) == 1
    assert r.by_id()[50]["decision"] == "tentado_ha_pouco"


async def test_protegido_depois_de_anunciado_sai_da_vitrine():
    mine = [{"id": 901, "tipo": "pokemon", "pokemonId": 60, "estado": "aberto"}]
    r = Rig([], {}, manual={60}, mine=mine, dry_run=False)
    await r.plugin.cycle()
    assert {"t": "market.cancelar", "id": 901} in r.sent
    assert r.plan()["cancelled"] == [60]


async def test_fail_closed_sem_protegidos():
    r = Rig([mon(70)], {70: price(300)})

    async def boom(_: Any) -> set[int]:
        raise RuntimeError("banco fora")

    r.ctx.store.protected_pokemon = boom  # type: ignore[method-assign]
    await r.plugin.cycle()
    assert r.plan() == {"dry_run": True, "skipped": "sem a lista de protegidos"}
    assert not r.notes("seller.would")
