from __future__ import annotations

import math
import random
import secrets
import string
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

try:
    from main import DRUGS, NYC_NEIGHBORHOODS, PLAYER_LOOKS, PLAYER_STYLES, TRANSIT_MODES, clamp, money, score_title
except ModuleNotFoundError:  # pragma: no cover - package import path
    from codex_authwars.main import DRUGS, NYC_NEIGHBORHOODS, PLAYER_LOOKS, PLAYER_STYLES, TRANSIT_MODES, clamp, money, score_title


MAX_ROOM_DAY = 14
ACTIONS_PER_DAY = 3
ROOM_IDLE_TTL = 60 * 60 * 8
ROOM_FEED_LIMIT = 36
BURNER_LIMIT = 48
DEFAULT_DISTRICTS = NYC_NEIGHBORHOODS[:12]
TRANSIT_BY_KEY = {mode.key: mode for mode in TRANSIT_MODES}
DRUG_BY_NAME = {drug.name: drug for drug in DRUGS}
ROOM_CODE_ALPHABET = string.ascii_uppercase + string.digits


class RoomActionError(ValueError):
    pass


def normalize_room_code(raw: str) -> str:
    text = "".join(ch for ch in raw.upper() if ch.isalnum())
    return text[:6]


def text_seed(*parts: object) -> int:
    total = 0x9E3779B185EBCA87
    for part in parts:
        for ch in str(part):
            total ^= ord(ch) + 0x9E3779B97F4A7C15 + ((total << 6) & ((1 << 64) - 1)) + (total >> 2)
    return total & ((1 << 64) - 1)


def clamp_int(value: int, low: int, high: int) -> int:
    return int(clamp(value, low, high))


def player_starts(alias: str, style: str, look: str, home: str, player_id: str, host: bool) -> "OnlinePlayer":
    player = OnlinePlayer(
        id=player_id,
        alias=alias,
        style=style,
        look=look,
        home=home,
        district=home,
        cash=2500,
        debt=4200,
        health=100,
        heat=10,
        capacity=90,
        inventory={drug.name: 0 for drug in DRUGS},
        actions_left=ACTIONS_PER_DAY,
        ended_day=False,
        host=host,
        online=True,
        last_action="Waiting for the night to start.",
    )
    if style == "Ghost":
        player.heat = clamp_int(player.heat - 4, 0, 100)
    elif style == "Mule":
        player.capacity += 18
    elif style == "Talker":
        player.cash += 500
    elif style == "Wheelman":
        player.cash += 150
    return player


def random_room_code() -> str:
    return "".join(secrets.choice(ROOM_CODE_ALPHABET) for _ in range(6))


@dataclass
class BurnerMessage:
    speaker: str
    body: str
    kind: str
    stamp: str


@dataclass
class RoomWire:
    spotlight: str
    hot_drug: str
    cold_drug: str
    headline: str
    blurb: str
    tip: str


@dataclass
class TradeOffer:
    offer_id: int
    seller_id: str
    drug_name: str
    qty: int
    unit_price: int
    created_day: int


@dataclass(frozen=True)
class ActionSnapshot:
    cash: int
    debt: int
    health: int
    heat: int
    capacity: int
    used_space: int
    net_worth: int
    district: str
    day: int


@dataclass
class OnlinePlayer:
    id: str
    alias: str
    style: str
    look: str
    home: str
    district: str
    cash: int
    debt: int
    health: int
    heat: int
    capacity: int
    inventory: dict[str, int]
    actions_left: int
    ended_day: bool
    host: bool = False
    online: bool = True
    last_action: str = ""

    def used_space(self) -> int:
        return sum(self.inventory.values())

    def free_space(self) -> int:
        return max(0, self.capacity - self.used_space())

    def inventory_value(self, room: "RoomState") -> int:
        return sum(room.price_for(self.district, drug_name) * qty for drug_name, qty in self.inventory.items() if qty > 0)

    def net_worth(self, room: "RoomState") -> int:
        return self.cash + self.inventory_value(room) - self.debt


