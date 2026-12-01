"""Plugin pokemon_seller: anuncia no Mercado os pokémon que valem a venda (épico B7).

Ver docs/design/seller-de-pokemon.md. A cada `interval_min`:

1. relê a lista de protegidos do painel (`protected_pokemon`) e o preço justo de cada pokémon da
   conta (`pokemon_prices`, épico B). Sem conseguir ler um dos dois, não faz nada (fail closed);
2. lê os próprios anúncios (`market.meus`). Um pokémon anunciado que foi marcado como protegido
   depois disso tem o anúncio cancelado;
3. escolhe quem pode ir: nem protegido (`protection.is_protected`: manual, shiny, equipe, Coleção),
   nem o ativo, nem o inicial; nível e nota no mínimo do Mercado; preço justo com confiança "ok";
4. preço = o justo (ou o "esperar", com `price: patient`), nunca abaixo do "rápido". Só anuncia se o
   líquido depois da comissão passa de `min_net_gems`;
5. anuncia os de maior líquido primeiro, até `per_cycle` por ciclo e `max_listed` pokémon na vitrine
   (o jogo deixa 10), por `days` dias, se sobrar `min_gold_after` de Coins depois da estadia.

Desligado por padrão e, ligado, começa em `dry_run` (grava `seller.would` em vez de mandar). Grava
`seller.pokemon_plan` a cada ciclo, `seller.failed` quando o gateway recusa e
`seller.pokemon_cancelled` quando tira um protegido da vitrine.

Nunca compra nada: as contas nossas não compram pokémon umas das outras (ADR 0008).
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..actions import ActionBlocked, ActionSpec, MarketCancel, MarketCreatePokemon, MarketMine
from ..events import Event
from ..profile import ProfileState
from ..protection import reasons
from .base import Plugin, PluginContext

MAX_LISTINGS = 20  # anúncios abertos por conta (itens e pokémon)
MAX_POKEMON_LISTED = 10  # pokémon na vitrine ao mesmo tempo
DAILY_FEE = 100_000  # Coins por dia de anúncio (estado.mercado.taxaDiaria, quando vem)
MARKET_MIN_LEVEL = 50  # o jogo só deixa anunciar pokémon com nível ≥ 50...
MARKET_MIN_GRADE = 3.5  # ...e nota ≥ 3,5 (estado.mercado.pokemonMin, quando vem)


def net_gems(gross: float) -> float:
    """O que entra depois da comissão de pokémon em gemas, por faixa (13% até 500, 10% até 5.000,
    7,5% acima), como `pokemon_net_gems` no banco."""
    g = max(0.0, float(gross))
    fee = 0.13 * min(g, 500) + 0.10 * max(0.0, min(g, 5000) - 500) + 0.075 * max(0.0, g - 5000)
    return round(g - fee, 2)


class PokemonSellerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True
    interval_min: float = Field(60.0, ge=10)
    price: Literal["fair", "patient"] = "fair"
    min_net_gems: float = Field(50.0, ge=1)  # líquido mínimo para valer o anúncio
    days: int = Field(7, ge=1, le=30)  # estadia na vitrine (paga em Coins)
    max_listed: int = Field(3, ge=1, le=MAX_POKEMON_LISTED)
    per_cycle: int = Field(1, ge=1, le=MAX_POKEMON_LISTED)
    min_gold_after: int = Field(1_000_000, ge=0)  # Coins que sobram depois de pagar a estadia
    retry_h: float = Field(6.0, gt=0)  # não tenta de novo o mesmo pokémon antes disso
    min_level: int | None = Field(None, ge=1)  # None: o mínimo do Mercado
    min_grade: float | None = Field(None, ge=0)


class PokemonSellerPlugin(Plugin):
    name: ClassVar[str] = "pokemon_seller"
    description: ClassVar[str] = (
        "Anuncia no Mercado, pelo preço justo, os pokémon que valem a venda"
    )
    config_model: ClassVar[type[BaseModel]] = PokemonSellerConfig
    subscribes: ClassVar[set[str]] = {"state.snapshot", "state.patch", "market.reply"}
    queue_size: ClassVar[int] = 5000

    def __init__(self) -> None:
        self.profile = ProfileState()
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
        self.clock = time.monotonic
        self._tried: dict[int, float] = {}  # pokémon -> quando anunciamos (ou tentamos)
        self._mine: list[dict[str, Any]] | None = None
        self._mine_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()  # o ciclo da hora e o "Vender o Depot" não correm juntos

    async def start(self, ctx: PluginContext) -> None:
        await super().start(ctx)
        self.cfg: PokemonSellerConfig = ctx.config  # type: ignore[assignment]
        self._task = asyncio.get_running_loop().create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def on_event(self, event: Event) -> None:
        if event.type == "market.reply":
            if event.data.get("aba") == "meus":
                linhas = event.raw.get("linhas") or []
                self._mine = [a for a in linhas if isinstance(a, dict)]
                self._mine_event.set()
            return
        estado = event.raw.get("estado")
        if not isinstance(estado, dict):
            return
        if event.type == "state.snapshot":
            self.profile.apply_snapshot(estado)
        elif self.profile.ready:
            self.profile.apply_patch(estado)

    # --- ciclo ------------------------------------------------------------------------

    async def _loop(self) -> None:
        await self.sleep(60)  # deixa o welcome e a primeira sincronização da coleção chegarem
        while True:
            try:
                async with self._lock:
                    await self.cycle()
            except Exception as exc:  # um ciclo com erro não derruba o plugin
                self.ctx.log.warning("pokemon_seller: ciclo falhou (%s)", exc)
            await self.sleep(self.cfg.interval_min * 60)

    async def _read_mine(self) -> list[dict[str, Any]] | None:
        self._mine_event.clear()
        try:
            await self.ctx.actions.submit(MarketMine(), source=self.name)
        except ActionBlocked:
            return None
        try:
            await asyncio.wait_for(self._mine_event.wait(), timeout=10)
        except TimeoutError:
            return None
        return self._mine

    async def _skip(self, why: str) -> dict[str, Any]:
        await self.ctx.actions.note(
            "seller.pokemon_plan", {"dry_run": self.cfg.dry_run, "skipped": why}
        )
        return {"listed": [], "on_market": [], "waiting": [], "skipped": why}

    async def list_now(self, only: set[int]) -> dict[str, Any]:
        """Antes do "Vender o Depot": anuncia já, sem o limite por ciclo, os pokémon de `only` (o
        Depot) que valem o Mercado. Devolve `listed` (anunciados) e `waiting` (valiam, mas não
        couberam na vitrine, faltou Coins ou o jogo recusou), para o comando não vendê-los por ouro."""
        async with self._lock:
            res = await self.cycle(only=only, per_cycle=MAX_POKEMON_LISTED)
        if self.cfg.dry_run:  # em ensaio nada foi anunciado: os candidatos continuam no Depot
            res = {**res, "listed": [], "waiting": [*res["listed"], *res["waiting"]]}
        return res

    async def cycle(
        self, only: set[int] | None = None, per_cycle: int | None = None
    ) -> dict[str, Any]:
        if not self.profile.ready:
            return await self._skip("sem estado da conta")
        try:
            manual = await self.ctx.store.protected_pokemon(self.ctx.account_id)
        except Exception as exc:
            self.ctx.log.warning("pokemon_seller: sem a lista de protegidos (%r)", exc)
            return await self._skip("sem a lista de protegidos")
        try:
            prices = await self.ctx.store.pokemon_prices(self.ctx.account_id)
        except Exception as exc:
            self.ctx.log.warning("pokemon_seller: sem preço justo (%r)", exc)
            return await self._skip("sem preço justo")
        mine = await self._read_mine()
        if mine is None:
            return await self._skip("sem market.meus")

        open_mine = [a for a in mine if a.get("estado", "aberto") == "aberto"]
        listed = {
            int(a["pokemonId"]): a
            for a in open_mine
            if a.get("tipo") == "pokemon" and a.get("pokemonId") is not None
        }
        n_listings = len(open_mine)

        # um pokémon marcado no painel depois de anunciado sai da vitrine
        cancelled: list[int] = []
        for pid, a in listed.items():
            if pid in manual and a.get("id") is not None:
                if await self._do(
                    MarketCancel(id=a["id"]),
                    {"reason": "protegido", "pokemon_id": pid},
                    "seller.pokemon_cancelled",
                ):
                    cancelled.append(pid)
        for pid in cancelled:
            listed.pop(pid, None)
            n_listings -= 1

        decisions = self.decide(manual, prices, set(listed), only=only)
        chosen = [d for d in decisions if d["decision"] == "vender"]
        room = min(
            per_cycle or self.cfg.per_cycle,
            self.cfg.max_listed - len(listed),
            MAX_LISTINGS - n_listings,
        )
        fee = self._daily_fee() * self.cfg.days
        gold = self.profile.estado.get("gold")
        gold = gold if isinstance(gold, int | float) else self.ctx.state.gold
        for d in chosen:
            if room <= 0:
                d["decision"] = "vitrine_cheia"
                continue
            if not isinstance(gold, int | float) or gold - fee < self.cfg.min_gold_after:
                d["decision"] = "sem_coins"
                continue
            pid = d["pokemon_id"]
            self._tried[pid] = self.clock()
            ok = await self._do(
                MarketCreatePokemon(pokemonId=pid, preco=d["price"], dias=self.cfg.days),
                {
                    "reason": "anunciar",
                    "pokemon_id": pid,
                    "name": d["name"],
                    "level": d["level"],
                    "fair": d["fair"],
                    "quick": d["quick"],
                    "net": d["net"],
                    "dias": self.cfg.days,
                },
                "seller.pokemon_listed",
            )
            d["decision"] = "anunciado" if ok else "falhou"
            if ok:
                room -= 1
                gold -= fee
        await self.ctx.actions.note(
            "seller.pokemon_plan",
            {
                "dry_run": self.cfg.dry_run,
                "listed": len(listed) + sum(1 for d in chosen if d["decision"] == "anunciado"),
                "listings": n_listings,
                "cancelled": cancelled,
                # nível ≥ o do Mercado: poucos (a maioria da coleção fica abaixo e nem entra)
                "pokemon": decisions[:30],
                **({"depot": True} if only is not None else {}),
            },
        )
        # tentado há pouco também vale o Mercado (foi candidato): não vai por ouro sem a pessoa ver
        return {
            "listed": [d["pokemon_id"] for d in chosen if d["decision"] == "anunciado"],
            "on_market": [d["pokemon_id"] for d in decisions if d["decision"] == "ja_anunciado"],
            "waiting": [
                d["pokemon_id"]
                for d in decisions
                if d["decision"] not in ("anunciado", "ja_anunciado")
                and (d in chosen or d["decision"] == "tentado_ha_pouco")
            ],
        }

    def decide(
        self,
        manual: set[int],
        prices: dict[int, dict[str, Any]],
        listed: set[int],
        *,
        only: set[int] | None = None,
    ) -> list[dict[str, Any]]:
        """Uma linha por pokémon da conta que não está de fora logo de cara, com a decisão:
        `vender` (candidato, em ordem de líquido) ou o motivo de não vender."""
        est = self.profile.estado
        active = est.get("activeId")
        collection = self.profile.collection_ids()
        rule = (
            (est.get("mercado") or {}).get("pokemonMin")
            if isinstance(est.get("mercado"), dict)
            else None
        )
        rule = rule if isinstance(rule, dict) else {}
        min_level = self.cfg.min_level or int(rule.get("level") or MARKET_MIN_LEVEL)
        min_grade = (
            self.cfg.min_grade
            if self.cfg.min_grade is not None
            else float(rule.get("nota") or MARKET_MIN_GRADE)
        )
        now = self.clock()
        out: list[dict[str, Any]] = []
        for key, mon in self.profile.pokemons.items():
            try:
                pid = int(key)
            except (TypeError, ValueError):
                continue
            if only is not None and pid not in only:
                continue
            level = mon.get("level")
            grade = mon.get("nota")
            if not isinstance(level, int | float) or level < min_level:
                continue  # a maioria da coleção: nem aparece no plano
            d: dict[str, Any] = {
                "pokemon_id": pid,
                "name": mon.get("nome"),
                "level": int(level),
                "grade": grade,
                "potency": mon.get("potencia"),
            }
            out.append(d)
            why = reasons(mon, pid, manual=manual, collection=collection)
            if why:
                d["decision"] = "protegido"
                d["protected"] = why
                continue
            if pid == active or str(pid) == str(active):
                d["decision"] = "ativo"
                continue
            if mon.get("starter"):
                d["decision"] = "inicial"
                continue
            if not isinstance(grade, int | float) or grade < min_grade:
                d["decision"] = "nota_baixa"
                continue
            if pid in listed:
                d["decision"] = "ja_anunciado"
                continue
            if now - self._tried.get(pid, -1e12) < self.cfg.retry_h * 3600:
                d["decision"] = "tentado_ha_pouco"
                continue
            p = prices.get(pid)
            if not p or p.get("fair") is None:
                d["decision"] = "sem_preco"
                continue
            fair = float(p["fair"])
            quick = float(p.get("quick") or fair)
            target = float(p.get("patient") or fair) if self.cfg.price == "patient" else fair
            price = max(1, math.ceil(max(target, quick)))
            d.update(
                fair=fair,
                quick=quick,
                sales=p.get("sales"),
                confidence=p.get("confidence"),
                price=price,
                net=net_gems(price),
            )
            if p.get("confidence") != "ok":
                d["decision"] = "poucas_referencias"
            elif d["net"] < self.cfg.min_net_gems:
                d["decision"] = "vale_pouco"
            else:
                d["decision"] = "vender"
        out.sort(key=lambda d: (d["decision"] != "vender", -(d.get("net") or 0)))
        return out

    def _daily_fee(self) -> int:
        m = self.profile.estado.get("mercado")
        fee = m.get("taxaDiaria") if isinstance(m, dict) else None
        return int(fee) if isinstance(fee, int | float) and fee > 0 else DAILY_FEE

    async def _do(self, action: ActionSpec, why: dict[str, Any], done: str) -> bool:
        """Em dry_run grava `seller.would`; senão manda e grava `done` (ou `seller.failed`)."""
        if self.cfg.dry_run:
            await self.ctx.actions.note(
                "seller.would", {"action": action.name, "input": action.to_wire(), **why}
            )
            return True
        await self.sleep(type(action).min_interval_s + 1)
        try:
            await self.ctx.actions.submit(action, source=self.name)
        except ActionBlocked as exc:
            await self.ctx.actions.note(
                "seller.failed", {"action": action.name, "reason": exc.reason, **why}
            )
            return False
        await self.ctx.actions.note(done, {"input": action.to_wire(), **why})
        return True
