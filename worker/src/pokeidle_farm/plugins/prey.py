"""Plugin prey: a roletada grátis do Prey do dia e a escolha da espécie (raids-oferenda-prey-sacrificio.md).

O Prey (`shared/prey.mjs`) é uma cartela por dia sazonal (vira às 18:00 de Brasília). A roletada
inteira (`categoria: "tudo"`) é grátis e sorteia 9 espécies, um bônus (dano, defesa, captura ou spawn)
e as estrelas; depois se escolhe uma das 9, e o bônus vale só para ela até o dia virar.

Cada hunt tem uma espécie só, então o bônus só rende se a conta for caçar a espécie escolhida. Por isso:

1. a cada evento de estado (no máximo a cada `check_s`), se a cartela 1 ainda não foi roletada hoje,
   manda `prey.roletar` (grátis). Nunca manda as roletadas que custam ouro nem desbloqueia a 2ª cartela;
2. com a lista na mão, escolhe a espécie cuja melhor hunt alcançável rende mais XP/h, pelo plano do foco
   XP (`state.xp_by_species`, publicado pelo `gems`). Sem o plano ainda, espera; se nenhuma das 9 tem
   hunt alcançável, não escolhe (o bônus ficaria parado) e grava `prey.no_pick`;
3. o `gems` (foco XP) aplica o bônus estimado na hunt da espécie escolhida; se ela passar a hunt de hoje
   por mais que a histerese, troca para lá.

Começa em `dry_run` (grava `prey.would`). Confirma pelo `automation.prey` do estado ou pelo `batalha`
`preyRoletou`/`preyEscolheu`; sem confirmação em `confirm_s`, grava `prey.failed` e tenta de novo depois
de `retry_min`.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from ..actions import ActionBlocked, ActionSpec, PreyChoose, PreyRoll
from ..events import Event
from ..weekly_model import PreyCard, parse_card, pick_prey, prey_card, season_day
from .base import Plugin, PluginContext


class PreyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True
    check_s: float = Field(60.0, ge=5)
    confirm_s: float = Field(60.0, gt=0)
    retry_min: float = Field(30.0, gt=0)


class PreyPlugin(Plugin):
    name: ClassVar[str] = "prey"
    description: ClassVar[str] = "Roletada grátis do Prey e a espécie que mais rende XP/h"
    config_model: ClassVar[type[BaseModel]] = PreyConfig
    subscribes: ClassVar[set[str]] = {
        "state.snapshot",
        "state.patch",
        "battle.preyRoletou",
        "battle.preyEscolheu",
    }

    def __init__(self) -> None:
        self.clock = time.monotonic
        self.now = lambda: datetime.now(UTC)

    async def start(self, ctx: PluginContext) -> None:
        await super().start(ctx)
        self.cfg: PreyConfig = ctx.config  # type: ignore[assignment]
        self._last = -1e9
        self._sent: tuple[str, str, float] | None = None  # (passo, dia, quando)
        self._retry_at = -1e9
        self._card: tuple[str, PreyCard] | None = None  # a cartela vista na resposta (dia, cartela)
        self._noted: set[tuple[str, str]] = set()

    async def on_event(self, event: Event) -> None:
        if event.type in ("battle.preyRoletou", "battle.preyEscolheu"):
            if event.raw.get("cartela") == 0:
                card = parse_card(event.raw.get("c"))
                if card is not None:
                    self._card = (self._today(), card)
            await self.tick(force=True)
            return
        await self.tick()

    def _today(self) -> str:
        return season_day(self.ctx.state.server_now(self.now()).timestamp() * 1000)

    def card(self, day: str) -> PreyCard | None:
        card = prey_card(self.ctx.state.automation, day)
        if card is None and self._card is not None and self._card[0] == day:
            card = self._card[1]
        return card

    async def tick(self, force: bool = False) -> None:
        now = self.clock()
        if not force and now - self._last < self.cfg.check_s:
            return
        self._last = now
        if self.ctx.state.automation is None:
            return
        day = self._today()
        card = self.card(day)
        step = "roll" if card is None else ("pick" if card.pick is None else None)
        if self._sent is not None:
            s_step, s_day, at = self._sent
            if s_day != day or s_step != step:
                self._sent = None  # confirmado (ou o dia virou)
                if s_day == day and card is not None:
                    await self._noted_once(
                        day, f"done_{s_step}", "prey.done", self._card_dict(card, s_step)
                    )
            elif now - at >= self.cfg.confirm_s:
                self._sent = None
                self._retry_at = now + self.cfg.retry_min * 60
                await self.ctx.actions.note(
                    "prey.failed", {"day": day, "step": s_step, "reason": "sem_confirmacao"}
                )
                return
            else:
                return
        if step is None or now < self._retry_at:
            return
        if step == "roll":
            await self._send(PreyRoll(cartela=0, dia=day), "roll", day)
            return
        assert card is not None
        by_species = self.ctx.state.xp_by_species
        if by_species is None:
            return  # o plano do foco XP ainda não saiu
        pick = pick_prey(card.options, by_species)
        if pick is None:
            await self._noted_once(
                day, "no_pick", "prey.no_pick", {"day": day, "options": list(card.options)}
            )
            return
        await self._send(PreyChoose(cartela=0, dia=day, pk=pick), "pick", day)

    async def _send(self, action: ActionSpec, step: str, day: str) -> None:
        wire = action.to_wire()
        if self.cfg.dry_run:
            await self._noted_once(day, f"would_{step}", "prey.would", {"step": step, "wire": wire})
            return
        try:
            await self.ctx.actions.submit(action, source=self.name)
        except ActionBlocked as exc:
            self._retry_at = self.clock() + self.cfg.retry_min * 60
            await self.ctx.actions.note(
                "prey.failed", {"day": day, "step": step, "reason": exc.reason}
            )
            return
        self._sent = (step, day, self.clock())
        await self.ctx.actions.note("prey.sent", {"step": step, "wire": wire})

    async def _noted_once(self, day: str, key: str, type_: str, data: dict[str, Any]) -> None:
        if (day, key) in self._noted:
            return
        self._noted.add((day, key))
        await self.ctx.actions.note(type_, data)

    def _card_dict(self, card: PreyCard, step: str) -> dict[str, Any]:
        return {
            "step": step,
            "options": list(card.options),
            "pick": card.pick,
            "bonus": card.bonus,
            "stars": card.stars,
            "xp_per_hour": (self.ctx.state.xp_by_species or {}).get(card.pick or -1),
        }