@dataclass
class RoomState:
    code: str
    seed: int
    host_id: str
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    phase: str = "lobby"
    day: int = 0
    max_day: int = MAX_ROOM_DAY
    players: dict[str, OnlinePlayer] = field(default_factory=dict)
    feed: deque[str] = field(default_factory=lambda: deque(maxlen=ROOM_FEED_LIMIT))
    burner: deque[BurnerMessage] = field(default_factory=lambda: deque(maxlen=BURNER_LIMIT))
    wire: RoomWire | None = None
    rumor_multipliers: dict[str, float] = field(default_factory=dict)
    district_traits: dict[str, tuple[str, str]] = field(default_factory=dict)
    offers: dict[int, TradeOffer] = field(default_factory=dict)
    next_offer_id: int = 1

    def touch(self) -> None:
        self.updated_at = time.time()

    def rng(self, *parts: object) -> random.Random:
        return random.Random(text_seed(self.seed, self.day, self.code, *parts))

    def is_idle(self) -> bool:
        return time.time() - self.updated_at > ROOM_IDLE_TTL

    def push_feed(self, line: str) -> None:
        self.feed.appendleft(line)
        self.touch()

    def push_burner(self, speaker: str, body: str, kind: str = "chat") -> None:
        stamp = f"D{max(1, self.day):02d}"
        self.burner.appendleft(BurnerMessage(speaker=speaker, body=body[:180], kind=kind, stamp=stamp))
        self.touch()

    def ensure_traits(self) -> None:
        if self.district_traits:
            return
        for district in DEFAULT_DISTRICTS:
            rng = self.rng("trait", district)
            picks = [drug.name for drug in DRUGS]
            cheap = picks[rng.randrange(len(picks))]
            hot = picks[(picks.index(cheap) + 2 + rng.randrange(len(picks) - 1)) % len(picks)]
            self.district_traits[district] = cheap, hot

    def price_for(self, district: str, drug_name: str) -> int:
        self.ensure_traits()
        drug = DRUG_BY_NAME[drug_name]
        cheap, hot = self.district_traits[district]
        rng = self.rng("market", district, drug_name)
        curve = 0.22 + (rng.random() * 0.95)
        price = drug.low + int((drug.high - drug.low) * curve)

        if drug_name == cheap:
            price = int(price * 0.78)
        if drug_name == hot:
            price = int(price * 1.25)

        if self.wire:
            if district == self.wire.spotlight and drug_name == self.wire.hot_drug:
                price = int(price * 1.18)
            if drug_name == self.wire.hot_drug:
                price = int(price * 1.14)
            if drug_name == self.wire.cold_drug:
                price = int(price * 0.74)

        price = int(price * self.rumor_multipliers.get(drug_name, 1.0))
        return clamp_int(price, max(18, drug.low // 2), drug.high * 6)


def snapshot_player(player: OnlinePlayer, room: RoomState) -> ActionSnapshot:
    return ActionSnapshot(
        cash=player.cash,
        debt=player.debt,
        health=player.health,
        heat=player.heat,
        capacity=player.capacity,
        used_space=player.used_space(),
        net_worth=player.net_worth(room),
        district=player.district,
        day=room.day,
    )


class MultiplayerEngine:
    def __init__(self) -> None:
        self.rooms: dict[str, RoomState] = {}

    def cleanup_idle_rooms(self) -> None:
        stale = [code for code, room in self.rooms.items() if room.is_idle()]
        for code in stale:
            self.rooms.pop(code, None)

    def create_or_join_room(
        self,
        *,
        room_code: str,
        alias: str,
        style: str,
        look: str,
        home: str,
        resume_player_id: str | None = None,
    ) -> tuple[RoomState, str, bool]:
        code = normalize_room_code(room_code) or random_room_code()
        room = self.rooms.get(code)
        if room is None:
            player_id = resume_player_id or secrets.token_hex(8)
            room = RoomState(code=code, seed=text_seed(code, time.time_ns()), host_id=player_id)
            room.players[player_id] = player_starts(alias, style, look, home, player_id, host=True)
            room.push_feed(f"{alias} opened room {code}.")
            room.push_burner("system", f"{alias} cracked the burner and opened room {code}.", kind="system")
            self.rooms[code] = room
            return room, player_id, False

        if resume_player_id and resume_player_id in room.players:
            player = room.players[resume_player_id]
            player.alias = alias
            player.style = style
            player.look = look
            player.home = home
            player.online = True
            room.push_feed(f"{player.alias} reconnected.")
            return room, resume_player_id, True

        if room.phase != "lobby":
            raise RoomActionError("That room is already running. Use your saved burner to reconnect.")
        if len(room.players) >= 6:
            raise RoomActionError("That room is full.")

        player_id = secrets.token_hex(8)
        room.players[player_id] = player_starts(alias, style, look, home, player_id, host=False)
        room.push_feed(f"{alias} joined room {code}.")
        room.push_burner("system", f"{alias} stepped into the room.", kind="system")
        room.touch()
        return room, player_id, False

    def disconnect(self, room_code: str, player_id: str) -> None:
        room = self.rooms.get(room_code)
        if room is None or player_id not in room.players:
            return
        room.players[player_id].online = False
        room.touch()

    def start_game(self, room_code: str, player_id: str) -> None:
        room = self.require_room(room_code)
        if room.phase != "lobby":
            raise RoomActionError("This room already started.")
        if player_id != room.host_id:
            raise RoomActionError("Only the host can start the room.")
        room.phase = "live"
        room.day = 1
        room.rumor_multipliers.clear()
        room.wire = self.roll_wire(room)
        for player in room.players.values():
            player.actions_left = ACTIONS_PER_DAY
            player.ended_day = False
            player.last_action = "Night one. Move fast."
        room.push_feed(f"Night {room.day} started in {room.wire.spotlight}.")
        room.push_burner("wire", room.wire.headline, kind="wire")

    def require_room(self, room_code: str) -> RoomState:
        room = self.rooms.get(normalize_room_code(room_code))
        if room is None:
            raise RoomActionError("Room not found.")
        return room

    def require_player(self, room: RoomState, player_id: str) -> OnlinePlayer:
        player = room.players.get(player_id)
        if player is None:
            raise RoomActionError("Player not found in room.")
        return player

    def roll_wire(self, room: RoomState) -> RoomWire:
        room.ensure_traits()
        rng = room.rng("wire", room.day)
        spotlight = DEFAULT_DISTRICTS[rng.randrange(len(DEFAULT_DISTRICTS))]
        hot = DRUGS[rng.randrange(len(DRUGS))].name
        cold = DRUGS[(DRUGS.index(DRUG_BY_NAME[hot]) + 2 + rng.randrange(len(DRUGS) - 1)) % len(DRUGS)].name
        cheap, district_hot = room.district_traits[spotlight]
        headlines = [
            f"{spotlight} leans wild and {hot} starts barking.",
            f"Eyes cut toward {spotlight}; {hot} is getting loud.",
            f"{spotlight} is breathing hard and {hot} is catching heat.",
        ]
        blurbs = [
            f"{spotlight} runs {cheap} cheap, {district_hot} hot, and {cold} gets treated cold.",
            f"The block says move quiet in {spotlight}. {hot} pays. {cold} is dead weight.",
            f"Nobody blinks twice in {spotlight} tonight. {hot} flies and {cold} drags.",
        ]
        tips = [
            "Use the burner to shove the market or hit a rival.",
            "Cash only matters if you can carry it into tomorrow.",
            "Three actions vanish fast. Trade, ride, or weaponize the phone.",
        ]
        return RoomWire(
            spotlight=spotlight,
            hot_drug=hot,
            cold_drug=cold,
            headline=headlines[rng.randrange(len(headlines))],
            blurb=blurbs[rng.randrange(len(blurbs))],
            tip=tips[rng.randrange(len(tips))],
        )

    def mood_for(self, room: RoomState, district: str, drug_name: str) -> str:
        price = room.price_for(district, drug_name)
        drug = DRUG_BY_NAME[drug_name]
        if price <= (drug.low + ((drug.high - drug.low) * 0.35)):
            return "CHEAP"
        if price >= (drug.low + ((drug.high - drug.low) * 0.75)):
            return "HOT"
        return "FAIR"

    def reserved_qty(
        self,
        room: RoomState,
        seller_id: str,
        drug_name: str,
        *,
        exclude_offer_id: int | None = None,
    ) -> int:
        total = 0
        for offer in room.offers.values():
            if offer.seller_id != seller_id or offer.drug_name != drug_name:
                continue
            if exclude_offer_id is not None and offer.offer_id == exclude_offer_id:
                continue
            total += offer.qty
        return total

    def available_inventory(
        self,
        room: RoomState,
        player: OnlinePlayer,
        drug_name: str,
        *,
        exclude_offer_id: int | None = None,
    ) -> int:
        return max(0, player.inventory.get(drug_name, 0) - self.reserved_qty(room, player.id, drug_name, exclude_offer_id=exclude_offer_id))

    def clear_trade_offers(self, room: RoomState, reason: str) -> None:
        count = len(room.offers)
        if count <= 0:
            return
        room.offers.clear()
        summary = f"{reason} {count} open offer{'s' if count != 1 else ''} came off the board."
        room.push_feed(summary)
        room.push_burner("system", summary, kind="trade")

    def trade_buy(self, room: RoomState, player: OnlinePlayer, drug_name: str, qty: int) -> None:
        if qty <= 0:
            raise RoomActionError("Pick a quantity above zero.")
        price = room.price_for(player.district, drug_name)
        total = price * qty
        if qty > player.free_space():
            raise RoomActionError("You do not have enough stash space.")
        if total > player.cash:
            raise RoomActionError("Not enough cash for that run.")
        player.cash -= total
        player.inventory[drug_name] += qty
        player.heat = clamp_int(player.heat + 1 + (qty // 8), 0, 100)
        player.last_action = f"Bought {qty} {drug_name} in {player.district}."
        room.push_feed(f"{player.alias} bought {qty} {drug_name} in {player.district} for {money(total)}.")

    def trade_sell(self, room: RoomState, player: OnlinePlayer, drug_name: str, qty: int) -> None:
        if qty <= 0 or qty > self.available_inventory(room, player, drug_name):
            raise RoomActionError("You do not have that much to move.")
        price = room.price_for(player.district, drug_name)
        total = price * qty
        player.cash += total
        player.inventory[drug_name] -= qty
        player.heat = clamp_int(player.heat + (qty // 10), 0, 100)
        player.last_action = f"Sold {qty} {drug_name} in {player.district}."
        room.push_feed(f"{player.alias} sold {qty} {drug_name} in {player.district} for {money(total)}.")

    def travel(self, room: RoomState, player: OnlinePlayer, district: str, ride_key: str) -> None:
        if district not in DEFAULT_DISTRICTS:
            raise RoomActionError("That neighborhood is off the board.")
        if district == player.district:
            raise RoomActionError("You are already there.")
        mode = TRANSIT_BY_KEY.get(ride_key)
        if mode is None:
            raise RoomActionError("Unknown ride.")
        fare = mode.fare
        if player.style == "Wheelman":
            fare = max(0, fare - 4)
        if fare > player.cash:
            raise RoomActionError("You do not have enough cash for that ride.")
        player.cash -= fare
        player.district = district
        player.heat = clamp_int(player.heat + mode.heat_delta, 0, 100)
        player.health = clamp_int(player.health + mode.health_delta, 1, 100)
        player.last_action = f"Took {mode.label} to {district}."
        room.push_feed(f"{player.alias} took {mode.label} to {district} for {money(fare)}.")

    def run_rumor(self, room: RoomState, player: OnlinePlayer, drug_name: str, mode: str) -> None:
        if drug_name not in DRUG_BY_NAME:
            raise RoomActionError("Unknown product.")
        if mode not in {"hot", "cold"}:
            raise RoomActionError("Unknown rumor push.")
        factor = 1.16 if mode == "hot" else 0.84
        room.rumor_multipliers[drug_name] = room.rumor_multipliers.get(drug_name, 1.0) * factor
        player.heat = clamp_int(player.heat + 2, 0, 100)
        player.last_action = f"Pushed a {mode} rumor on {drug_name}."
        room.push_feed(f"{player.alias} blasted the burner: {drug_name} is {'on fire' if mode == 'hot' else 'washed out'}.")
        room.push_burner(player.alias, f"{drug_name} is {'moving hard' if mode == 'hot' else 'dying out'}.", kind="rumor")

    def spike_heat(self, room: RoomState, player: OnlinePlayer, target_id: str) -> None:
        if target_id == player.id:
            raise RoomActionError("Pick somebody else.")
        target = self.require_player(room, target_id)
        target.heat = clamp_int(target.heat + 6, 0, 100)
        player.heat = clamp_int(player.heat + 3, 0, 100)
        player.last_action = f"Put heat on {target.alias}."
        target.last_action = f"Somebody put heat on {target.alias}."
        room.push_feed(f"{player.alias} burned a line on {target.alias}. Heat climbs.")
        room.push_burner("system", f"Street whisper: somebody just put a badge on {target.alias}.", kind="system")

    def gift_cash(self, room: RoomState, player: OnlinePlayer, target_id: str, amount: int) -> None:
        if amount <= 0:
            raise RoomActionError("Pick a cash amount above zero.")
        target = self.require_player(room, target_id)
        if target_id == player.id:
            raise RoomActionError("Do not gift cash to yourself.")
        if amount > player.cash:
            raise RoomActionError("You do not have that much cash.")
        player.cash -= amount
        target.cash += amount
        player.last_action = f"Sent {money(amount)} to {target.alias}."
        target.last_action = f"Received {money(amount)} from {player.alias}."
        room.push_feed(f"{player.alias} floated {money(amount)} to {target.alias}.")

    def gift_drug(self, room: RoomState, player: OnlinePlayer, target_id: str, drug_name: str, qty: int) -> None:
        if qty <= 0:
            raise RoomActionError("Pick a quantity above zero.")
        target = self.require_player(room, target_id)
        if target_id == player.id:
            raise RoomActionError("Do not hand your own bag back to yourself.")
        if qty > self.available_inventory(room, player, drug_name):
            raise RoomActionError("You do not have that much product.")
        if qty > target.free_space():
            raise RoomActionError("Target does not have the stash space.")
        player.inventory[drug_name] -= qty
        target.inventory[drug_name] += qty
        player.last_action = f"Dropped {qty} {drug_name} to {target.alias}."
        target.last_action = f"Received {qty} {drug_name} from {player.alias}."
        room.push_feed(f"{player.alias} passed {qty} {drug_name} to {target.alias}.")

    def create_sale_offer(self, room: RoomState, player: OnlinePlayer, drug_name: str, qty: int, unit_price: int) -> None:
        if drug_name not in DRUG_BY_NAME:
            raise RoomActionError("Unknown product.")
        if qty <= 0:
            raise RoomActionError("Pick a quantity above zero.")
        if unit_price <= 0:
            raise RoomActionError("Pick a price above zero.")
        if qty > self.available_inventory(room, player, drug_name):
            raise RoomActionError("You do not have that much free product to list.")
        offer_id = room.next_offer_id
        room.next_offer_id += 1
        room.offers[offer_id] = TradeOffer(
            offer_id=offer_id,
            seller_id=player.id,
            drug_name=drug_name,
            qty=qty,
            unit_price=unit_price,
            created_day=room.day,
        )
        player.heat = clamp_int(player.heat + 1, 0, 100)
        player.last_action = f"Listed {qty} {drug_name} at {money(unit_price)} each."
        room.push_feed(f"{player.alias} listed {qty} {drug_name} at {money(unit_price)} each in {player.district}.")
        room.push_burner(player.alias, f"Selling {drug_name} at {money(unit_price)} a piece in {player.district}.", kind="trade")

    def accept_sale_offer(self, room: RoomState, player: OnlinePlayer, offer_id: int, qty: int) -> None:
        offer = room.offers.get(offer_id)
        if offer is None:
            raise RoomActionError("That offer is gone.")
        if qty <= 0:
            raise RoomActionError("Pick a quantity above zero.")
        if qty > offer.qty:
            raise RoomActionError("That offer does not have that much left.")
        if offer.seller_id == player.id:
            raise RoomActionError("You already own that offer.")

        seller = self.require_player(room, offer.seller_id)
        if not seller.online:
            raise RoomActionError("That seller is offline right now.")
        if seller.district != player.district:
            raise RoomActionError("You need to be in the same district as the seller.")
        if qty > self.available_inventory(room, seller, offer.drug_name, exclude_offer_id=offer.offer_id):
            raise RoomActionError("Seller no longer has that much free product.")

        total = offer.unit_price * qty
        if total > player.cash:
            raise RoomActionError("You do not have enough cash for that buy.")
        if qty > player.free_space():
            raise RoomActionError("You do not have enough stash space.")

        player.cash -= total
        seller.cash += total
        seller.inventory[offer.drug_name] -= qty
        player.inventory[offer.drug_name] += qty
        player.heat = clamp_int(player.heat + 1 + (qty // 8), 0, 100)
        seller.heat = clamp_int(seller.heat + (qty // 10), 0, 100)
        player.last_action = f"Bought {qty} {offer.drug_name} from {seller.alias}."
        seller.last_action = f"Sold {qty} {offer.drug_name} to {player.alias}."
        offer.qty -= qty
        if offer.qty <= 0:
            room.offers.pop(offer.offer_id, None)
        room.push_feed(f"{player.alias} bought {qty} {offer.drug_name} from {seller.alias} for {money(total)}.")
        room.push_burner("system", f"{player.alias} and {seller.alias} closed a hand-to-hand on {qty} {offer.drug_name}.", kind="trade")

    def cancel_sale_offer(self, room: RoomState, player: OnlinePlayer, offer_id: int) -> None:
        offer = room.offers.get(offer_id)
        if offer is None:
            raise RoomActionError("That offer is already gone.")
        if offer.seller_id != player.id:
            raise RoomActionError("Only the seller can pull that offer.")
        room.offers.pop(offer_id, None)
        player.last_action = f"Pulled offer #{offer_id} for {offer.qty} {offer.drug_name}."
        room.push_feed(f"{player.alias} pulled {offer.qty} {offer.drug_name} off the exchange.")
        room.push_burner("system", f"{player.alias} pulled a sale offer off the board.", kind="trade")

    def end_turn(self, room: RoomState, player: OnlinePlayer) -> None:
        player.ended_day = True
        player.last_action = "Locked the burner and waited for the next day."
        room.push_feed(f"{player.alias} is done for the night.")

    def advance_day_if_ready(self, room: RoomState) -> None:
        if room.phase != "live":
            return
        if any(player.online and not player.ended_day and player.actions_left > 0 for player in room.players.values()):
            return

        if room.day >= room.max_day:
            self.clear_trade_offers(room, "Final bell closed the exchange.")
            room.phase = "finished"
            room.push_feed("The month is done. Count the money.")
            room.push_burner("wire", "Final bell. Stack check.", kind="wire")
            return

        self.clear_trade_offers(room, "New day sweep hit the exchange.")
        room.day += 1
        room.rumor_multipliers.clear()
        room.wire = self.roll_wire(room)
        for player in room.players.values():
            player.debt = math.ceil(player.debt * 1.07)
            player.health = clamp_int(player.health + 4, 1, 100)
            player.heat = clamp_int(player.heat - 5, 0, 100)
            player.actions_left = ACTIONS_PER_DAY
            player.ended_day = False
            player.last_action = f"Day {room.day} opened in {player.district}."
        room.push_feed(f"Day {room.day} opened. Spotlight on {room.wire.spotlight}.")
        room.push_burner("wire", room.wire.headline, kind="wire")

    def apply_action(self, room_code: str, player_id: str, payload: dict[str, Any]) -> None:
        room = self.require_room(room_code)
        player = self.require_player(room, player_id)
        if room.phase == "finished":
            raise RoomActionError("The month is over.")
        if room.phase != "live":
            raise RoomActionError("The room is not live yet.")

        action = str(payload.get("action", "")).strip().lower()
        if action == "cancel_offer":
            self.cancel_sale_offer(room, player, int(payload.get("offerId", 0)))
            return

        if player.ended_day:
            raise RoomActionError("You already ended your day.")

        if action == "end_day":
            self.end_turn(room, player)
            self.advance_day_if_ready(room)
            return

        if player.actions_left <= 0:
            raise RoomActionError("You are out of actions. End your day and wait for the room.")

        before = snapshot_player(player, room)
        if action == "buy":
            self.trade_buy(room, player, str(payload.get("drug", "")), int(payload.get("qty", 0)))
        elif action == "sell":
            self.trade_sell(room, player, str(payload.get("drug", "")), int(payload.get("qty", 0)))
        elif action == "travel":
            self.travel(room, player, str(payload.get("district", "")), str(payload.get("ride", "")))
        elif action == "rumor":
            self.run_rumor(room, player, str(payload.get("drug", "")), str(payload.get("mode", "")))
        elif action == "heat":
            self.spike_heat(room, player, str(payload.get("target", "")))
        elif action == "gift_cash":
            self.gift_cash(room, player, str(payload.get("target", "")), int(payload.get("amount", 0)))
        elif action == "gift_drug":
            self.gift_drug(room, player, str(payload.get("target", "")), str(payload.get("drug", "")), int(payload.get("qty", 0)))
        elif action == "offer_sale":
            self.create_sale_offer(room, player, str(payload.get("drug", "")), int(payload.get("qty", 0)), int(payload.get("unitPrice", 0)))
        elif action == "accept_offer":
            self.accept_sale_offer(room, player, int(payload.get("offerId", 0)), int(payload.get("qty", 0)))
        else:
            raise RoomActionError("Unknown action.")

        player.actions_left = max(0, player.actions_left - 1)
        if player.actions_left == 0:
            player.ended_day = True

        after = snapshot_player(player, room)
        delta_bits: list[str] = []
        if after.cash != before.cash:
            delta_bits.append(f"cash {'+' if after.cash > before.cash else ''}{after.cash - before.cash}")
        if after.debt != before.debt:
            delta_bits.append(f"debt {'+' if after.debt > before.debt else ''}{after.debt - before.debt}")
        if after.health != before.health:
            delta_bits.append(f"hp {'+' if after.health > before.health else ''}{after.health - before.health}")
        if after.heat != before.heat:
            delta_bits.append(f"heat {'+' if after.heat > before.heat else ''}{after.heat - before.heat}")
        if after.district != before.district:
            delta_bits.append(f"to {after.district}")
        room.push_burner("system", f"{player.alias}: {player.last_action} {' | '.join(delta_bits[:3])}".strip(), kind="system")
        self.advance_day_if_ready(room)

    def chat(self, room_code: str, player_id: str, body: str) -> None:
        room = self.require_room(room_code)
        player = self.require_player(room, player_id)
        cleaned = " ".join(body.split()).strip()
        if not cleaned:
            raise RoomActionError("Message is empty.")
        room.push_burner(player.alias, cleaned[:180], kind="chat")
        room.touch()

    def lobby_snapshot(self, room: RoomState, viewer_id: str) -> dict[str, Any]:
        viewer = self.require_player(room, viewer_id)
        return {
            "roomCode": room.code,
            "phase": room.phase,
            "day": room.day,
            "maxDay": room.max_day,
            "hostId": room.host_id,
            "you": {
                "id": viewer.id,
                "alias": viewer.alias,
                "style": viewer.style,
                "look": viewer.look,
                "home": viewer.home,
                "host": viewer.host,
            },
            "players": [
                {
                    "id": player.id,
                    "alias": player.alias,
                    "style": player.style,
                    "look": player.look,
                    "home": player.home,
                    "online": player.online,
                    "host": player.host,
                }
                for player in room.players.values()
            ],
            "feed": list(room.feed),
            "burner": [message.__dict__ for message in room.burner],
            "options": {
                "styles": list(PLAYER_STYLES.items()),
                "looks": PLAYER_LOOKS,
                "districts": DEFAULT_DISTRICTS,
                "rides": [{"key": mode.key, "label": mode.label, "detail": mode.detail, "fare": mode.fare} for mode in TRANSIT_MODES],
                "drugs": [drug.name for drug in DRUGS],
            },
            "offers": [],
            "canStart": viewer.id == room.host_id and len(room.players) >= 1,
        }

    def snapshot(self, room_code: str, viewer_id: str) -> dict[str, Any]:
        room = self.require_room(room_code)
        viewer = self.require_player(room, viewer_id)
        if room.phase == "lobby":
            return self.lobby_snapshot(room, viewer_id)

        market = [
            {
                "name": drug.name,
                "price": room.price_for(viewer.district, drug.name),
                "mood": self.mood_for(room, viewer.district, drug.name),
                "owned": viewer.inventory.get(drug.name, 0),
                "available": self.available_inventory(room, viewer, drug.name),
                "reserved": self.reserved_qty(room, viewer.id, drug.name),
                "flavor": drug.flavor,
            }
            for drug in DRUGS
        ]
        players = sorted(
            room.players.values(),
            key=lambda item: item.net_worth(room),
            reverse=True,
        )
        offers = sorted(room.offers.values(), key=lambda item: (item.drug_name, item.unit_price, item.offer_id))
        return {
            "roomCode": room.code,
            "phase": room.phase,
            "day": room.day,
            "maxDay": room.max_day,
            "hostId": room.host_id,
            "wire": {
                "spotlight": room.wire.spotlight if room.wire else "",
                "hotDrug": room.wire.hot_drug if room.wire else "",
                "coldDrug": room.wire.cold_drug if room.wire else "",
                "headline": room.wire.headline if room.wire else "",
                "blurb": room.wire.blurb if room.wire else "",
                "tip": room.wire.tip if room.wire else "",
            },
            "you": {
                "id": viewer.id,
                "alias": viewer.alias,
                "style": viewer.style,
                "look": viewer.look,
                "home": viewer.home,
                "district": viewer.district,
                "cash": viewer.cash,
                "debt": viewer.debt,
                "health": viewer.health,
                "heat": viewer.heat,
                "capacity": viewer.capacity,
                "usedSpace": viewer.used_space(),
                "freeSpace": viewer.free_space(),
                "actionsLeft": viewer.actions_left,
                "endedDay": viewer.ended_day,
                "netWorth": viewer.net_worth(room),
                "rankTitle": score_title(viewer.net_worth(room)),
                "host": viewer.host,
                "inventory": [
                    {
                        "name": name,
                        "qty": qty,
                        "availableQty": self.available_inventory(room, viewer, name),
                        "reservedQty": self.reserved_qty(room, viewer.id, name),
                    }
                    for name, qty in viewer.inventory.items()
                    if qty > 0
                ]
                or [{"name": "Empty stash", "qty": 0, "availableQty": 0, "reservedQty": 0}],
                "lastAction": viewer.last_action,
            },
            "players": [
                {
                    "id": player.id,
                    "alias": player.alias,
                    "district": player.district,
                    "cash": player.cash,
                    "debt": player.debt,
                    "health": player.health,
                    "heat": player.heat,
                    "actionsLeft": player.actions_left,
                    "endedDay": player.ended_day,
                    "netWorth": player.net_worth(room),
                    "rankTitle": score_title(player.net_worth(room)),
                    "online": player.online,
                    "host": player.host,
                    "lastAction": player.last_action,
                }
                for player in players
            ],
            "offers": [
                {
                    "id": offer.offer_id,
                    "sellerId": offer.seller_id,
                    "sellerAlias": room.players[offer.seller_id].alias,
                    "sellerDistrict": room.players[offer.seller_id].district,
                    "sellerOnline": room.players[offer.seller_id].online,
                    "drug": offer.drug_name,
                    "qty": offer.qty,
                    "unitPrice": offer.unit_price,
                    "totalPrice": offer.unit_price * offer.qty,
                    "createdDay": offer.created_day,
                    "mine": offer.seller_id == viewer.id,
                    "sameDistrict": room.players[offer.seller_id].district == viewer.district,
                }
                for offer in offers
            ],
            "market": market,
            "feed": list(room.feed),
            "burner": [message.__dict__ for message in room.burner],
            "options": {
                "styles": list(PLAYER_STYLES.items()),
                "looks": PLAYER_LOOKS,
                "districts": DEFAULT_DISTRICTS,
                "rides": [{"key": mode.key, "label": mode.label, "detail": mode.detail, "fare": mode.fare} for mode in TRANSIT_MODES],
                "drugs": [drug.name for drug in DRUGS],
            },
            "canStart": False,
        }
