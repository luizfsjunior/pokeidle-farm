""" "Vender o Depot" não leva por ouro o que vale o Mercado (pokemon_seller.list_now)."""

from __future__ import annotations

from typing import Any

from .test_commands import farm, rig  # noqa: F401  (fixture)
from .test_pokemon_seller import Rig as SellerRig
from .test_pokemon_seller import mon, price
from .test_team_apply import Game, _wire, _with_mons


class FakeSeller:
    def __init__(self, res: dict[str, Any]) -> None:
        self.res = res
        self.only: set[int] | None = None

    async def list_now(self, only: set[int]) -> dict[str, Any]:
        self.only = only
        return {"listed": [], "on_market": [], "waiting": [], **self.res}


async def _setup(rig, res: dict[str, Any]):  # type: ignore[no-untyped-def]  # noqa: F811
    acc = farm(rig.store, "farm1")
    await rig.boot()
    game = Game([{"id": 1, "slot": 0}], active=1, hunt="h")
    mons = {
        1: {"id": 1, "slot": 0},
        3: {"id": 3, "slot": None},
        5: {"id": 5, "slot": None},
        6: {"id": 6, "slot": None},
    }
    await _wire(rig, game)
    _with_mons(rig, game, mons)
    seller = FakeSeller(res)
    rig.sessions[0].plugins.running["pokemon_seller"] = seller
    return acc, game, mons, seller


async def test_anunciado_vai_para_a_colecao_e_o_resto_vende(rig):  # noqa: F811
    acc, game, mons, seller = await _setup(rig, {"listed": [5]})
    c = await rig.cmd(acc, "depot.sell", expected=3)
    assert c["status"] == "done", c
    assert seller.only == {3, 5, 6}
    assert mons[5]["colecao"]  # anunciado: a venda por ouro não leva
    assert c["result"]["market_listed"] == [5]
    assert any(w["t"] == "shop.sellAllPokemons" for w in game.sent)


async def test_quem_vale_o_mercado_e_nao_coube_trava_a_venda(rig):  # noqa: F811
    acc, game, _, _ = await _setup(rig, {"waiting": [6]})
    c = await rig.cmd(acc, "depot.sell", expected=3)
    assert c["status"] == "failed" and c["error"].startswith("market_waiting"), c
    assert not any(w["t"] == "shop.sellAllPokemons" for w in game.sent)
    c = await rig.cmd(acc, "depot.sell", expected=3, force_market=True)
    assert c["status"] == "done", c
    assert c["result"]["market_waiting"] == [6]


async def test_sem_conferir_o_mercado_nao_vende(rig):  # noqa: F811
    acc, game, _, _ = await _setup(rig, {"skipped": "sem preço justo"})
    c = await rig.cmd(acc, "depot.sell", expected=3)
    assert c["status"] == "failed" and "Mercado" in c["error"], c
    assert not any(w["t"] == "shop.sellAllPokemons" for w in game.sent)


async def test_list_now_ignora_o_limite_por_ciclo_e_so_olha_o_depot():
    mons = [mon(30), mon(31), mon(32), mon(33)]
    prices = {30: price(300), 31: price(250), 32: price(200), 33: price(400)}
    r = SellerRig(mons, prices, dry_run=False, per_cycle=1, max_listed=2)
    res = await r.plugin.list_now({30, 31, 32})
    assert res["listed"] == [30, 31]  # 33 fora do Depot; per_cycle 1 não vale aqui
    assert res["waiting"] == [32]  # vitrine cheia: não vai por ouro sem a pessoa ver
    assert r.plan()["depot"] is True


async def test_list_now_em_ensaio_nao_conta_como_anunciado():
    r = SellerRig([mon(30)], {30: price(300)}, dry_run=True)
    res = await r.plugin.list_now({30})
    assert res["listed"] == [] and res["waiting"] == [30]
