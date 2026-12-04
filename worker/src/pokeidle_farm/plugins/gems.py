"""Plugin gems: foco "gemas", fica na hunt que mais rende pedras de evolução em gemas.

Ver docs/design/foco-gemas-e-ritmo.md. Resumo:
- a cada `interval_min`, na subida, ao subir de nível e quando chegam preços novos, ordena as
  hunts alcançáveis por gemas/h (`gems_model.rank_options`) com o ritmo de cada hunt
  (`PaceBook`: medido, ou a mediana do mesmo nível, ou o padrão) e o teto de liquidez;
- vai para a primeira hunt do plano; `hysteresis` (padrão 0) é a folga para ficar na atual (`HuntSwitcher`);
- grava `gems.plan` a cada decisão; com `dry_run` (padrão) grava `gems.would` em vez de trocar;
- as bolas ficam com o `restock` em `gold_xp_drop` (o `focus.set` "gems" cuida disso);
- com várias contas no worker, cada uma desconta da liquidez o que as outras já tiram.

Foco Outland (`objective: "outland"`, docs/design/foco-outland.md): fica na hunt da Outland onde o ativo
abate mais rápido. Os drops raros e o tier são os mesmos em toda a Outland (o plugin outland_tier cuida do
tier), então quem decide é o ritmo; as gemas/h (abates/h × chance × mult. do tier × mediana das vendas)
vão no plano para o painel. Antes do 150, ou sem hunt da Outland segura, cai no plano do foco XP.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ..bonus_tags import bonus_tags, loot_mult, trainer_xp_mult
from ..events import Event
from ..gems_model import (
    STONE_BY_TYPE,
    STONE_CHANCE_BY_POSITION,
    StonePrice,
    option_dict,
    rank_options,
    stone_chance,
)
from ..hunt_switch import HuntSwitcher
from ..model.predict import ModelRates, season_adjust
from ..outland_model import (
    current_tier,
    outland_pick_dict,
    outland_picks,
    outland_prices,
    outland_tiers,
)
from ..pace import PaceBook, rates_for
from ..progress import Progress
from ..weekly_model import prey_card, prey_kph_mult, season_day
from ..xp_model import XpOption, xp_option_dict, xp_options
from .base import Plugin, PluginContext


class GemsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True
    # o que maximizar: gemas das pedras (foco gemas) ou XP por hora (foco XP, docs/design/foco-xp.md)
    # ou os drops raros da Outland (foco Outland, docs/design/foco-outland.md)
    objective: Literal["gems", "xp", "outland"] = "gems"
    # ritmo das hunts não medidas pelo simulador de combate (docs/design/simulador-1-combate.md)
    use_model: bool = True
    # foco XP: plano até o marco (progress.plan) e evolução automática (docs/design/simulador-2-progressao.md)
    plan_goal: int = Field(150, ge=2)
    plan_every_min: float = Field(60.0, ge=5)
    auto_evolve: bool = True
    # sem a pedra da próxima evolução, vai para a hunt que mais a dropa até cair uma, a partir de
    # `stone_lead_levels` níveis antes do de evoluir (docs/design/foco-xp-pedra.md)
    farm_stone: bool = True
    stone_lead_levels: int = Field(2, ge=0, le=20)
    interval_min: float = Field(15.0, ge=1)
    max_market_share: float = Field(0.10, gt=0, le=1)
    # folga para ficar na hunt atual: 0 = segue sempre a primeira do plano (só fica num empate).
    # Era 0,15 até 04/12; 3% a menos em 24 h de farm pesa mais que os ~10 s de uma troca.
    hysteresis: float = Field(0.0, ge=0)
    min_active_minutes: float = Field(5.0, ge=0)
    history_days: int = Field(14, ge=1)
    default_kills_per_hour: float = Field(300.0, gt=0)
    preview: int = Field(5, ge=0)
    switch_margin_s: float = Field(0.5, ge=0)
    switch_confirm_s: float = Field(15.0, gt=0)
    switch_retry_s: float = Field(60.0, ge=0)
    max_switches_per_hour: int = Field(6, ge=1)
    # foco XP: só hunts de nível <= nível do pokémon planejado + isto (refatoracao-2026-11-20, 2.2).
    # shortcut: regra por nível, não sobrevivência simulada; trocar quando o simulador devolver o
    # dano tomado por abate
    max_over_active: int = Field(10, ge=0, le=1000)


class GemsPlugin(Plugin):
    name: ClassVar[str] = "gems"
    description: ClassVar[str] = "Foco gemas: fica na hunt que mais rende pedras em gemas"
    config_model: ClassVar[type[BaseModel]] = GemsConfig
    subscribes: ClassVar[set[str]] = {
        "kill",
        "hunt.changed",
        "game.error",
        "state.snapshot",
        "state.patch",
        "market.prices",
    }

    # pedra -> unidades/semana que cada conta tira (para dividir a liquidez entre as contas)
    _claims: ClassVar[dict[UUID, dict[str, float]]] = {}
    _models: ClassVar[dict[UUID, ModelRates]] = {}

    def __init__(self) -> None:
        self.now = lambda: datetime.now(UTC)
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    async def start(self, ctx: PluginContext) -> None:
        await super().start(ctx)
        self.cfg: GemsConfig = ctx.config  # type: ignore[assignment]
        self._lock = asyncio.Lock()
        self._level = ctx.state.level or 0
        self._pace = PaceBook(self.cfg.min_active_minutes)
        self._xp: dict[str, tuple[float, float]] = {}  # slug -> (XP, abates), banco + sessão
        self._default_kph = self.cfg.default_kills_per_hour
        self._prices: dict[str, StonePrice] = {}
        self._outland_prices: dict[str, float] = {}
        self._chances = STONE_CHANCE_BY_POSITION
        self._by_type = STONE_BY_TYPE
        self._degraded: list[str] = []
        self._last_plan_at: datetime | None = None
        self._choice: str | None = None
        self._would: str | None = None
        self._acting = not self.cfg.dry_run
        self.switch = HuntSwitcher(
            ctx,
            source=self.name,
            now=lambda: self.now(),
            sleep=lambda s: self.sleep(s),
            locked=self._locked,
            margin_s=self.cfg.switch_margin_s,
            confirm_s=self.cfg.switch_confirm_s,
            retry_s=self.cfg.switch_retry_s,
            max_per_hour=self.cfg.max_switches_per_hour,
        )
        self.progress = Progress(
            ctx,
            source=self.name,
            now=lambda: self.now(),
            goal=self.cfg.plan_goal,
            plan_every_min=self.cfg.plan_every_min,
        )
        self.progress.stone_lead = self.cfg.stone_lead_levels if self.cfg.farm_stone else 0
        self._seeking: str | None = None  # pedra que o foco XP está buscando
        if self._acting:
            await self._check_rank()
        await self._load()
        # o primeiro plano roda o simulador para todas as hunts (dezenas de segundos): fica em
        # segundo plano, senão o reinício pelo painel (focus.set) estoura o prazo (17/11)
        self._first_plan = asyncio.get_running_loop().create_task(self._first())
        if self.cfg.objective == "xp":
            self.progress.maybe_plan("start")

    async def _first(self) -> None:
        try:
            await self._locked(lambda: self._plan("start"))
        except asyncio.CancelledError:
            raise
        except Exception:
            self.ctx.log.exception("gems: o primeiro plano falhou")

    async def stop(self) -> None:
        first = getattr(self, "_first_plan", None)
        if first is not None and not first.done():
            first.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await first
        warm = getattr(self, "_warm", None)
        if warm is not None and not warm.done():
            warm.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await warm
        await self.switch.stop()
        await self.progress.stop()
        type(self)._claims.pop(self.ctx.account_id, None)

    async def _locked(self, fn: Callable[[], Awaitable[None]]) -> None:
        async with self._lock:
            await fn()

    async def _check_rank(self) -> None:
        """Com o rank agindo na mesma conta, os dois brigariam pelo hunt.select."""
        try:
            configs = await self.ctx.store.plugin_configs(self.ctx.account_id)
        except Exception:
            configs = {}
        enabled, cfg = configs.get("rank", (False, {}))
        if enabled and (cfg or {}).get("dry_run") is False:
            self._acting = False
            self._degraded.append("rank_acting")

    async def _load(self) -> None:
        store, acc = self.ctx.store, self.ctx.account_id
        try:
            stats = await store.rank_hunt_stats(
                acc, self.now() - timedelta(days=self.cfg.history_days)
            )
        except Exception as exc:
            self.ctx.log.warning("gems: não consegui ler o ritmo por hunt (%s)", exc)
            self._degraded.append("stats")
            stats = []
        hunts = self.ctx.catalog.hunts if self.ctx.catalog else {}
        stats = [s for s in stats if s.hunt_slug in hunts]
        for s in stats:
            self._pace.load(s.hunt_slug, s.kills, s.active_minutes, s.avg_active_level)
            self._xp[s.hunt_slug] = (s.xp, s.kills)
        total_k, total_m = sum(s.kills for s in stats), sum(s.active_minutes for s in stats)
        if total_k > 0 and total_m > 0:
            self._default_kph = total_k / total_m * 60
        await self._load_prices()
        try:
            loot = await store.get_catalog("loot_stones")
        except Exception:
            loot = None
        if loot is not None and isinstance(loot[1], dict):
            ch = loot[1].get("chance_by_position")
            if isinstance(ch, list) and len(ch) == 3:
                self._chances = (float(ch[0]), float(ch[1]), float(ch[2]))
            bt = loot[1].get("stone_by_type")
            if isinstance(bt, dict) and bt:
                self._by_type = {str(k).upper(): str(v) for k, v in bt.items()}

    async def _load_prices(self) -> None:
        if self.cfg.objective == "outland":
            try:
                self._outland_prices = outland_prices(await self.ctx.store.market_reference())
            except Exception as exc:
                self.ctx.log.warning("gems: não consegui ler as vendas da Outland (%s)", exc)
                if "prices" not in self._degraded:
                    self._degraded.append("prices")
            return
        try:
            rows = await self.ctx.store.latest_item_prices()
        except Exception as exc:
            self.ctx.log.warning("gems: não consegui ler os preços (%s)", exc)
            if "prices" not in self._degraded:
                self._degraded.append("prices")
            return
        self._prices = {
            name: StonePrice(
                gems=float(p["orb"]),
                sold_week=float(p.get("orb_units_week") or 0),
                min_ask=float(p["orb_min_ask"]) if p.get("orb_min_ask") is not None else None,
            )
            for name, p in rows.items()
            if p.get("orb") is not None
        }

    # --- eventos ------------------------------------------------------------

    async def on_event(self, event: Event) -> None:
        async with self._lock:
            await self._handle(event)

    async def _handle(self, event: Event) -> None:
        d, t = event.data, event.type
        if t == "kill":
            slug = d.get("hunt_slug") or self.switch.current
            if not self._season_hit(slug, d):  # o ritmo medido é o de dias normais
                self._pace.add_kill(slug, self.now(), d.get("active_level"))
            if slug:
                xp, kills = self._xp.get(slug, (0.0, 0.0))
                self._xp[slug] = (xp + float(d.get("xp") or 0), kills + 1)
            due = self._last_plan_at is None or self.now() - self._last_plan_at >= timedelta(
                minutes=self.cfg.interval_min
            )
            if self.cfg.objective == "xp":  # a evolução fica com o plugin evolve
                self.progress.maybe_plan("interval")
            if due:
                await self._plan("interval")
            else:
                await self.switch.pump()
        elif t == "hunt.changed":
            await self.switch.on_hunt_changed(d.get("slug"))
        elif t == "game.error":
            await self.switch.on_error(str(d.get("key") or "erro"))
        elif t == "market.prices":
            await self._load_prices()
            await self._plan("prices")
        elif t in ("state.snapshot", "state.patch"):
            if t == "state.snapshot" and self.ctx.state.hunt_slug:
                self.switch.current = self.ctx.state.hunt_slug
            level = self.ctx.state.level or 0
            prof = self.ctx.state.active_pokemon or {}
            species_now = prof.get("speciesId")
            evolved = (
                getattr(self, "_species_now", None) is not None and species_now != self._species_now
            )
            self._species_now = species_now
            # outro ativo (team_train ou a pessoa trocou): a hunt boa é outra (17/11)
            active_now = prof.get("id")
            swapped = (
                getattr(self, "_active_now", None) is not None and active_now != self._active_now
            )
            self._active_now = active_now
            # o team_train escolheu outro para treinar: a hunt boa é a dele (refatoracao, 2.5)
            target_now = self.ctx.state.train_target
            retarget = hasattr(self, "_target_seen") and self._target_seen != target_now
            self._target_seen = target_now
            if self._seeking and (await self.progress.stones()).get(self._seeking, 0) > 0:
                await self.ctx.actions.note(
                    "progress.stone_found", {"stone": self._seeking, "hunt": self.switch.current}
                )
                self._seeking = None  # o plugin evolve evolui com a pedra na bolsa
                await self._plan("stone_found")
                self.progress.maybe_plan("evolved")
            if level > self._level:
                self._level = level
                await self._plan("level_up")
                if self.cfg.objective == "xp":
                    self.progress.maybe_plan("level_up")
            elif (swapped or retarget) and self.cfg.objective == "xp":
                await self._plan("active_changed")
                self.progress.maybe_plan("evolved")
            elif evolved and self.cfg.objective == "xp":
                await self._plan("evolved")
                self.progress.maybe_plan("evolved")

    # --- plano --------------------------------------------------------------

    def _others_taken(self) -> dict[str, float]:
        taken: dict[str, float] = {}
        for acc, claims in type(self)._claims.items():
            if acc == self.ctx.account_id:
                continue
            for stone, units in claims.items():
                taken[stone] = taken.get(stone, 0.0) + units
        return taken

    async def _plan(self, reason: str) -> None:
        cat, species = self.ctx.catalog, self.ctx.species
        if cat is None or species is None or not cat.hunts:
            # não conta como plano: tenta de novo no próximo abate (20/11: depois de reconectar, o
            # plano seguinte só vinha 15 min depois, e o painel ficava sem o card)
            await self.ctx.actions.note("gems.plan", {"reason": "sem_catalogo", "target": None})
            return
        self._last_plan_at = self.now()
        season = self.ctx.state.season_type()
        # o plano não espera o simulador: usa o que está em cache e aquece o resto em segundo
        # plano, fora do lock; quando termina, planeja de novo (refatoracao-2026-11-20, 2.3)
        seasonal = self._model_rates(cat, species, season, compute=False)
        missing = self._model_missing()
        normal: dict[str, float] = {}
        if season and seasonal:
            normal = self._model_rates(cat, species, None, compute=False)
            missing += self._model_missing()
        # plano sem o simulador completo: grava, mas não troca de hunt (as hunts sem previsão saem pelo
        # nível e trocavam à toa; 20/11: Ampharos e, 30 s depois, Wooper). O plano do model_ready troca
        self._warming = bool(missing)
        if missing:
            self._warm_model(season)
        rate = rates_for(
            {s: h.level for s, h in cat.hunts.items()},
            self._pace,
            self._default_kph,
            self._planned_level(),
            seasonal,
        )
        if season and seasonal and normal:  # o ritmo medido é de dias normais: corrige
            rate = season_adjust(rate, normal, seasonal)
        if self.cfg.objective == "xp":
            await self._plan_xp(reason, cat, rate)
            return
        if self.cfg.objective == "outland":
            await self._plan_outland(reason, cat, rate)
            return
        options = rank_options(
            cat,
            species,
            self._level,
            rate,
            self._prices,
            max_share=self.cfg.max_market_share,
            taken_week=self._others_taken(),
            chances=self._chances,
            by_type=self._by_type,
        )
        best = options[0] if options and options[0].capped_gems_per_hour > 0 else None
        current = self.switch.current
        here = next((o for o in options if o.slug == current), None)
        target = best
        if (
            best is not None
            and here is not None
            and here is not best
            and best.capped_gems_per_hour <= here.capped_gems_per_hour * (1 + self.cfg.hysteresis)
        ):
            target = here
        if target is not None:
            type(self)._claims[self.ctx.account_id] = {
                s.name: s.counted_week for s in target.stones if s.counted_week > 0
            }
        data: dict[str, Any] = {
            "reason": reason,
            "dry_run": self.cfg.dry_run,
            "acting": self._acting,
            "trainer_level": self._level,
            "current_hunt": current,
            "target": option_dict(target) if target else None,
            "here": option_dict(here) if here and here is not target else None,
            "options": [option_dict(o) for o in options[: self.cfg.preview]],
            "prices": len(self._prices),
            "degraded": list(self._degraded),
            "month_gems_24h": round(target.capped_gems_per_hour * 24 * 30, 1) if target else 0,
        }
        await self.ctx.actions.note("gems.plan", data)
        await self._go(target.slug if target else None, current, reason)

    def _season_hit(self, slug: str | None, kill: dict[str, Any]) -> bool:
        """O tipo do dia sazonal no abate é do ativo ou da espécie da hunt (como o banco calcula)."""
        season = str(kill.get("season") or "").upper()
        species = getattr(self.ctx.species, "species", None) or {}
        if not season or not species:
            return False
        ids = [kill.get("active_species_id")]
        hunt = self.ctx.catalog.hunts.get(slug) if self.ctx.catalog and slug else None
        if hunt is not None:
            ids.append(hunt.species_id)
        for sid in ids:
            sp = species.get(sid)
            if sp is not None and season in {str(t or "").upper() for t in (sp.type1, sp.type2)}:
                return True
        return False

    # --- quem o plano atende ------------------------------------------------------------

    def _planned(self) -> dict[str, Any] | None:
        """O pokémon para quem a hunt é escolhida: quem o team_train quer treinar, senão o ativo."""
        st = self.ctx.state
        target = st.mon(st.train_target) if st.train_target is not None else None
        return target or st.active_pokemon

    def _planned_level(self) -> int | None:
        lvl = (self._planned() or {}).get("level")
        return lvl if isinstance(lvl, int) else self.ctx.state.active_level

    def _max_hunt_level(self) -> int | None:
        """Teto de nível das hunts: o do treinador e, nos focos XP e Outland, o que o pokémon aguenta
        (a Outland é toda do mesmo nível; o teto vale para o plano do XP antes dela)."""
        top = self._level or None
        mon_level = self._planned_level()
        if self.cfg.objective in ("xp", "outland") and isinstance(mon_level, int):
            cap = mon_level + self.cfg.max_over_active
            top = min(top, cap) if top else cap
        return top

    def _model_rates(
        self, cat: Any, species: Any, season: str | None = None, compute: bool = True
    ) -> dict[str, float]:
        """Previsão do simulador de combate para o pokémon planejado (vazia se faltar dado)."""
        if not self.cfg.use_model:
            return {}
        if not hasattr(self, "_model"):
            # um por conta, guardado na classe: o reinício do plugin reaproveita o cache
            self._model = type(self)._models.setdefault(self.ctx.account_id, ModelRates())
        try:
            return self._model.rates(
                {s: (h.level, h.species_id) for s, h in cat.hunts.items()},
                self._planned(),
                getattr(species, "raw", {}) or {},
                getattr(cat, "rules", {}) or {},
                max_level=self._max_hunt_level(),
                season=season,
                compute=compute,
                shield=bool(season) and self.ctx.state.novice_shield(),
            )
        except Exception:  # o modelo nunca derruba o plano: cai no ritmo por nível
            self.ctx.log.exception("simulador de combate falhou")
            return {}

    def _model_missing(self) -> int:
        model = getattr(self, "_model", None)
        return model.missing if model is not None else 0

    def _warm_model(self, season: str | None) -> None:
        """Simula numa thread o que falta no cache e planeja de novo quando acabar (uma por vez)."""
        task = getattr(self, "_warm", None)
        if task is not None and not task.done():
            return
        cat, species = self.ctx.catalog, self.ctx.species

        async def run() -> None:
            try:
                await asyncio.to_thread(self._model_rates, cat, species, season, True)
                if season:
                    await asyncio.to_thread(self._model_rates, cat, species, None, True)
                await self._locked(lambda: self._plan("model_ready"))
            except asyncio.CancelledError:
                raise
            except Exception:
                self.ctx.log.exception("gems: aquecer o simulador falhou")

        self._warm = asyncio.get_running_loop().create_task(run())

    async def _plan_outland(
        self, reason: str, cat: Any, rate: dict[str, tuple[float, str]]
    ) -> None:
        """Foco Outland: a hunt da Outland de mais abates/h para o ativo (as gemas/h vão no plano)."""
        planned = (self._planned() or {}).get("id")
        unsafe = {s for s in cat.hunts if self.ctx.state.is_dangerous(planned, s, self.now())}
        rules = getattr(cat, "rules", None) or {}
        tier = current_tier(outland_tiers(rules), self.ctx.state.outland_tier)
        mult = tier.mult if tier else 1.0
        # o Loot Boost multiplica os drops raros por cima do tier (regras-do-jogo.md, Outland)
        loot = loot_mult(self.ctx.state.shop, rules, self.ctx.state.server_now(self.now()))
        options = outland_picks(
            cat.hunts, self._level, rate, self._outland_prices, mult * (loot or 1.0), skip=unsafe
        )
        if not options:  # antes do 150 (ou nada seguro lá): sobe de nível no plano do XP
            await self._plan_xp(reason, cat, rate, outland_locked=True)
            return
        best = options[0]
        current = self.switch.current
        here = next((o for o in options if o.slug == current), None)
        target = best
        if (
            here is not None
            and here is not best
            and best.kills_per_hour <= here.kills_per_hour * (1 + self.cfg.hysteresis)
        ):
            target = here
        await self.ctx.actions.note(
            "gems.plan",
            {
                "objective": "outland",
                "reason": reason,
                "dry_run": self.cfg.dry_run,
                "acting": self._acting,
                "trainer_level": self._level,
                "active_level": self.ctx.state.active_level,
                "current_hunt": current,
                "outland_tier": tier.number if tier else None,
                "tier_mult": mult,
                "loot_mult": loot,
                "bonuses": self._bonus_tags("outland", tier_mult=mult),
                "prices": dict(self._outland_prices),
                "target": outland_pick_dict(target),
                "here": outland_pick_dict(here) if here and here is not target else None,
                "options": [outland_pick_dict(o) for o in options[: self.cfg.preview]],
                "month_gems_24h": round(target.gems_per_hour * 24 * 30, 1),
                "degraded": list(self._degraded),
            },
        )
        await self._go(target.slug, current, reason)

    async def _plan_xp(
        self,
        reason: str,
        cat: Any,
        rate: dict[str, tuple[float, str]],
        *,
        outland_locked: bool = False,
    ) -> None:
        """Foco XP: a hunt de maior XP/h projetada (ritmo pelo nível do ativo × XP por abate).

        Perto do nível de evoluir e sem a pedra do tipo, a hunt que mais dropa essa pedra por hora
        (abates/h × chance pelo estágio do selvagem), até a pedra cair."""
        planned = (self._planned() or {}).get("id")
        unsafe = {s for s in cat.hunts if self.ctx.state.is_dangerous(planned, s, self.now())}
        options = [
            o
            for o in xp_options(
                cat,
                self._max_hunt_level() or self._level,
                rate,
                self._xp,
                xp_mult=trainer_xp_mult(
                    self.ctx.state.xp_bonus, self.ctx.state.server_now(self.now())
                ),
            )
            if o.slug not in unsafe
        ]
        options, prey = self._with_prey(cat, options)
        best = options[0] if options and options[0].xp_per_hour > 0 else None
        current = self.switch.current
        here = next((o for o in options if o.slug == current), None)
        target = best
        if (
            best is not None
            and here is not None
            and here is not best
            and best.xp_per_hour <= here.xp_per_hour * (1 + self.cfg.hysteresis)
        ):
            target = here
        stone_plan = await self._stone_target(cat, options)
        if stone_plan is not None:
            target = stone_plan[0]
        stone_data = stone_plan[1] if stone_plan else None
        if (stone_data or {}).get("stone") != self._seeking:
            self._seeking = (stone_data or {}).get("stone")
            if self._seeking:
                await self.ctx.actions.note("progress.stone_hunt", stone_data or {})
        await self.ctx.actions.note(
            "gems.plan",
            {
                "objective": "xp",
                "reason": reason,
                "dry_run": self.cfg.dry_run,
                "acting": self._acting,
                "trainer_level": self._level,
                "active_level": self.ctx.state.active_level,
                "current_hunt": current,
                "target": xp_option_dict(target) if target else None,
                "here": xp_option_dict(here) if here and here is not target else None,
                "options": [xp_option_dict(o) for o in options[: self.cfg.preview]],
                "stone_hunt": stone_data,
                "bonuses": self._bonus_tags("xp"),
                "prey": prey,
                "degraded": list(self._degraded),
                # foco Outland sem hunt da Outland alcançável: sobe de nível como no XP
                **({"outland_locked": True} if outland_locked else {}),
            },
        )
        await self._go(target.slug if target else None, current, reason)

    def _with_prey(
        self, cat: Any, options: list[XpOption]
    ) -> tuple[list[XpOption], dict[str, Any] | None]:
        """Publica o XP/h por espécie (o plugin prey escolhe por ele) e aplica o bônus do Prey de hoje
        nas hunts da espécie escolhida (estimativa: `weekly_model.prey_kph_mult`)."""
        by_species: dict[int, float] = {}
        for o in options:
            h = cat.hunts.get(o.slug)
            if h is not None and o.xp_per_hour > by_species.get(h.species_id, 0.0):
                by_species[h.species_id] = o.xp_per_hour
        self.ctx.state.xp_by_species = by_species
        now_ms = self.ctx.state.server_now(self.now()).timestamp() * 1000
        card = prey_card(self.ctx.state.automation, season_day(now_ms))
        mult = prey_kph_mult(card)
        if card is None or card.pick is None or mult == 1.0:
            return options, None
        boosted = [
            replace(o, kills_per_hour=o.kills_per_hour * mult, xp_per_hour=o.xp_per_hour * mult)
            if getattr(cat.hunts.get(o.slug), "species_id", None) == card.pick
            else o
            for o in options
        ]
        boosted.sort(key=lambda o: (-o.xp_per_hour, o.slug))
        info = {
            "species_id": card.pick,
            "bonus": card.bonus,
            "stars": card.stars,
            "mult": round(mult, 3),
        }
        return boosted, info

    def _bonus_tags(self, objective: str, tier_mult: float | None = None) -> list[dict[str, Any]]:
        """O que entrou no número do plano (etiquetas do card; docs/design/etiquetas-de-bonus.md)."""
        st = self.ctx.state
        season = st.season_type()
        return bonus_tags(
            objective=objective,
            xp_bonus=st.xp_bonus,
            shop=st.shop,
            rules=getattr(self.ctx.catalog, "rules", None),
            season=season,
            shield=st.novice_shield(),
            now=st.server_now(self.now()),
            tier_mult=tier_mult,
        )

    async def _stone_target(
        self, cat: Any, options: list[Any]
    ) -> tuple[Any, dict[str, Any]] | None:
        """(opção, dados) da busca da pedra de evolução, ou None se não precisa ou não há hunt."""
        if not (self.cfg.farm_stone and self.cfg.auto_evolve):
            return None
        missing = await self.progress.missing_stone(self.cfg.stone_lead_levels)
        if missing is None or self.ctx.species is None:
            return None
        stone, evo_lv = missing
        scored = []
        for o in options:
            h = cat.hunts.get(o.slug)
            if h is None:
                continue
            ch = stone_chance(self.ctx.species, h.species_id, stone, self._chances, self._by_type)
            if ch > 0:
                scored.append((o.kills_per_hour * ch, o.xp_per_hour, o, ch))
        if not scored:
            return None
        scored.sort(key=lambda x: (-x[0], -x[1], x[2].slug))
        sph, _, opt, ch = scored[0]
        data = {
            "stone": stone,
            "evolve_level": evo_lv,
            "active_level": self.ctx.state.active_level,
            "hunt": opt.slug,
            "name": opt.name,
            "chance": ch,
            "stones_per_hour": round(sph, 3),
            "hours_expected": round(1 / sph, 2),
            "options": [
                {"slug": o.slug, "name": o.name, "stones_per_hour": round(s, 3)}
                for s, _, o, _c in scored[:3]
            ],
        }
        return opt, data

    async def _go(self, slug: str | None, current: str | None, reason: str) -> None:
        if slug is None or slug == current:
            await self.switch.go(slug)
            return
        if getattr(self, "_warming", False) and current is not None:
            return  # espera o simulador: o plano completo vem logo (model_ready)
        if self._acting:
            await self.switch.go(slug)
        elif slug != self._would:
            self._would = slug
            await self.ctx.actions.note(
                "gems.would", {"action": "hunt.select", "input": {"slug": slug}, "reason": reason}
            )
