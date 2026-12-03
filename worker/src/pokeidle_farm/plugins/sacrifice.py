"""Plugin sacrifice: queima os pokémon de nota alta que não vão para o Mercado e resgata o boost de XP.

Ver docs/design/raids-oferenda-prey-sacrificio.md. O Sacrifício (`shared/sacrificio.mjs`) dá pontos pela
nota (3,5 = 20 ... 6,4 = 1.000) até uma barra de 1.000; resgatar troca a barra pelo nível alcançado em
horas de XP ×1,2 (nível 1 = 8 h ... nível 5 = 14 dias) e zera os pontos.

Divisão com o `pokemon_seller`: o Mercado só aceita pokémon de nível 50 e nota 3,5 ou mais. Esses ficam
com a venda; o sacrifício pega os de nota 3,5 ou mais **abaixo do nível do Mercado**, que de outro jeito
iriam por ouro no "Vender o Depot". A cada `interval_min`:

1. sacrifica, um por vez, quem está no Depot, tem nota ≥ 3,5 e nível abaixo do mínimo do Mercado e **não
   é protegido** (manual, shiny, equipe, Coleção), nem o ativo, nem o inicial, nem quem segura item;
2. oferece os Ossos de Sacrifício (item 70018) que couberem na barra;
3. resgata quando a barra chega ao nível `redeem_level` (ou enche), se o boost somado não passar do teto
   de 30 dias.

Shiny nunca entra (é protegido firme). Começa em `dry_run` (grava `sacrifice.would`).
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from ..actions import ActionBlocked, ActionSpec, Sacrifice, SacrificeBone, SacrificeRedeem
from ..events import Event
from ..profile import ProfileState
from ..protection import reasons
from ..weekly_model import (
    SACRIFICE_BONE_ID,
    SACRIFICE_BONE_POINTS,
    SACRIFICE_CAP,
    SACRIFICE_GRADE_MIN,
    can_redeem,
    sacrifice_state,
)
from .base import Plugin, PluginContext

MARKET_MIN_LEVEL = 50  # estado.mercado.pokemonMin.level (o pokemon_seller usa o mesmo padrão)


class SacrificeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True
    interval_min: float = Field(30.0, ge=1)
    redeem_level: int = Field(3, ge=1, le=5)
    use_bones: bool = True
    retry_h: float = Field(6.0, gt=0)


class SacrificePlugin(Plugin):
    name: ClassVar[str] = "sacrifice"
    description: ClassVar[str] = (
        "Sacrifica os de nota alta que o Mercado não aceita e resgata o boost"
    )
    config_model: ClassVar[type[BaseModel]] = SacrificeConfig
    subscribes: ClassVar[set[str]] = {"state.snapshot", "state.patch"}
    queue_size: ClassVar[int] = 5000

    def __init__(self) -> None:
        self.profile = ProfileState()
        self.clock = time.monotonic
        self.now = lambda: datetime.now(UTC)
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
        self._task: asyncio.Task[None] | None = None

    async def start(self, ctx: PluginContext) -> None:
        await super().start(ctx)
        self.cfg: SacrificeConfig = ctx.config  # type: ignore[assignment]
        self._tried: dict[int, float] = {}
        self._redeem_tried = -1e9
        self._bones_tried = -1e9
        self._task = asyncio.get_running_loop().create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def on_event(self, event: Event) -> None:
        estado = event.raw.get("estado")
        if not isinstance(estado, dict):
            return
        if event.type == "state.snapshot":
            self.profile.apply_snapshot(estado)
        elif self.profile.ready:
            self.profile.apply_patch(estado)

    async def _loop(self) -> None:
        await self.sleep(90)  # deixa o welcome e a coleção chegarem
        while True:
            try:
                await self.cycle()
            except Exception as exc:  # um ciclo com erro não derruba o plugin
                self.ctx.log.warning("sacrifice: ciclo falhou (%s)", exc)
            await self.sleep(self.cfg.interval_min * 60)

    def candidates(self, manual: set[int]) -> list[dict[str, Any]]:
        est = self.profile.estado
        active = est.get("activeId")
        market = est.get("mercado") if isinstance(est.get("mercado"), dict) else {}
        rule = market.get("pokemonMin") if isinstance(market.get("pokemonMin"), dict) else {}
        market_level = int(rule.get("level") or MARKET_MIN_LEVEL)
        collection = self.profile.collection_ids()
        now = self.clock()
        out = []
        for key, mon in self.profile.pokemons.items():
            try:
                pid = int(key)
            except (TypeError, ValueError):
                continue
            grade, level = mon.get("nota"), mon.get("level")
            if not isinstance(grade, int | float) or grade < SACRIFICE_GRADE_MIN:
                continue
            if not isinstance(level, int | float) or level >= market_level:
                continue  # vai para o Mercado (pokemon_seller)
            if reasons(mon, pid, manual=manual, collection=collection):
                continue
            if str(pid) == str(active) or mon.get("starter") or mon.get("heldItemId") is not None:
                continue
            if now - self._tried.get(pid, -1e12) < self.cfg.retry_h * 3600:
                continue
            out.append(
                {"pokemon_id": pid, "name": mon.get("nome"), "level": int(level), "grade": grade}
            )
        out.sort(key=lambda d: -d["grade"])
        return out

    async def cycle(self) -> None:
        if not self.profile.ready:
            return
        try:
            manual = await self.ctx.store.protected_pokemon(self.ctx.account_id)
        except Exception as exc:
            self.ctx.log.warning("sacrifice: sem a lista de protegidos (%r)", exc)
            return  # fail closed: sem a lista, nada sai da conta
        automation = self.profile.estado.get("automation")
        pts, until = sacrifice_state(automation)
        now_ms = int(self.ctx.state.server_now(self.now()).timestamp() * 1000)
        for c in self.candidates(set(manual)):
            if pts >= SACRIFICE_CAP:
                break
            self._tried[c["pokemon_id"]] = self.clock()
            await self._do(Sacrifice(pokemon_ids=[c["pokemon_id"]]), {"step": "sacrificar", **c})
        bones = (self.ctx.state.items or {}).get(str(SACRIFICE_BONE_ID), 0)
        room = math.ceil((SACRIFICE_CAP - pts) / SACRIFICE_BONE_POINTS)
        if (
            self.cfg.use_bones
            and isinstance(bones, int | float)
            and bones >= 1
            and room >= 1
            and self.clock() - self._bones_tried >= self.cfg.retry_h * 3600
        ):
            self._bones_tried = self.clock()
            qtd = int(min(bones, room))
            await self._do(SacrificeBone(qtd=qtd), {"step": "osso", "qtd": qtd, "pts": pts})
        if can_redeem(pts, until, now_ms, self.cfg.redeem_level) and (
            self.clock() - self._redeem_tried >= self.cfg.retry_h * 3600
        ):
            self._redeem_tried = self.clock()
            await self._do(SacrificeRedeem(), {"step": "resgatar", "pts": pts})

    async def _do(self, action: ActionSpec, why: dict[str, Any]) -> bool:
        if self.cfg.dry_run:
            await self.ctx.actions.note("sacrifice.would", {**why, "wire": action.to_wire()})
            return True
        try:
            await self.ctx.actions.submit(action, source=self.name)
        except ActionBlocked as exc:
            await self.ctx.actions.note("sacrifice.failed", {**why, "reason": exc.reason})
            return False
        await self.ctx.actions.note("sacrifice.sent", why)
        return True
