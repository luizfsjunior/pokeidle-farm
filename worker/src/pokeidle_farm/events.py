"""Eventos internos (formato nosso). Plugins só enxergam isto.

Ver docs/design/fase-2.md, seção "Eventos internos".
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from .catalog import ITEM_PRICES, ball_price
from .protocol.messages import (
    Battle,
    FieldInit,
    ServerMessage,
    StatePatch,
    UnknownMessage,
    Welcome,
)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Event(BaseModel):
    """Envelope imutável de todo evento interno."""

    model_config = ConfigDict(frozen=True)

    id: UUID = Field(default_factory=uuid4)
    account_id: UUID
    session_id: UUID
    type: str
    server_ts: datetime | None = None
    received_at: datetime = Field(default_factory=utcnow)
    data: dict[str, Any] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)

    def to_row(self) -> dict[str, Any]:
        """Linha para a tabela `events`."""
        return self.model_dump(mode="json")


# --- dados tipados por tipo de evento ---------------------------------------


class _Data(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Drop(_Data):
    name: str | None = None
    qty: int = 1  # `qtd` do jogo (fase 7)


class KillData(_Data):
    wild_name: str | None = None
    xp: int = 0
    xp_pokemon: int = 0
    gold: int = 0  # já inclui o gold_loot (ver docs/protocolo.md)
    gold_loot: int = 0
    loot_boost: bool = False
    gold_autosell: int = 0
    drops: list[Drop] = Field(default_factory=list)
    hunt_slug: str | None = None  # hunt atual no momento do abate (carimbada pelo tradutor)
    # pokémon ativo no abate: o ritmo de uma hunt cresce com o nível dele
    # (docs/design/ritmo-por-nivel.md)
    active_level: int | None = None
    active_species_id: int | None = None
    wave_seq: int | None = None  # onda de spawn do abate (estado.ondaSeq / combateOndaSeq)
    season: str | None = None  # tipo do dia sazonal no abate (estado.diaSazonal), se ainda valia
    # o corpo no chão: `slot` para o ball.throw e se é shiny (dos frames `campo`; captura-manual.md)
    slot: int | None = None
    shiny: bool = False


class CaptureAttemptData(_Data):
    ball_id: Any = None
    ball_price: int | None = None  # custo da bola, para o ouro líquido
    success: bool | None = None
    shiny: bool | None = None
    chance: float | None = None
    hunt_slug: str | None = None


class CapturedData(_Data):
    """Pokémon capturado (mesmo formato do simulador e das métricas)."""

    species: str | None = None
    species_id: int | None = None
    level: int | None = None
    shiny: bool | None = None
    potency: int | None = None
    quality: float | None = None
    ivs: dict[str, int] = Field(default_factory=dict)
    iv_sum: int = 0
    pokemon_id: Any = None
    to_depot: bool | None = None
    hunt_slug: str | None = None


class HuntChangedData(_Data):
    slug: str | None = None
    name: str | None = None
    switch_free_at: datetime | None = None  # trocaLivreEm: antes disso, outro hunt.select não vale


class RankCatchData(_Data):
    """Entrada no ranking semanal (Top Catch), do `topCatchNova`. Ver docs/design/tradutor-3b.md."""

    species_id: int | None = None
    week_start: str | None = None  # como o jogo manda: "2026-11-08" (domingo)
    week_species: int | None = None  # espécies diferentes na semana, já contando esta
    week_minute: int | None = None  # minutos desde o início da semana (desempate)
    scores: bool | None = None  # espécie nova na semana: contou ponto
    hunt_slug: str | None = None


class RankWeekData(_Data):
    """Espécies que já pontuaram na semana (resposta do `topcatch.pedir`)."""

    week_start: str | None = None
    week_species: int | None = None
    species: dict[str, int] = Field(default_factory=dict)  # chave da espécie -> minuto da semana


class RankBoardData(_Data):
    """Ranking do Top Catch da semana (`ranking` aba `capturas`): até o último premiado."""

    week_start: str | None = None
    rows: list[dict[str, Any]] = Field(default_factory=list)  # {nick, level, valor}


class MarketPricesData(_Data):
    """Médias de preço do Mercado (`market` aba `medias`, fase 7): por item, em gemas e ouro."""

    days: int | None = None
    # {item_id: {"orb": {"avg", "units"}, "gold": {"avg", "units"}}}
    prices: dict[str, dict[str, dict[str, Any]]] = Field(default_factory=dict)


class CatchUntilCaptureOffData(_Data):
    """O Lançar até Capturar passou de ligado para desligado (o servidor desliga na captura)."""

    hunt_slug: str | None = None


class WildFledData(_Data):
    name: str | None = None
    level: int | None = None
    shiny: bool | None = None


class WildSpawnedData(_Data):
    name: str | None = None
    level: int | None = None
    max_hp: int | None = None
    species_id: int | None = None


class LevelUpData(_Data):
    who: str | None = None
    level: int | None = None


class FieldInitData(_Data):
    slug: str | None = None
    map: str | None = None
    is_center: bool = False


class ItemConsumedData(_Data):
    """Poção ou revive gasto: o estoque de `estado.items` caiu (compra só faz subir)."""

    item_id: int
    qty: int
    unit_price: int
    hunt_slug: str | None = None


class GlobalShinyData(_Data):
    """Anúncio global de shiny capturado por qualquer jogador. Não é captura nossa."""

    nick: str | None = None
    species: str | None = None
    level: int | None = None
    species_id: int | None = None


class PokecenterData(_Data):
    reason: str | None = None


class StateSnapshotData(_Data):
    level: int | None = None
    hunt_slug: str | None = None
    items: dict[str, int] = Field(default_factory=dict)
    active_pokemon_id: Any = None
    balls: dict[str, int] = Field(default_factory=dict)
    gold: int | None = None
    automation: dict[str, Any] | None = None
    top_catch: dict[str, Any] | None = None
    in_center: bool | None = None  # estado.noCentro
    outland_tier: int | None = None  # estado.outlandTier (id 101+ ou degrau antigo 1–8)


# Campos do patch `estado` que vão para `data` (o patch inteiro fica no `raw`).
PATCH_FIELDS = {
    "xp": "xp",
    "gold": "gold",
    "level": "level",
    "balls": "balls",
    "huntSlug": "hunt_slug",
    "centroLivreEm": "centro_livre_em",
    "items": "items",
    "automation": "automation",
    "topCatch": "top_catch",
    "noCentro": "in_center",
    "outlandTier": "outland_tier",
}

# Mensagens de alto volume: viram evento no barramento, mas não são gravadas.
NOISE_TYPES = {
    "campo": "field.tick",
    "vivo": "keepalive",
    "chat": "chat",
    "chat.del": "chat",
    "chat.fixada": "chat",
}


def _qty(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 1


# Eventos que passam pelo barramento mas não são gravados.
# rank.board: ~100 linhas por resposta; o plugin rank grava só o resultado (rank.position).
# state.patch: o jogo manda um a cada poucos segundos e nada lê do banco (o perfil fica em
# account_profile); em 18/11 eram 270 mil linhas e 400 MB, 62% do banco.
# battle.cura: cada poção que o jogo aplica (~90 mil por dia com 4 contas); nada lê do banco, e o gasto
# com poções sai do item.consumed.
# wild_fled: cada selvagem que foge (~60 mil por dia com 4 contas); nada lê do banco.
# kill, item.consumed e capture_attempt não estão aqui: a telemetria soma por minuto em kill_minute
# (kill_minutes.py).
NOT_PERSISTED = frozenset(
    {
        "attack",
        "wild.spawned",
        "rank.board",
        "state.patch",
        "battle.cura",
        "wild_fled",
        *NOISE_TYPES.values(),
    }
)

# Ações cujo `action.sent` não é gravado: o lançamento de bola sai a cada abate (~63 mil por dia com
# 4 contas) e já fica contado em kill_minute pelo capture_attempt. O `action.blocked` continua gravado.
QUIET_ACTIONS = frozenset({"ball.throw"})


# campos do pokémon no `estado` que o simulador de combate usa
PROFILE_FIELDS = (
    "speciesId",
    "level",
    "xp",
    "hp",
    "maxHp",
    "ivs",
    "quality",
    "potencia",
    "shiny",
)


class Translator:
    """Traduz mensagens do jogo em eventos internos para uma sessão."""

    def __init__(self, account_id: UUID, session_id: UUID) -> None:
        self.account_id = account_id
        self.session_id = session_id
        self.server_offset: timedelta | None = None  # servidor − local
        # Hunt atual, para carimbar abates e capturas (as métricas agregam por hunt).
        self.hunt_slug: str | None = None
        # Último estoque de itens conhecido, para detectar consumo de poções e revives.
        self.items: dict[str, int] = {}
        # Última automação conhecida, para notar o Lançar até Capturar desligando.
        self.automation: dict[str, Any] | None = None
        # Pokémon da conta (id -> nível e espécie) e o ativo, para carimbar os abates.
        self.active_id: Any = None
        self.pokemon_levels: dict[Any, int] = {}
        self.pokemon_species: dict[Any, int] = {}
        self.wave_seq: int | None = None
        self.pokemon_profiles: dict[Any, dict[str, Any]] = {}
        # para o plano até o marco (progress.py): XP do treinador, bônus de XP e evento
        self.trainer_xp: float | None = None
        self.xp_bonus: dict[str, Any] | None = None
        self.xp_event: dict[str, Any] | None = None
        # dia sazonal ({tipo, fim}) e passe de batalha ({degrau, ultimo...}) do estado (camada 4)
        self.season: dict[str, Any] | None = None
        self.battle_pass: dict[str, Any] | None = None
        # estado.loja (boosts, medianaServidor do Shield do Novato...), juntado patch a patch
        self.shop: dict[str, Any] | None = None
        # shiny de cada mob no mapa (slot -> sh), dos frames `campo`; só em memória
        self.mobs_shiny: dict[Any, bool] = {}

    def _ev(self, type_: str, data: BaseModel | dict[str, Any], raw: dict[str, Any]) -> Event:
        now = utcnow()
        server_ts = now + self.server_offset if self.server_offset is not None else None
        payload = data.model_dump(mode="json") if isinstance(data, BaseModel) else data
        return Event(
            account_id=self.account_id,
            session_id=self.session_id,
            type=type_,
            server_ts=server_ts,
            received_at=now,
            data=payload,
            raw=raw,
        )

    def system(self, type_: str, data: dict[str, Any] | None = None) -> Event:
        """Evento gerado pelo próprio worker (conexão, queda, rejeição...)."""
        return self._ev(type_, data or {}, {})

    def translate(self, msg: ServerMessage, raw: dict[str, Any]) -> list[Event]:
        if isinstance(msg, Welcome):
            st = msg.estado
            if st.servidor_agora is not None:
                server_now = datetime.fromtimestamp(st.servidor_agora / 1000, UTC)
                self.server_offset = server_now - utcnow()
            self.hunt_slug = st.hunt_slug
            self.items = dict(st.items)
            self.automation = dict(st.automation) if isinstance(st.automation, dict) else None
            estado = raw.get("estado") or {}
            self.active_id = st.active_id
            self._track_pokemon(estado.get("pokemons"))
            self._track_progress(estado)
            return [
                self._ev(
                    "state.snapshot",
                    StateSnapshotData(
                        level=st.level,
                        hunt_slug=st.hunt_slug,
                        items=st.items,
                        active_pokemon_id=st.active_id,
                        balls=estado.get("balls") or {},
                        gold=estado.get("gold"),
                        automation=st.automation,
                        top_catch=estado.get("topCatch"),
                        in_center=estado.get("noCentro")
                        if isinstance(estado.get("noCentro"), bool)
                        else None,
                        outland_tier=estado.get("outlandTier")
                        if isinstance(estado.get("outlandTier"), int)
                        else None,
                    ),
                    # só o estado da conta; as tabelas do jogo (hunts, mercado...) não são gravadas
                    {"t": raw.get("t"), "estado": estado},
                )
            ]
        if isinstance(msg, StatePatch):
            data = self._patch_data(raw)
            return [
                self._ev("state.patch", data, raw),
                *self._consumed(data.get("items")),
                *self._automation_changed(data.get("automation")),
            ]
        if isinstance(msg, Battle):
            return [self._battle(ev.model_dump(by_alias=True)) for ev in msg.ev]
        if isinstance(msg, FieldInit):
            is_center = bool(raw.get("centro")) or msg.slug == "centro"
            if msg.slug and not is_center:
                self.hunt_slug = msg.slug
            self.mobs_shiny.clear()  # mapa novo, slots novos
            data = FieldInitData(slug=msg.slug, map=raw.get("mapa"), is_center=is_center)
            return [self._ev("field.init", data, raw)]
        if isinstance(msg, UnknownMessage):
            if msg.t == "campo":
                self._track_mobs(raw)
            if msg.t in NOISE_TYPES:
                return [self._ev(NOISE_TYPES[msg.t], {}, raw)]
            if msg.t == "topCatch":
                species = {}
                for item in raw.get("e") or []:
                    if isinstance(item, list | tuple) and len(item) >= 2:
                        species[str(item[0])] = item[1]
                data = RankWeekData(
                    week_start=raw.get("s"), week_species=raw.get("n"), species=species
                )
                return [self._ev("rank.week", data, raw)]
            if msg.t == "market" and raw.get("aba") == "medias":
                prices: dict[str, dict[str, dict[str, Any]]] = {}
                for item_id, by_currency in (raw.get("medias") or {}).items():
                    if not isinstance(by_currency, dict):
                        continue
                    entry = {
                        cur: {"avg": p.get("media"), "units": p.get("unidades")}
                        for cur, p in by_currency.items()
                        if cur in ("orb", "gold") and isinstance(p, dict)
                    }
                    if entry:
                        prices[str(item_id)] = entry
                days = raw.get("dias")
                data = MarketPricesData(days=days if isinstance(days, int) else None, prices=prices)
                return [self._ev("market.prices", data, raw)]
            if msg.t == "market":
                # outras abas do Mercado (criado, meus, item...): gravadas com o raw enquanto a
                # venda de pedras (fase 9) ainda está conferindo o formato
                return [self._ev("market.reply", {"aba": raw.get("aba")}, raw)]
            if msg.t == "ranking" and raw.get("aba") == "capturas":
                rows = [
                    {"nick": r.get("nick"), "level": r.get("level"), "valor": r.get("valor")}
                    for r in raw.get("linhas") or []
                    if isinstance(r, dict)
                ]
                data = RankBoardData(week_start=raw.get("semana"), rows=rows)
                return [self._ev("rank.board", data, raw)]
            if msg.t == "shiny.captura":
                pk = raw.get("pokemon") or {}
                data = GlobalShinyData(
                    nick=raw.get("nick"),
                    species=pk.get("nome"),
                    level=pk.get("level"),
                    species_id=pk.get("speciesId"),
                )
                return [self._ev("global.shiny_captured", data, raw)]
            if msg.t == "raid":
                # resposta do raid.info / raid.inscrever (app.js aoReceberRaid): edicao, eu, acao, recusa
                eu = raw.get("eu") if isinstance(raw.get("eu"), dict) else {}
                ed = raw.get("edicao") if isinstance(raw.get("edicao"), dict) else {}
                data = {
                    "edition": ed.get("id"),
                    "joined": bool(eu.get("inscrito")),
                    "action": raw.get("acao"),
                    "refusal": raw.get("recusa"),
                }
                return [self._ev("raid.info", data, raw)]
            return [self._ev("unknown", {"t": msg.t}, raw)]
        # SessionRenewed e GameError são tratados pela sessão (efeitos colaterais).
        return []

    def _track_mobs(self, raw: dict[str, Any]) -> None:
        """Os mobs vêm em delta: `sh` só quando muda (ou aparece); `fora[]` saiu do mapa."""
        for mob in raw.get("mobs") or []:
            if isinstance(mob, dict) and "sh" in mob and mob.get("s") is not None:
                self.mobs_shiny[mob["s"]] = bool(mob["sh"])
        for slot in raw.get("fora") or []:
            self.mobs_shiny.pop(slot, None)

    def _patch_data(self, raw: dict[str, Any]) -> dict[str, Any]:
        # O formato real é aninhado ({t, estado: {...}}); o plano (no topo) ainda é aceito.
        estado = raw.get("estado")
        src = estado if isinstance(estado, dict) else raw
        if src.get("huntSlug"):
            self.hunt_slug = src["huntSlug"]
        if src.get("activeId") is not None:
            self.active_id = src["activeId"]
        for key in ("combateOndaSeq", "ondaSeq"):
            if isinstance(src.get(key), int):
                self.wave_seq = src[key]
                break
        self._track_progress(src)
        changed = self._track_pokemon(src.get("pkMud"))
        self._drop_pokemon(src.get("pkFora"))
        if self.active_id is None and len(changed) == 1:
            self.active_id = changed[0]  # quem ganha XP a cada abate é o ativo
        data = {ours: src[theirs] for theirs, ours in PATCH_FIELDS.items() if theirs in src}
        data["pokemon_changed"] = [
            p.get("id") for p in src.get("pkMud") or [] if isinstance(p, dict)
        ]
        data["pokemon_removed"] = list(src.get("pkFora") or [])
        return data

    def _track_pokemon(self, pokemons: Any) -> list[Any]:
        ids = []
        for p in pokemons or []:
            if not isinstance(p, dict) or p.get("id") is None:
                continue
            ids.append(p["id"])
            if isinstance(p.get("level"), int):
                self.pokemon_levels[p["id"]] = p["level"]
            if isinstance(p.get("speciesId"), int):
                self.pokemon_species[p["id"]] = p["speciesId"]
            prof = self.pokemon_profiles.setdefault(p["id"], {})
            prof.update({k: p[k] for k in PROFILE_FIELDS if p.get(k) is not None})
            if "slot" in p:  # None = saiu da equipe
                prof["slot"] = p["slot"]
        return ids

    def _drop_pokemon(self, removed: Any) -> None:
        for pid in removed or []:
            self.pokemon_profiles.pop(pid, None)
            self.pokemon_levels.pop(pid, None)

    def team(self) -> list[dict[str, Any]]:
        """A equipe por slot: o perfil de cada membro (speciesId, level, ivs, quality...) com id e
        slot. O perfil inteiro serve ao simulador, que planeja a hunt para quem vai treinar."""
        out = []
        for pid, prof in self.pokemon_profiles.items():
            slot = prof.get("slot")
            if not isinstance(slot, int):
                continue
            out.append(
                {
                    **prof,
                    "id": pid,
                    "speciesId": prof.get("speciesId"),
                    "level": self.pokemon_levels.get(pid, prof.get("level")),
                    "slot": slot,
                    "hp": prof.get("hp"),
                    "maxHp": prof.get("maxHp"),
                }
            )
        return sorted(out, key=lambda p: p["slot"])

    def _track_progress(self, src: dict[str, Any]) -> None:
        if isinstance(src.get("xp"), int | float):
            self.trainer_xp = float(src["xp"])
        if isinstance(src.get("bonusXp"), dict):
            self.xp_bonus = src["bonusXp"]
        if "evento" in src:
            self.xp_event = src["evento"] if isinstance(src["evento"], dict) else None
        if isinstance(src.get("diaSazonal"), dict):
            self.season = src["diaSazonal"]
        if isinstance(src.get("passe"), dict):
            self.battle_pass = src["passe"]
        if isinstance(src.get("loja"), dict):
            self.shop = {**(self.shop or {}), **src["loja"]}

    def season_type(self) -> str | None:
        """O tipo do dia sazonal se ainda vale agora (relógio do servidor)."""
        s = self.season or {}
        end = s.get("fim")
        if not isinstance(s.get("tipo"), str) or not isinstance(end, int | float):
            return None
        now = utcnow() + (self.server_offset or timedelta(0))
        return s["tipo"].upper() if now.timestamp() * 1000 < end else None

    def active_profile(self) -> dict[str, Any] | None:
        """O pokémon ativo (campos de combate), com o nível mais recente."""
        prof = self.pokemon_profiles.get(self.active_id)
        if not prof:
            return None
        out = {**prof, "id": self.active_id}
        if self.active_id in self.pokemon_levels:
            out["level"] = self.pokemon_levels[self.active_id]
        return out

    def _consumed(self, items: Any) -> list[Event]:
        if not isinstance(items, dict):
            return []
        out = []
        for key, new in items.items():
            old = self.items.get(key)
            price = ITEM_PRICES.get(int(key)) if str(key).isdigit() else None
            if price and isinstance(old, int) and isinstance(new, int) and new < old:
                data = ItemConsumedData(
                    item_id=int(key), qty=old - new, unit_price=price, hunt_slug=self.hunt_slug
                )
                out.append(self._ev("item.consumed", data, {}))
        self.items.update(items)
        return out

    def _automation_changed(self, automation: Any) -> list[Event]:
        if not isinstance(automation, dict):
            return []
        before = self.automation
        self.automation = {**(before or {}), **automation}
        if before is None:
            return []  # sem welcome não se sabe o valor anterior
        if (
            before.get("autoBallAteCapturar") is True
            and automation.get("autoBallAteCapturar") is False
        ):
            data = CatchUntilCaptureOffData(hunt_slug=self.hunt_slug)
            return [self._ev("auto.catch_until_capture_off", data, {})]
        return []

    def _battle(self, ev: dict[str, Any]) -> Event:
        k = ev.get("k")
        if k == "morte":
            data = KillData(
                wild_name=ev.get("nome"),
                xp=int(ev.get("xpTreinador", ev.get("xp", 0)) or 0),
                xp_pokemon=int(ev.get("xpPokemon", 0) or 0),
                gold=int(ev.get("ouro", 0) or 0),
                gold_loot=int(ev.get("ouroLoot", 0) or 0),
                loot_boost=bool(ev.get("lootBoost", False)),
                gold_autosell=int(ev.get("ouroVendaAuto", 0) or 0),
                drops=[
                    Drop(name=d.get("nome"), qty=_qty(d.get("qtd")))
                    for d in ev.get("drops") or []
                    if isinstance(d, dict)
                ],
                hunt_slug=self.hunt_slug,
                active_level=self.pokemon_levels.get(self.active_id),
                active_species_id=self.pokemon_species.get(self.active_id),
                wave_seq=self.wave_seq,
                season=self.season_type(),
                slot=ev["slot"] if isinstance(ev.get("slot"), int) else None,
                shiny=bool(ev.get("shiny") or self.mobs_shiny.get(ev.get("slot"))),
            )
            return self._ev("kill", data, ev)
        if k == "bola":
            data = CaptureAttemptData(
                ball_id=ev.get("ballId"),
                ball_price=ball_price(ev.get("ballId")),
                success=ev.get("sucesso"),
                shiny=ev.get("shiny"),
                chance=ev.get("chance"),
                hunt_slug=self.hunt_slug,
            )
            return self._ev("capture_attempt", data, ev)
        if k == "capturado":
            # a captura vem daqui, não do `bola` com sucesso (que só vira capture_attempt)
            pk = ev.get("pokemon") or {}
            ivs = pk.get("ivs") or {}
            data = CapturedData(
                species=pk.get("nome"),
                species_id=pk.get("speciesId"),
                level=pk.get("level"),
                shiny=pk.get("shiny"),
                potency=pk.get("potencia"),
                quality=pk.get("quality"),
                ivs=ivs,
                iv_sum=sum(v for v in ivs.values() if isinstance(v, int)),
                pokemon_id=pk.get("id"),
                to_depot=ev.get("paraDepot"),
                hunt_slug=self.hunt_slug,
            )
            return self._ev("pokemon.captured", data, ev)
        if k == "hunt":
            if ev.get("slug"):
                self.hunt_slug = ev["slug"]
            free = ev.get("trocaLivreEm")
            data = HuntChangedData(
                slug=ev.get("slug"),
                name=ev.get("nome"),
                switch_free_at=(
                    datetime.fromtimestamp(free / 1000, UTC)
                    if isinstance(free, int | float)
                    else None
                ),
            )
            return self._ev("hunt.changed", data, ev)
        if k == "topCatchNova":
            data = RankCatchData(
                species_id=ev.get("sp"),
                week_start=ev.get("s"),
                week_species=ev.get("n"),
                week_minute=ev.get("m"),
                scores=ev.get("pontua"),
                hunt_slug=self.hunt_slug,
            )
            return self._ev("rank.catch", data, ev)
        if k == "fugiu":
            return self._ev(
                "wild_fled",
                WildFledData(name=ev.get("nome"), level=ev.get("level"), shiny=ev.get("shiny")),
                ev,
            )
        if k == "spawn":
            data = WildSpawnedData(
                name=ev.get("nome"),
                level=ev.get("level"),
                max_hp=ev.get("maxHp"),
                species_id=ev.get("speciesId"),
            )
            return self._ev("wild.spawned", data, ev)
        if k == "levelup":
            return self._ev("level_up", LevelUpData(who=ev.get("quem"), level=ev.get("level")), ev)
        if k == "centro":
            return self._ev("pokecenter", PokecenterData(reason=ev.get("motivo")), ev)
        if k == "ataque":
            return self._ev("attack", {"slot": ev.get("slot"), "hp": ev.get("hpAlvo")}, ev)
        if k == "aviso":
            # o texto do aviso diz por que o jogo recusou uma ação ("acesse o Depot no Centro
            # Pokemon de Cerulean"); antes ia só o tipo (docs/design/conta-v2.md, seção 2)
            return self._ev(
                "game.notice", {"msg": ev.get("msg"), "params": ev.get("params") or None}, ev
            )
        return self._ev(f"battle.{k}", {}, ev)
