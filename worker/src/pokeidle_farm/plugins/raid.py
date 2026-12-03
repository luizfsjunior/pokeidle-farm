"""Plugin raid: inscreve na raid Gigantamax da semana (raids-oferenda-prey-sacrificio.md).

A raid (`shared/raid.mjs`) é uma por semana: inscrição de terça 12:00 a segunda 16:00 (Brasília),
batalha às 20:00 da segunda, sozinha. A inscrição gasta 1 Bronze Boss Token (item 70000, o mesmo dos
bosses) e o pokémon não se perde. Todos os inscritos ganham até +20% de XP e +5% de farm por 12 h, pelo
quanto de vida o Gigantamax perdeu.

Sem `raid.equipe`, a raid usa a equipe da hunt (o jogo responde "equipeVoltouHunt" quando a equipe da
raid fica vazia), então o plugin só inscreve. A cada `check_s`, dentro da janela e com token:

1. pede `raid.info` uma vez por edição para saber se já está inscrito (resposta `t: "raid"`, evento
   `raid.info`);
2. se não está, manda `raid.inscrever` e confirma pela resposta (`acao: "inscreveu"`).

O plugin `boss` gasta o mesmo token; hoje ele está desligado nas contas. Começa em `dry_run`
(grava `raid.would`).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from ..actions import ActionBlocked, ActionSpec, RaidInfo, RaidJoin
from ..events import Event
from ..weekly_model import RAID_TOKEN_ID, raid_now
from .base import Plugin, PluginContext


class RaidConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True
    check_s: float = Field(600.0, ge=30)
    retry_min: float = Field(60.0, gt=0)


class RaidPlugin(Plugin):
    name: ClassVar[str] = "raid"
    description: ClassVar[str] = "Inscreve na raid Gigantamax da semana (1 Bronze Boss Token)"
    config_model: ClassVar[type[BaseModel]] = RaidConfig
    subscribes: ClassVar[set[str]] = {"state.snapshot", "state.patch", "raid.info"}

    def __init__(self) -> None:
        self.clock = time.monotonic
        self.now = lambda: datetime.now(UTC)

    async def start(self, ctx: PluginContext) -> None:
        await super().start(ctx)
        self.cfg: RaidConfig = ctx.config  # type: ignore[assignment]
        self._last = -1e9
        self._asked: dict[str, float] = {}  # edição -> quando pedimos raid.info
        self._joined: dict[str, bool] = {}  # edição -> inscrito (da resposta)
        self._tried: dict[str, float] = {}  # edição -> quando tentamos inscrever
        self._noted: set[tuple[str, str]] = set()

    async def on_event(self, event: Event) -> None:
        if event.type == "raid.info":
            d = event.data
            ed = d.get("edition")
            if isinstance(ed, str):
                self._joined[ed] = bool(d.get("joined"))
                if d.get("action") == "inscreveu":
                    await self.ctx.actions.note("raid.joined", {"edition": ed})
            if d.get("refusal"):
                await self.ctx.actions.note(
                    "raid.refused", {"edition": ed, "refusal": d["refusal"]}
                )
            await self.tick(force=True)
            return
        await self.tick()

    def _tokens(self) -> int:
        n = (self.ctx.state.items or {}).get(str(RAID_TOKEN_ID), 0)
        return int(n) if isinstance(n, int | float) else 0

    async def tick(self, force: bool = False) -> None:
        now = self.clock()
        if not force and now - self._last < self.cfg.check_s:
            return
        self._last = now
        if self.ctx.state.items is None:
            return
        ed = raid_now(self.ctx.state.server_now(self.now()))
        if not ed.signup_open(self.ctx.state.server_now(self.now())):
            return
        if self._joined.get(ed.id):
            return
        if self._tokens() < 1:
            await self._once(
                ed.id, "no_token", "raid.skipped", {"edition": ed.id, "reason": "sem_token"}
            )
            return
        if ed.id not in self._joined:
            if now - self._asked.get(ed.id, -1e9) >= self.cfg.retry_min * 60:
                self._asked[ed.id] = now
                await self._send(RaidInfo(), ed.id, "info", dry_ok=True)
            return
        if now - self._tried.get(ed.id, -1e9) < self.cfg.retry_min * 60:
            return
        self._tried[ed.id] = now
        await self._send(RaidJoin(), ed.id, "join")

    async def _send(
        self, action: ActionSpec, edition: str, step: str, dry_ok: bool = False
    ) -> None:
        """`dry_ok`: só leitura (raid.info), vai mesmo no ensaio."""
        wire = action.to_wire()
        if self.cfg.dry_run and not dry_ok:
            await self._once(
                edition, f"would_{step}", "raid.would", {"edition": edition, "wire": wire}
            )
            return
        try:
            await self.ctx.actions.submit(action, source=self.name)
        except ActionBlocked as exc:
            await self.ctx.actions.note(
                "raid.failed", {"edition": edition, "step": step, "reason": exc.reason}
            )

    async def _once(self, edition: str, key: str, type_: str, data: dict[str, Any]) -> None:
        if (edition, key) in self._noted:
            return
        self._noted.add((edition, key))
        await self.ctx.actions.note(type_, data)
