#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import queue
import random
import subprocess
import sys
import textwrap
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import curses
except ModuleNotFoundError as exc:
    if sys.platform == "win32":
        raise SystemExit(
            "Five Borough Burn needs the Windows curses shim. "
            "Run `pip install --upgrade five-borough-burn` or `pip install windows-curses`."
        ) from exc
    raise


AUTH_PATH = Path.home() / ".codex" / "auth.json"
PROJECT_DIR = Path(__file__).resolve().parent
APP_HOME = Path(os.environ.get("FBB_HOME", Path.home() / ".five-borough-burn")).expanduser()
SCORE_PATH = APP_HOME / "highscores.json"
DIALOG_CACHE_DIR = APP_HOME / "dialog-cache"
MAX_LOG_LINES = 8
MIN_WIDTH = 80
MIN_HEIGHT = 24
DIALOG_PACK_VERSION = 5
CONTACT_ORDER = ["fixer", "runner", "promoter", "driver", "medic", "fence", "shark", "cop"]
CONTACT_ACTION_INTENTS = {
    "fixer": {
        "ack": "Tell the fixer you're moving now and want the angle to stay hot.",
        "need_info": "Ask for a sharper lead you can act on right away.",
        "whats_hot": "Ask what is live in NYC right now and where the heat sits.",
    },
    "shark": {
        "ack": "Tell the shark the money is coming and you know the clock is real.",
        "need_time": "Ask for breathing room without sounding weak.",
        "front_cash": "Push for more float so you can stay in motion.",
    },
    "cop": {
        "back_off": "Tell the cop to ease up without folding.",
        "heat_check": "Ask how much pressure is really on you tonight.",
        "taunt": "Talk reckless and invite a hard reply.",
    },
    "runner": {
        "hold_package": "Ask the runner for a fast handoff that could fatten your stash.",
        "need_buyer": "Ask the runner to line up a hungry buyer in the current district.",
        "watch_corners": "Ask the runner what corners feel hot or safe right now.",
    },
    "promoter": {
        "where_crowd": "Ask where the crowd is spending money tonight.",
        "get_list": "Ask for access to a venue or party scene that can move product.",
        "who_flush": "Ask which rooms are sloppy with cash and appetite.",
    },
    "driver": {
        "need_ride": "Ask for a fast route and a discounted next move.",
        "lose_tail": "Ask how to shake cameras and cool your next trip.",
        "street_cam": "Ask which streets or stations are watched too hard tonight.",
    },
    "medic": {
        "patch_me": "Ask for treatment that costs money but restores health.",
        "need_focus": "Ask for something to steady you and pull the heat down.",
        "who_bled": "Ask who got clipped and what that means for the block.",
    },
    "fence": {
        "clean_cash": "Ask the fence to launder value or line up quick resale.",
        "stash_space": "Ask for hidden storage or a stash-space workaround.",
        "rare_buyer": "Ask for a weird buyer who will overpay for the right thing.",
    },
}
GAME_TITLE = "FIVE BOROUGH BURN"
GAME_SUBTITLE = "An NYC burner-phone hustler sim from Uptown to the piers."
GAME_STORYLINE = (
    "You start broke, buried under a shark's number, and one burner buzz away from trouble. "
    "Every month writes a new pressure map across the city: new angles, new enemies, new exits. "
    "Work the phone, move weight, and see what kind of borough legend tonight lets you become."
)


TITLE_ART = [
    r" ______  _____ __      __ ______ ",
    r"|  ____||_   _|\ \    / /|  ____|",
    r"| |__     | |   \ \  / / | |__   ",
    r"|  __|    | |    \ \/ /  |  __|  ",
    r"| |      _| |_    \  /   | |____ ",
    r"|_|     |_____|    \/    |______|",
    r"                                 ",
    r" ____     ___    ____     ___    _    _    _____   _    _ ",
    r"|  _ \   / _ \  |  _ \   / _ \  | |  | |  / ____| | |  | |",
    r"| |_) | | | | | | |_) | | | | | | |  | | | |  __  | |__| |",
    r"|  _ <  | | | | |  _ <  | | | | | |  | | | | |_ | |  __  |",
    r"| |_) | | |_| | | | \ \ | |_| | | |__| | | |__| | | |  | |",
    r"|____/   \___/  |_|  \_\ \___/   \____/   \_____| |_|  |_|",
    r"                                                          ",
    r" ____    _    _   ____    _   _  ",
    r"|  _ \  | |  | | |  _ \  | \ | | ",
    r"| |_) | | |  | | | |_) | |  \| | ",
    r"|  _ <  | |  | | |  _ <  | . ` | ",
    r"| |_) | | |__| | | | \ \ | |\  | ",
    r"|____/   \____/  |_|  \_\|_| \_| ",
]

SIDE_CONTACT_KEYS = ["runner", "promoter", "driver", "medic", "fence"]
CONTACT_ROLES = {
    "fixer": "Fixer",
    "runner": "Runner",
    "promoter": "Promoter",
    "driver": "Driver",
    "medic": "Street Medic",
    "fence": "Fence",
    "shark": "Loan Shark",
    "cop": "Major Case",
}
CONTACT_ANGLE_POOLS = {
    "fixer": [
        "wants a clean borough handoff before the month closes",
        "is trying to break one rival lane open before dawn",
        "needs a disciplined earner, not a loud burner",
    ],
    "runner": [
        "is hiding pocket loads and testing who deserves them",
        "wants quick flips with low talk and clean exits",
        "is sniffing for one player worth trusting with a handoff",
    ],
    "promoter": [
        "is chasing rich rooms that burn cash for sport",
        "wants product that looks smooth in velvet spaces",
        "is juggling guest-list doors and messy after-hours money",
    ],
    "driver": [
        "is mapping routes with fewer cameras than usual",
        "wants steady fares and zero panic in the back seat",
        "is watching bridge traffic and blind spots for a score",
    ],
    "medic": [
        "is patching too many runners and keeping names quiet",
        "wants cash clients who do not bleed on the floor",
        "is hearing who got clipped before the wire catches up",
    ],
    "fence": [
        "is building new stash holes around nervous landlords",
        "wants quiet stock and buyers who ask no questions",
        "is testing which runners deserve access to deep pockets",
    ],
    "shark": [
        "wants his number fed on time and with respect",
        "is floating cash only where the leash stays tight",
        "is tracking who still thinks debt is a joke",
    ],
    "cop": [
        "is building a case out of loose texts and late moves",
        "wants you nervous enough to make a mistake",
        "is squeezing the borough for one clean arrest narrative",
    ],
}
RIVAL_STANCES = [
    "flooding soft rooms",
    "taxing sloppy buyers",
    "testing weak routes",
    "leaning on club doors",
    "quietly buying corners",
    "stacking lookouts by the trains",
]
CONTACT_GLYPHS = {
    "fixer": "🎯",
    "runner": "🏃",
    "promoter": "🎉",
    "driver": "🚗",
    "medic": "🩹",
    "fence": "🧱",
    "shark": "🦈",
    "cop": "🚨",
}
TRANSIT_GLYPHS = {
    "Subway": "🚇",
    "Bus": "🚌",
    "Citi Bike": "🚲",
    "Uber": "🚕",
    "Ferry": "⛴",
    "On Foot": "👟",
}
PLAYER_STYLES = {
    "Wheelman": "Travel discounts and cleaner exits.",
    "Ghost": "Starts colder and keeps heat lighter.",
    "Mule": "More stash space from day one.",
    "Talker": "Bigger credit headroom and smoother burners.",
}
PLAYER_LOOKS = [
    "puffer and clean kicks",
    "all black and silent",
    "club shine and dark lenses",
    "construction vest over trouble",
    "hoodie, chain, and tired eyes",
]
PERSON_FIRST = ["Nia", "Rico", "Maya", "Jules", "Tariq", "Sosa", "Imani", "Vic", "Noel", "Zuri"]
PERSON_LAST = ["Delancey", "Mercer", "Lenox", "Nevins", "Rivington", "Wythe", "Schermer", "Bergen", "Avenue", "Roebling"]


@dataclass(frozen=True)
class PlayerProfile:
    name: str
    style: str
    home: str
    look: str


@dataclass(frozen=True)
class ContactProfile:
    key: str
    name: str
    role: str
    district: str = ""
    voice: str = ""
    hook: str = ""


@dataclass
class ContactMemory:
    trust: int
    respect: int
    greed: int
    pressure: int
    favor: int = 0
    agenda: str = ""
    last_summary: str = ""
    custom_texts: int = 0
    notes: deque[str] = field(default_factory=lambda: deque(maxlen=3))


@dataclass(frozen=True)
class TransitMode:
    key: str
    label: str
    fare: int
    heat_delta: int
    health_delta: int
    risk_bonus: float
    detail: str


@dataclass(frozen=True)
class Drug:
    name: str
    low: int
    high: int
    volatility: float
    flavor: str


@dataclass
class Encounter:
    kind: str
    name: str
    strength: int
    bribe: int
    cargo: str
    stakes_cash: int
    intro: str


@dataclass
class PhoneMessage:
    contact_key: str
    outgoing: bool
    body: str
    day: int
    unread: bool = False
    pending: bool = False
    job_id: int | None = None


@dataclass
class CityWire:
    headline: str = ""
    blurb: str = ""
    sources: list[str] = field(default_factory=list)
    hot_drugs: list[str] = field(default_factory=list)
    cold_drugs: list[str] = field(default_factory=list)
    price_boost: float = 0.0
    price_drop: float = 0.0
    travel_risk: float = 0.0
    heat_delta: int = 0
    tutorial_tip: str = ""
    incoming_contact: str = "none"
    incoming_text: str = ""


@dataclass
class PendingContactJob:
    job_id: int
    contact_key: str
    action_id: str
    outgoing_index: int
    reply_index: int
    fallback_outgoing: str
    fallback_reply: str
    preserve_outgoing: bool = False


@dataclass
class PendingWireJob:
    job_id: int
    reason: str


@dataclass
class PendingPulseJob:
    job_id: int
    reason: str


@dataclass
class Mission:
    key: str
    contact_key: str
    objective: str
    goal_kind: str
    target_value: int
    intro_key: str
    complete_key: str
    reward_cash: int = 0
    reward_credit: int = 0
    reward_heat: int = 0
    announced: bool = False
    completed: bool = False
    context: dict[str, str] = field(default_factory=dict)
    intro_text: str = ""
    complete_text: str = ""


@dataclass
class RunStory:
    title: str
    cold_open: str
    opening_banner: str
    month_lines: list[str]
    burner_lines: list[str]
    transit_lines: list[str]
    contact_profiles: dict[str, ContactProfile]
    rival_profiles: list["RivalCrew"]
    opening_messages: dict[str, str]
    primary_missions: list[Mission]
    heat_mission: Mission


@dataclass
class RivalCrew:
    name: str
    district: str
    demand_drug: str
    supply_drug: str
    pressure: int
    aggression: int
    ambition: int
    stance: str
    last_move: str = ""
    last_flash_tick: int = 0


@dataclass(frozen=True)
class ActionSnapshot:
    cash: int
    debt: int
    health: int
    heat: int
    capacity: int
    used_space: int
    net_worth: int
    city_index: int
    day: int
    victories: int
    next_trip_discount: int
    next_trip_heat_cut: int


@dataclass
class AuthEngine:
    auth_path: Path
    auth_mode: str
    seed: int
    fingerprint: str
    starting_cash: int
    starting_debt: int
    starting_capacity: int
    daily_interest: float
    volatility: float
    districts: list[str]
    factions: list[str]
    fixer_name: str
    shark_name: str
    cop_name: str
    market_bias: list[list[float]]


@dataclass
class GameState:
    engine: AuthEngine
    dialogue: "DialogDirector"
    player: PlayerProfile
    run_seed: int
    run_story: RunStory
    cash: int
    debt: int
    health: int
    heat: int
    capacity: int
    stash_tier: int
    city_index: int
    day: int
    max_days: int
    victories: int
    credit_bonus: int = 0
    inventory: dict[str, int] = field(default_factory=dict)
    prices: dict[str, int] = field(default_factory=dict)
    market_news: list[str] = field(default_factory=list)
    market_hint: str = ""
    city_wire: CityWire | None = None
    live_ops: bool = True
    contacts: dict[str, ContactProfile] = field(default_factory=dict)
    contact_memory: dict[str, ContactMemory] = field(default_factory=dict)
    rival_crews: dict[str, RivalCrew] = field(default_factory=dict)
    current_transit: str = "Subway"
    next_trip_discount: int = 0
    next_trip_heat_cut: int = 0
    turns: int = 0
    director_tick: int = 0
    last_rival_ping_tick: int = 0
    live_worker: "LiveOpsWorker | None" = None
    next_job_id: int = 1
    pending_contact_jobs: dict[int, PendingContactJob] = field(default_factory=dict)
    pending_wire_job: PendingWireJob | None = None
    pending_pulse_job: PendingPulseJob | None = None
    log: deque[str] = field(default_factory=lambda: deque(maxlen=12))
    phone_threads: dict[str, list[PhoneMessage]] = field(default_factory=dict)
    primary_missions: list[Mission] = field(default_factory=list)
    active_mission_index: int = 0
    heat_mission: Mission | None = None
    tutorial_done: bool = False
    finished: bool = False
    quit_requested: bool = False
    last_action_label: str = "Opening Bell"
    last_action_summary: str = "Watch the wire, protect your health, and keep the burner warm."
    last_action_attr: str = "header"

    def used_space(self) -> int:
        return sum(self.inventory.values())

    def free_space(self) -> int:
        return max(0, self.capacity - self.used_space())

    def inventory_value(self) -> int:
        return sum(self.inventory[name] * self.prices.get(name, 0) for name in self.inventory)

    def net_worth(self) -> int:
        return self.cash + self.inventory_value() - self.debt

    def credit_limit(self) -> int:
        return self.engine.starting_debt + self.credit_bonus + 5500 + (self.victories * 1400) + (self.stash_tier * 700)

    def add_log(self, message: str) -> None:
        self.log.appendleft(message)

    def unread_count(self) -> int:
        return sum(1 for thread in self.phone_threads.values() for message in thread if message.unread)

    def pending_jobs_count(self) -> int:
        return len(self.pending_contact_jobs) + (1 if self.pending_wire_job else 0) + (1 if self.pending_pulse_job else 0)


DRUGS = [
    Drug("Weed", 32, 190, 1.00, "bulky and calm"),
    Drug("Shrooms", 55, 360, 1.10, "festival spores"),
    Drug("Acid", 95, 720, 1.22, "thin tabs, loud profits"),
    Drug("Pills", 150, 1220, 1.34, "clubland rocket fuel"),
    Drug("Coke", 260, 2400, 1.50, "small, mean margins"),
    Drug("Nova", 520, 5100, 1.85, "sci-fi panic powder"),
]

TRANSIT_MODES = [
    TransitMode("subway", "Subway", 6, -1, 0, 0.00, "Cheap, fast, anonymous enough."),
    TransitMode("bus", "Bus", 4, -1, -1, -0.02, "Slow crawl, low profile."),
    TransitMode("citibike", "Citi Bike", 3, 0, 2, 0.03, "Cheap and healthy, but exposed."),
    TransitMode("uber", "Uber", 24, 1, 1, -0.05, "Expensive, quick, leaves traces."),
    TransitMode("ferry", "Ferry", 8, -2, 1, -0.03, "Open air and cleaner exits."),
    TransitMode("walk", "On Foot", 0, 2, -2, 0.08, "Free, dirty, and easiest to get caught in."),
]

NYC_NEIGHBORHOODS = [
    "Washington Heights",
    "Harlem",
    "Lower East Side",
    "Hell's Kitchen",
    "Chinatown",
    "Astoria",
    "Long Island City",
    "Jackson Heights",
    "Bushwick",
    "Williamsburg",
    "Bed-Stuy",
    "Crown Heights",
    "Flatbush",
    "Red Hook",
    "Sunset Park",
    "Mott Haven",
    "Fordham",
    "Kingsbridge",
    "Flushing",
    "Queensbridge",
    "Rockaway",
    "Coney Island",
    "East New York",
    "Canarsie",
]

NYC_FACTIONS = [
    "Canal Street Kings",
    "Dyckman Wolves",
    "Bushwick Blades",
    "South Bronx Saints",
    "Queensbridge Locals",
    "Flatbush Crows",
    "Red Hook Riders",
    "Astoria Syndicate",
    "Bed-Stuy Phantoms",
    "Lower East Teeth",
    "Harlem Choir",
    "Sunset Park Raiders",
]

NYC_HANDLES = [
    "Canal",
    "Delancey",
    "Bodega",
    "Triboro",
    "Lex",
    "Nolita",
    "Broadway",
    "Battery",
    "Astor",
    "Marcy",
    "Mott",
    "Dyckman",
    "Fordham",
    "Crown",
    "Queens",
    "Rockaway",
]

REQUIRED_DIALOG_STRINGS = {
    "splash_tagline",
    "press_key",
}

REQUIRED_DIALOG_LISTS = {
    "help_lines",
    "opening_fixer",
    "opening_shark",
    "hint_line",
    "rumor_spike",
    "rumor_glut",
    "rumor_whisper",
    "rumor_tax",
    "travel_arrival",
    "event_windfall",
    "event_mugging",
    "event_dead_drop",
    "event_dead_drop_full",
    "event_heal",
    "buy_ok",
    "buy_fail_cash",
    "buy_fail_space",
    "sell_ok",
    "sell_fail_stock",
    "loan_borrow",
    "loan_repay",
    "loan_fail_limit",
    "upgrade_ok",
    "upgrade_fail",
    "cop_intro",
    "gang_intro",
    "run_ok",
    "run_fail",
    "run_fail_cargo",
    "bribe_ok",
    "bribe_fail_cash",
    "bribe_fail_kind",
    "fight_round_you",
    "fight_round_them",
    "fight_win_cash",
    "fight_win_cargo",
    "fight_lose_cargo",
    "fight_lose_cash",
    "death",
    "final_open",
    "final_best",
    "phone_new_message",
    "mission_profit_intro",
    "mission_profit_complete",
    "mission_debt_intro",
    "mission_debt_complete",
    "mission_fight_intro",
    "mission_fight_complete",
    "mission_final_intro",
    "mission_final_complete",
    "mission_heat_intro",
    "mission_heat_complete",
    "player_ack",
    "player_need_info",
    "player_whats_hot",
    "player_need_time",
    "player_front_cash",
    "player_heat_check",
    "player_taunt_badge",
    "player_back_off",
    "fixer_ack_response",
    "fixer_need_info_response",
    "fixer_whats_hot_response",
    "shark_ack_response",
    "shark_need_time_response",
    "shark_front_response",
    "cop_heat_check_response",
    "cop_taunt_response",
    "cop_back_off_response",
}


PALETTE: dict[str, int] = {
    "plain": 0,
    "title": 0,
    "bar_title": 0,
    "good": 0,
    "bad": 0,
    "warn": 0,
    "accent": 0,
    "dim": 0,
    "muted": 0,
    "header": 0,
    "panel": 0,
    "footer": 0,
    "section": 0,
    "label": 0,
    "select": 0,
    "bubble_you": 0,
    "bubble_them": 0,
    "bubble_wait": 0,
    "badge": 0,
    "danger_fill": 0,
}


class DialogueError(RuntimeError):
    pass


class SafeFormatDict(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def runtime_nonce() -> str:
    stamp = datetime.now(timezone.utc).isoformat()
    salt = random.SystemRandom().randrange(1_000_000_000, 9_999_999_999)
    return f"{stamp}:{salt}"


def extract_codex_message(stdout: str) -> str | None:
    message = None
    for raw_line in stdout.splitlines():
        raw_line = raw_line.strip()
        if not raw_line.startswith("{"):
            continue
        try:
            event = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        item = event.get("item")
        if event.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
            text = item.get("text")
            if isinstance(text, str) and text.strip():
                message = text.strip()
    if message:
        return message
    stripped = stdout.strip()
    return stripped or None


def run_codex_message(
    prompt: str,
    *,
    search: bool,
    timeout: int,
    model: str = "gpt-5.4-mini",
    reasoning: str = "low",
) -> str:
    cmd = ["codex"]
    if search:
        cmd.append("--search")
    cmd.extend(
        [
            "exec",
            "--json",
            "--ephemeral",
            "--ignore-rules",
            "--skip-git-repo-check",
            "-m",
            model,
            "-c",
            f'reasoning_effort="{reasoning}"',
            "-C",
            str(PROJECT_DIR),
            "-s",
            "read-only",
            "-",
        ]
    )
    try:
        proc = subprocess.run(
            cmd,
            input=prompt,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DialogueError(f"codex exec failed: {exc}") from exc

    message = extract_codex_message(proc.stdout)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise DialogueError(f"codex exec returned {proc.returncode}: {detail}")
    if not message:
        raise DialogueError("codex exec did not return any agent text")
    return message


def run_codex_json(
    prompt: str,
    *,
    search: bool,
    timeout: int,
    model: str = "gpt-5.4-mini",
    reasoning: str = "low",
) -> Any:
    message = run_codex_message(prompt, search=search, timeout=timeout, model=model, reasoning=reasoning)
    try:
        return json.loads(message)
    except json.JSONDecodeError:
        start = message.find("{")
        end = message.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(message[start : end + 1])
            except json.JSONDecodeError as exc:
                raise DialogueError(f"codex returned invalid JSON: {exc}") from exc
        raise DialogueError("codex returned invalid JSON")


class LiveOpsWorker:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self._requests: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._results: queue.Queue[dict[str, Any]] = queue.Queue()
        self._thread: threading.Thread | None = None
        if enabled:
            self._thread = threading.Thread(target=self._run, name="fbb-liveops", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while True:
            task = self._requests.get()
            if task is None:
                return
            try:
                payload = run_codex_json(
                    task["prompt"],
                    search=bool(task["search"]),
                    timeout=int(task["timeout"]),
                    model=str(task.get("model", "gpt-5.4-mini")),
                    reasoning=str(task.get("reasoning", "low")),
                )
                self._results.put({"job_id": task["job_id"], "kind": task["kind"], "ok": True, "payload": payload})
            except Exception as exc:  # noqa: BLE001
                self._results.put({"job_id": task["job_id"], "kind": task["kind"], "ok": False, "error": str(exc)})

    def submit(
        self,
        *,
        job_id: int,
        kind: str,
        prompt: str,
        timeout: int,
        search: bool,
        model: str = "gpt-5.4-mini",
        reasoning: str = "low",
    ) -> bool:
        if not self.enabled:
            return False
        self._requests.put(
            {
                "job_id": job_id,
                "kind": kind,
                "prompt": prompt,
                "timeout": timeout,
                "search": search,
                "model": model,
                "reasoning": reasoning,
            }
        )
        return True

    def poll(self, limit: int = 8) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        while len(items) < limit:
            try:
                items.append(self._results.get_nowait())
            except queue.Empty:
                break
        return items

    def close(self) -> None:
        if self._thread is None:
            return
        self._requests.put(None)
        self._thread.join(timeout=0.2)
        self._thread = None


class DialogDirector:
    def __init__(self, engine: AuthEngine, pack: dict[str, Any]) -> None:
        self.engine = engine
        self.pack = pack

    @staticmethod
    def cache_path_for(engine: AuthEngine) -> Path:
        return DIALOG_CACHE_DIR / f"{engine.fingerprint}.json"

    @classmethod
    def load(cls, engine: AuthEngine, refresh: bool = False) -> tuple["DialogDirector", bool]:
        DIALOG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_path = cls.cache_path_for(engine)
        if not refresh and cache_path.exists():
            payload = json.loads(cache_path.read_text())
            if payload.get("version") == DIALOG_PACK_VERSION:
                pack = payload.get("pack")
                validate_dialog_pack(pack)
                return cls(engine, pack), True

        pack = cls.build_pack(engine)
        cache_path.write_text(json.dumps({"version": DIALOG_PACK_VERSION, "pack": pack}, indent=2))
        return cls(engine, pack), False

    @classmethod
    def build_pack(cls, engine: AuthEngine) -> dict[str, Any]:
        pack = run_codex_json(build_dialog_prompt(engine), search=True, timeout=240, model="gpt-5.4", reasoning="medium")
        validate_dialog_pack(pack)
        return pack

    @classmethod
    def fallback(cls, engine: AuthEngine) -> "DialogDirector":
        return cls(engine, build_fallback_dialog_pack())

    def text(self, key: str) -> str:
        value = self.pack[key]
        if not isinstance(value, str):
            raise DialogueError(f"Dialog key {key} is not a string")
        return value

    def lines(self, key: str) -> list[str]:
        value = self.pack[key]
        if not isinstance(value, list):
            raise DialogueError(f"Dialog key {key} is not a list")
        return value

    def say(self, key: str, salt: str = "", **context: object) -> str:
        pool = self.lines(key)
        digest = hashlib.sha256(f"{self.engine.seed}:{key}:{salt}".encode("utf-8")).digest()
        template = pool[int.from_bytes(digest[:4], "big") % len(pool)]
        return render_template(template, context)


def validate_dialog_pack(pack: Any) -> None:
    if not isinstance(pack, dict):
        raise DialogueError("Dialog pack must be a JSON object")

    for key in REQUIRED_DIALOG_STRINGS:
        value = pack.get(key)
        if not isinstance(value, str) or not value.strip():
            raise DialogueError(f"Missing dialog string: {key}")

    for key in REQUIRED_DIALOG_LISTS:
        value = pack.get(key)
        if not isinstance(value, list) or len(value) < 1:
            raise DialogueError(f"Missing dialog list: {key}")
        if not all(isinstance(item, str) and item.strip() for item in value):
            raise DialogueError(f"Dialog list has invalid items: {key}")

    help_lines = pack.get("help_lines")
    if not isinstance(help_lines, list) or len(help_lines) < 5:
        raise DialogueError("help_lines must contain at least five strings")


def build_fallback_dialog_pack() -> dict[str, Any]:
    pack = {
        "splash_tagline": "Every run writes a new borough legend.",
        "press_key": "Press any key to hit the city.",
        "help_lines": [
            "t travel across the city",
            "b buy product",
            "s sell product",
            "m work the burner",
            "? show controls",
        ],
        "opening_fixer": [
            "📲 {fixer}: {district} is breathing heavy. Get paid before it tightens.",
        ],
        "opening_shark": [
            "{shark}: Your paper is {debt}. Clock is live.",
        ],
        "hint_line": [
            "{district} got cheap {cheap_drug} and loud money on {hot_drug}.",
        ],
        "rumor_spike": [
            "{drug} just caught a fever.",
        ],
        "rumor_glut": [
            "{drug} is piled up on the floor.",
        ],
        "rumor_whisper": [
            "Quiet word says {drug} is moving clean.",
        ],
        "rumor_tax": [
            "{faction} is taxing sloppy feet tonight.",
        ],
        "travel_arrival": [
            "{district} opens up. {shark} still wants {debt}.",
        ],
        "event_windfall": [
            "Found a loose envelope. {cash} stays with you.",
        ],
        "event_mugging": [
            "Two ghosts clipped you for {cash}.",
        ],
        "event_dead_drop": [
            "{fixer} left {qty} {drug} in the dark for you.",
        ],
        "event_dead_drop_full": [
            "Dead drop hit, but your stash is choking.",
        ],
        "event_heal": [
            "A back-room patch job gave you {health} back.",
        ],
        "buy_ok": [
            "You grabbed {qty} {drug} for {cash}.",
        ],
        "buy_fail_cash": [
            "You do not have the cash for {drug}.",
        ],
        "buy_fail_space": [
            "Your stash is packed shut.",
        ],
        "sell_ok": [
            "You moved {qty} {drug} and pulled {cash}.",
        ],
        "sell_fail_stock": [
            "You are not holding that much {drug}.",
        ],
        "loan_borrow": [
            "{shark} floated {cash}. Now the air feels tighter.",
        ],
        "loan_repay": [
            "You kicked back {cash}. The pressure dips a notch.",
        ],
        "loan_fail_limit": [
            "{shark} says your ceiling is {limit}. Not a dollar more.",
        ],
        "upgrade_ok": [
            "New stash costs {cash}. Capacity climbs to {capacity}.",
        ],
        "upgrade_fail": [
            "You need {cash} to expand the stash.",
        ],
        "cop_intro": [
            "{cop} is in the mirror and smiling.",
        ],
        "gang_intro": [
            "{faction} spills out of the cut and blocks the lane.",
        ],
        "run_ok": [
            "You slipped the net and kept breathing.",
        ],
        "run_fail": [
            "The route cracked. You ate {damage} and dropped {cash}.",
        ],
        "run_fail_cargo": [
            "They peeled off {qty} {drug} on the way out.",
        ],
        "bribe_ok": [
            "Cash changed hands. The checkpoint forgot your face for a minute.",
        ],
        "bribe_fail_cash": [
            "You need {cash} to buy that silence.",
        ],
        "bribe_fail_kind": [
            "That crew is not taking cash tonight.",
        ],
        "fight_round_you": [
            "Round {round}: you land first for {damage}.",
        ],
        "fight_round_them": [
            "Round {round}: they answer with {damage}.",
        ],
        "fight_win_cash": [
            "You stripped {cash} off the floor.",
        ],
        "fight_win_cargo": [
            "You scooped {qty} {drug} off the mess.",
        ],
        "fight_lose_cargo": [
            "You lost {qty} {drug} in the scramble.",
        ],
        "fight_lose_cash": [
            "You bled out {cash} to stay standing.",
        ],
        "death": [
            "The city closed around you. Game over.",
        ],
        "final_open": [
            "Day {day}. {title}. Score {score}.",
        ],
        "final_best": [
            "That run leaves a mark on the borough.",
        ],
        "phone_new_message": [
            "📲 {contact} is lighting up your burner.",
        ],
        "mission_profit_intro": [
            "Stack {target} before the month turns.",
        ],
        "mission_profit_complete": [
            "You hit the money line and banked {reward}.",
        ],
        "mission_debt_intro": [
            "Shave the debt down to {target} before it owns you.",
        ],
        "mission_debt_complete": [
            "Debt got cut and you pulled {reward}.",
        ],
        "mission_fight_intro": [
            "{faction} needs to feel you before this is done.",
        ],
        "mission_fight_complete": [
            "You broke their rhythm and earned {reward}.",
        ],
        "mission_final_intro": [
            "Net worth needs to touch {target}. No excuses.",
        ],
        "mission_final_complete": [
            "You crossed the finish line and grabbed {reward}.",
        ],
        "mission_heat_intro": [
            "Keep heat under {target} while {cop} hunts the line.",
        ],
        "mission_heat_complete": [
            "You cooled the block and bought back {heat}.",
        ],
        "player_ack": [
            "On it, {contact}. Keep the lane open.",
        ],
        "player_need_info": [
            "Need a sharper angle, {contact}. Send the real word.",
        ],
        "player_whats_hot": [
            "What is burning in {district} right now?",
        ],
        "player_need_time": [
            "I need a little room, {contact}. Keep the wolves off.",
        ],
        "player_front_cash": [
            "Front me something real, {contact}. I can flip it.",
        ],
        "player_heat_check": [
            "How hot is the air right now?",
        ],
        "player_taunt_badge": [
            "Come better than that, {contact}.",
        ],
        "player_back_off": [
            "Ease off, {contact}. You are crowding the line.",
        ],
        "fixer_ack_response": [
            "Move on {objective}. Do not get cute.",
        ],
        "fixer_need_info_response": [
            "{objective}. {district} is cheap on {cheap_drug}, hungry for {hot_drug}.",
        ],
        "fixer_whats_hot_response": [
            "{district}: cheap {cheap_drug}, hot {hot_drug}. Move fast.",
        ],
        "shark_ack_response": [
            "Good. You still owe {debt}, with {headroom} left to squeeze.",
        ],
        "shark_need_time_response": [
            "Time costs blood. You still sit on {debt}.",
        ],
        "shark_front_response": [
            "I can float {headroom}, but I own the first bite.",
        ],
        "cop_heat_check_response": [
            "Heat is {heat}. Act like you know what that means.",
        ],
        "cop_taunt_response": [
            "Keep barking. Heat is {heat}, and I am still here.",
        ],
        "cop_back_off_response": [
            "Back off? Heat is {heat}. You do not set that dial.",
        ],
    }
    validate_dialog_pack(pack)
    return pack


def build_dialog_prompt(engine: AuthEngine) -> str:
    shape = {
        "splash_tagline": "string",
        "press_key": "string",
        "help_lines": ["5 short strings"],
        "opening_fixer": ["1 short string with {fixer} {district}"],
        "opening_shark": ["1 short string with {shark} {debt}"],
        "hint_line": ["1 short string with {district} {cheap_drug} {hot_drug}"],
        "rumor_spike": ["1 short string with {drug}"],
        "rumor_glut": ["1 short string with {drug}"],
        "rumor_whisper": ["1 short string with {drug}"],
        "rumor_tax": ["1 short string with {faction}"],
        "travel_arrival": ["1 short string with {district} {shark} {debt}"],
        "event_windfall": ["1 short string with {cash}"],
        "event_mugging": ["1 short string with {cash}"],
        "event_dead_drop": ["1 short string with {fixer} {qty} {drug}"],
        "event_dead_drop_full": ["1 short string"],
        "event_heal": ["1 short string with {health}"],
        "buy_ok": ["1 short string with {qty} {drug} {cash}"],
        "buy_fail_cash": ["1 short string with {drug}"],
        "buy_fail_space": ["1 short string"],
        "sell_ok": ["1 short string with {qty} {drug} {cash}"],
        "sell_fail_stock": ["1 short string with {drug}"],
        "loan_borrow": ["1 short string with {cash} {shark}"],
        "loan_repay": ["1 short string with {cash}"],
        "loan_fail_limit": ["1 short string with {limit} {shark}"],
        "upgrade_ok": ["1 short string with {cash} {capacity}"],
        "upgrade_fail": ["1 short string with {cash}"],
        "cop_intro": ["1 short string with {cop}"],
        "gang_intro": ["1 short string with {faction}"],
        "run_ok": ["1 short string"],
        "run_fail": ["1 short string with {damage} {cash}"],
        "run_fail_cargo": ["1 short string with {qty} {drug}"],
        "bribe_ok": ["1 short string with {cash}"],
        "bribe_fail_cash": ["1 short string with {cash}"],
        "bribe_fail_kind": ["1 short string"],
        "fight_round_you": ["1 short string with {round} {damage}"],
        "fight_round_them": ["1 short string with {round} {damage}"],
        "fight_win_cash": ["1 short string with {cash}"],
        "fight_win_cargo": ["1 short string with {qty} {drug}"],
        "fight_lose_cargo": ["1 short string with {qty} {drug}"],
        "fight_lose_cash": ["1 short string with {cash}"],
        "death": ["1 short string"],
        "final_open": ["1 short string with {day} {title} {score}"],
        "final_best": ["1 short string"],
        "phone_new_message": ["1 short string with {contact}"],
        "mission_profit_intro": ["1 text with {target}"],
        "mission_profit_complete": ["1 text with {reward}"],
        "mission_debt_intro": ["1 text with {target}"],
        "mission_debt_complete": ["1 text with {reward}"],
        "mission_fight_intro": ["1 text with {faction}"],
        "mission_fight_complete": ["1 text with {reward}"],
        "mission_final_intro": ["1 text with {target}"],
        "mission_final_complete": ["1 text with {reward}"],
        "mission_heat_intro": ["1 text with {target} {cop}"],
        "mission_heat_complete": ["1 text with {heat} {cop}"],
        "player_ack": ["1 outgoing text with {contact}"],
        "player_need_info": ["1 outgoing text with {contact}"],
        "player_whats_hot": ["1 outgoing text with {district}"],
        "player_need_time": ["1 outgoing text with {contact}"],
        "player_front_cash": ["1 outgoing text with {contact}"],
        "player_heat_check": ["1 outgoing text"],
        "player_taunt_badge": ["1 outgoing text with {contact}"],
        "player_back_off": ["1 outgoing text with {contact}"],
        "fixer_ack_response": ["1 response with {objective}"],
        "fixer_need_info_response": ["1 response with {objective} {district} {cheap_drug} {hot_drug}"],
        "fixer_whats_hot_response": ["1 response with {district} {cheap_drug} {hot_drug}"],
        "shark_ack_response": ["1 response with {debt} {headroom}"],
        "shark_need_time_response": ["1 response with {debt}"],
        "shark_front_response": ["1 response with {headroom}"],
        "cop_heat_check_response": ["1 response with {heat}"],
        "cop_taunt_response": ["1 response with {heat}"],
        "cop_back_off_response": ["1 response with {heat}"],
    }
    return (
        "Return only valid JSON and nothing else.\n"
        f"Write dialog for {GAME_TITLE}, a terminal Drug Wars-style game with GTA-style burner-phone texts.\n"
        "Search the live web first for fresh NYC signal: weather, transit, street events, sports noise, city alerts.\n"
        "Use that live signal to flavor the voice without sounding like a report and without mentioning browsing.\n"
        "Set it in New York City: borough bravado, bodegas, bridges, tunnels, river piers, subway grime.\n"
        "Tone: vicious, funny, stylish, fast, street-smart, slightly futuristic, unmistakably NYC.\n"
        "Sparse emoji is allowed when it sharpens the line, but never more than one per line.\n"
        "Every line must stay under 96 characters.\n"
        "Preserve every placeholder exactly, braces included.\n"
        "No moralizing, no disclaimers, no extra keys.\n"
        f"Current UTC: {datetime.now(timezone.utc).isoformat()}\n"
        f"Nonce: {runtime_nonce()}\n"
        f"Game subtitle: {GAME_SUBTITLE}\n"
        f"Story seed: {GAME_STORYLINE}\n"
        f"Auth mode: {engine.auth_mode}\n"
        f"Fingerprint: {engine.fingerprint}\n"
        f"Neighborhoods: {', '.join(engine.districts)}\n"
        f"Factions: {', '.join(engine.factions)}\n"
        f"Fixer: {engine.fixer_name}\n"
        f"Shark: {engine.shark_name}\n"
        f"Cop: {engine.cop_name}\n"
        f"Drugs: {', '.join(drug.name for drug in DRUGS)}\n"
        "Output shape:\n"
        f"{json.dumps(shape, separators=(',', ':'))}\n"
    )


def render_template(template: str, context: dict[str, object]) -> str:
    cooked = SafeFormatDict({key: str(value) for key, value in context.items()})
    return template.format_map(cooked)


def clamp(value: int | float, low: int | float, high: int | float) -> int | float:
    return max(low, min(high, value))


def coerce_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def coerce_int(value: Any, default: int) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def money(value: int) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,}"


def signed_money(value: int) -> str:
    if value == 0:
        return "$0"
    return f"{'+' if value > 0 else '-'}${abs(value):,}"


def signed_stat(value: int) -> str:
    return f"{value:+d}"


def truncate_text(text: str, width: int) -> str:
    flat = text.replace("\n", " ").strip()
    if len(flat) <= width:
        return flat
    return flat[: max(0, width - 3)] + "..."


def text_terms(text: str) -> set[str]:
    cooked = "".join(ch if ch.isalnum() else " " for ch in text.lower())
    return {part for part in cooked.split() if part}


def strip_speaker_prefix(text: str, speaker: str) -> str:
    cooked = text.strip()
    speaker_short = speaker.split()[0] if speaker.split() else speaker
    prefixes = [
        f"{speaker}:",
        f"{speaker} :",
        f"{speaker}-",
        f"{speaker} -",
        f"{speaker_short}:",
        f"{speaker_short} :",
        f"{speaker_short}-",
        f"{speaker_short} -",
    ]
    lowered = cooked.casefold()
    for prefix in prefixes:
        if lowered.startswith(prefix.casefold()):
            return cooked[len(prefix):].strip() or cooked
    return cooked


def custom_intents(custom_text: str) -> set[str]:
    terms = text_terms(custom_text)
    intents: set[str] = set()
    if {"hot", "cheap", "price", "prices", "moving", "sell", "buy", "venta", "vender", "comprar", "mover"} & terms:
        intents.add("market")
    if {"buyer", "buyers", "client", "clients", "cliente", "clientes", "flip", "cash", "money", "plata", "lana"} & terms:
        intents.add("buyer")
    if {"stash", "space", "hide", "hidden", "hole", "vent", "guardar", "esconder", "stashin"} & terms:
        intents.add("stash")
    if {"ride", "train", "bus", "uber", "move", "travel", "subway", "ferry", "car", "cars", "whip", "wheels", "route", "puente", "bridge", "bridges"} & terms:
        intents.add("travel")
    if {"where", "wya", "wyd", "donde", "estas", "estás", "ubicacion", "ubicación", "ubica", "address", "addy", "location", "pull", "slide", "cae", "caigo"} & terms:
        intents.add("whereabouts")
    if {"hurt", "bleeding", "health", "patch", "heal", "doctor", "medic", "cura", "cura", "sick"} & terms:
        intents.add("health")
    if {"debt", "shark", "time", "loan", "pagar", "deuda", "deadline"} & terms:
        intents.add("debt")
    if {"club", "party", "door", "vip", "guest", "list", "afters", "promoter", "room"} & terms:
        intents.add("nightlife")
    if {"cop", "heat", "police", "case", "tail", "camera", "cameras", "feds", "fed", "jakes", "patrol"} & terms:
        intents.add("heat")
    if {"yo", "hey", "hola", "dimelo", "dime", "papi", "bro", "hermano", "que", "klk"} & terms:
        intents.add("greeting")
    if {"asap", "now", "ya", "pronto", "quick", "fast", "ahora"} & terms:
        intents.add("urgent")
    if {"es", "toy", "donde", "estas", "dimelo", "dime", "papi", "cae", "caigo", "plata", "deuda", "vender", "comprar"} & terms:
        intents.add("spanglish")
    if {"hijueputa", "cabron", "cabrón", "fuck", "fucking", "bitch", "puta", "dummy", "idiot", "loco", "pendejo", "welebicho", "huelebicho"} & terms:
        intents.add("hostile")
    if {"please", "pls", "porfavor", "por", "favor", "need", "necesito", "urgente", "asap", "now", "ya", "ahora"} & terms:
        intents.add("pressed")
    return intents


def custom_intent_summary(custom_text: str) -> str:
    intents = custom_intents(custom_text)
    if not intents:
        return "unclear vibe check"
    ordered = [
        "whereabouts",
        "travel",
        "buyer",
        "stash",
        "market",
        "nightlife",
        "health",
        "debt",
        "heat",
        "urgent",
        "hostile",
        "pressed",
        "spanglish",
    ]
    labels = [name for name in ordered if name in intents]
    return ", ".join(labels[:4])


def district_meet_spot(state: GameState, contact_key: str, spanglish: bool = False) -> str:
    district = state.engine.districts[state.city_index]
    rng = engine_rng(state, 0x1A77 + sum(ord(ch) for ch in contact_key))
    if spanglish:
        options = [
            f"la orilla de la bodega en {district}",
            f"la calle lateral por {district}",
            f"el smoke shop cut por {district}",
            f"la boca del tren en {district}",
            f"el bloque oscuro detras de {district}",
            f"la esquina del deli en {district}",
        ]
    else:
        options = [
            f"the bodega edge in {district}",
            f"the side street off {district}",
            f"the smoke shop cut by {district}",
            f"the train mouth in {district}",
            f"the dark block behind {district}",
            f"the deli corner in {district}",
        ]
    return rng.choice(options)


def custom_meet_line(state: GameState, contact_key: str, spanglish: bool = False, hostile: bool = False) -> str:
    district = state.engine.districts[state.city_index]
    spot = district_meet_spot(state, contact_key, spanglish)
    lines = {
        "driver": (
            f"Still by {spot}. Car dark. Drop the cross street.",
            f"Toy por {spot}. Nave baja. Di donde y caigo.",
        ),
        "fence": (
            f"Back by {spot}. Quiet door, two knocks.",
            f"Ando por {spot}. Puerta callada, dos toques.",
        ),
        "runner": (
            f"In {spot}. Pocket light. Say where.",
            f"Toy por {spot}. Bolsillo ligero. Di donde.",
        ),
        "promoter": (
            f"Inside near {spot}. Velvet money still breathing.",
            f"Toy metido por {spot}. La sala sigue viva.",
        ),
        "medic": (
            f"Back room by {spot}. Table ready if you need it.",
            f"Toy en el back room por {spot}. Mesa lista.",
        ),
        "fixer": (
            f"Still by {spot}. Keep the ask clean.",
            f"Sigo por {spot}. Habla claro y limpio.",
        ),
        "shark": (
            f"Same city. Same clock. Bring numbers.",
            f"Misma ciudad. Mismo reloj. Trae numeros.",
        ),
        "cop": (
            f"Closer than you think. Keep texting.",
            f"Mas cerca de lo que crees. Sigue texteando.",
        ),
    }
    plain, latin = lines.get(contact_key, (f"Still in {district}. Talk clear.", f"Sigo en {district}. Habla claro."))
    if hostile and contact_key == "driver":
        plain = f"Chill. I'm by {spot}. Car dark. Stop barking on the line."
        latin = f"Baja la voz. Toy por {spot}. Nave baja. No ladres por aqui."
    elif hostile and contact_key == "fence":
        plain = f"Easy. I'm by {spot}. Quiet door if you are serious."
        latin = f"Suave. Ando por {spot}. Puerta callada si vienes serio."
    return latin if spanglish else plain


def safe_addstr(win: curses.window, y: int, x: int, text: str, attr: int = 0) -> None:
    height, width = win.getmaxyx()
    if y < 0 or y >= height or x >= width:
        return
    available = width - x - 1
    if available <= 0:
        return
    try:
        win.addnstr(y, x, text, available, attr)
    except curses.error:
        pass


def pick_unique_names(seed: int, left: list[str], right: list[str], count: int) -> list[str]:
    rng = random.Random(seed)
    picks: list[str] = []
    seen: set[str] = set()
    while len(picks) < count:
        name = f"{rng.choice(left)} {rng.choice(right)}"
        if name not in seen:
            seen.add(name)
            picks.append(name)
    return picks


def pick_unique_from_pool(seed: int, pool: list[str], count: int) -> list[str]:
    rng = random.Random(seed)
    picks = list(pool)
    rng.shuffle(picks)
    return picks[:count]


def reason_salt(text: str) -> int:
    return sum((idx + 1) * ord(ch) for idx, ch in enumerate(text))


def build_fallback_contact_profiles(engine: AuthEngine, run_seed: int) -> dict[str, ContactProfile]:
    side_names = pick_unique_names(engine.seed ^ run_seed ^ 0xDEADBEEF, PERSON_FIRST, PERSON_LAST, len(SIDE_CONTACT_KEYS))
    districts = pick_unique_from_pool(engine.seed ^ run_seed ^ 0xAA44, engine.districts, len(CONTACT_ORDER))
    voice_notes = {
        "fixer": "cold planner, five words too early, hates wasted motion",
        "runner": "fast, sly, pocket-sized menace with a grin",
        "promoter": "velvet-room shark with party smoke in the lungs",
        "driver": "quiet wheelman, speaks in routes and blind spots",
        "medic": "low-voice back-room surgeon with steady hands",
        "fence": "paranoid builder who sees every wall as storage",
        "shark": "polite menace with ledger eyes and no patience",
        "cop": "major-case pressure artist who talks like paperwork already won",
    }
    hooks = {
        "fixer": "needs a disciplined earner, not a loud burner",
        "runner": "is hiding pocket loads and testing who deserves them",
        "promoter": "is juggling guest-list doors and messy after-hours money",
        "driver": "is mapping routes with fewer cameras than usual",
        "medic": "is hearing who got clipped before the wire catches up",
        "fence": "is building new stash holes around nervous landlords",
        "shark": "is tracking who still thinks debt is a joke",
        "cop": "is building a case out of loose texts and late moves",
    }
    profiles = {
        "fixer": ContactProfile("fixer", engine.fixer_name, CONTACT_ROLES["fixer"], districts[0], voice_notes["fixer"], hooks["fixer"]),
        "shark": ContactProfile("shark", engine.shark_name, CONTACT_ROLES["shark"], districts[6], voice_notes["shark"], hooks["shark"]),
        "cop": ContactProfile("cop", engine.cop_name, CONTACT_ROLES["cop"], districts[7], voice_notes["cop"], hooks["cop"]),
    }
    for idx, (key, name) in enumerate(zip(SIDE_CONTACT_KEYS, side_names), start=1):
        profiles[key] = ContactProfile(key, name, CONTACT_ROLES[key], districts[idx], voice_notes[key], hooks[key])
    return profiles


def clone_contact_profiles(profiles: dict[str, ContactProfile]) -> dict[str, ContactProfile]:
    return {
        key: ContactProfile(
            key=profile.key,
            name=profile.name,
            role=profile.role,
            district=profile.district,
            voice=profile.voice,
            hook=profile.hook,
        )
        for key, profile in profiles.items()
    }


def build_fallback_rival_profiles(engine: AuthEngine, run_seed: int) -> list[RivalCrew]:
    rng = random.Random((engine.seed ^ run_seed ^ 0x51DEB0A7) & ((1 << 64) - 1))
    districts = list(engine.districts)
    rng.shuffle(districts)
    crews: list[RivalCrew] = []
    for idx, faction in enumerate(engine.factions):
        demand = rng.choice(DRUGS).name
        supply_options = [drug.name for drug in DRUGS if drug.name != demand] or [demand]
        supply = rng.choice(supply_options)
        district = districts[idx % len(districts)]
        crew = RivalCrew(
            name=faction,
            district=district,
            demand_drug=demand,
            supply_drug=supply,
            pressure=rng.randint(26, 72),
            aggression=rng.randint(28, 78),
            ambition=rng.randint(34, 82),
            stance=rng.choice(RIVAL_STANCES),
        )
        crew.last_move = truncate_text(f"{crew.name} is {crew.stance} around {crew.district}.", 72)
        crews.append(crew)
    return crews


def clone_rival_profiles(rivals: list[RivalCrew]) -> dict[str, RivalCrew]:
    result: dict[str, RivalCrew] = {}
    seen: set[str] = set()
    for idx, crew in enumerate(rivals, start=1):
        name = crew.name if crew.name not in seen else truncate_text(f"{crew.name} {idx}", 28)
        seen.add(name)
        result[name] = RivalCrew(
            name=name,
            district=crew.district,
            demand_drug=crew.demand_drug,
            supply_drug=crew.supply_drug,
            pressure=crew.pressure,
            aggression=crew.aggression,
            ambition=crew.ambition,
            stance=crew.stance,
            last_move=truncate_text(crew.last_move.replace(crew.name, name, 1), 72),
            last_flash_tick=0,
        )
    return result


def rival_score(crew: RivalCrew) -> int:
    return (crew.pressure * 2) + crew.aggression + (crew.ambition // 2)


def rival_pressure_label(crew: RivalCrew) -> str:
    if crew.pressure >= 82 or crew.aggression >= 88:
        return "WARPATH"
    if crew.pressure >= 68:
        return "HUNTING"
    if crew.aggression <= 36 and crew.pressure >= 48:
        return "FLOODING"
    if crew.pressure >= 54:
        return "MOVING"
    if crew.pressure <= 30:
        return "QUIET"
    return "SETTING"


def rival_pressure_attr(crew: RivalCrew) -> str:
    label = rival_pressure_label(crew)
    if label == "WARPATH":
        return "bad"
    if label in {"HUNTING", "FLOODING"}:
        return "warn"
    if label == "MOVING":
        return "badge"
    return "muted"


def sorted_rivals(state: GameState) -> list[RivalCrew]:
    return sorted(state.rival_crews.values(), key=rival_score, reverse=True)


def district_rivals(state: GameState, city_index: int) -> list[RivalCrew]:
    district = state.engine.districts[city_index]
    rivals = [crew for crew in state.rival_crews.values() if crew.district == district]
    return sorted(rivals, key=rival_score, reverse=True)


def primary_rival(state: GameState, city_index: int | None = None) -> RivalCrew | None:
    if city_index is not None:
        local = district_rivals(state, city_index)
        if local:
            return local[0]
    ranked = sorted_rivals(state)
    return ranked[0] if ranked else None


def rival_board_summary(state: GameState, width: int, limit: int = 3) -> str:
    if not state.rival_crews:
        return truncate_text("Rivals: no crews stirring yet.", width)
    pieces = []
    for crew in sorted_rivals(state)[:limit]:
        pieces.append(f"{crew.name} {rival_pressure_label(crew)} @{crew.district}")
    return truncate_text("Rivals: " + " • ".join(pieces), width)


def rival_spotlight_summary(state: GameState, width: int) -> str:
    crew = primary_rival(state, state.city_index) or primary_rival(state)
    if crew is None:
        return truncate_text("No crew owns the map yet.", width)
    text = f"{crew.name} {rival_pressure_label(crew)} in {crew.district}"
    return truncate_text(text, width)


def rival_prompt_block(state: GameState, limit: int = 4) -> str:
    lines = []
    for crew in sorted_rivals(state)[:limit]:
        lines.append(
            f"- {crew.name}: {rival_pressure_label(crew)} in {crew.district}; "
            f"wants {crew.demand_drug}; dumps {crew.supply_drug}; last move {crew.last_move}"
        )
    return "\n".join(lines) or "- none"


def cast_prompt_block(state: GameState, limit: int = 5) -> str:
    lines = []
    for key in CONTACT_ORDER[:limit]:
        profile = state.contacts.get(key)
        memory = contact_memory(state, key)
        if not profile:
            continue
        lines.append(
            f"- {key}: {profile.name} / {profile.role} / {profile.district}; "
            f"{profile.voice}; hook {profile.hook}; relation {contact_relation_label(memory)}"
        )
    return "\n".join(lines) or "- none"


def rival_contact_burst(state: GameState, crew: RivalCrew, contact_key: str) -> str:
    if contact_key == "fixer":
        return truncate_text(
            f"{crew.name} just leaned on {crew.district}. {crew.demand_drug} is about to move stupid.",
            88,
        )
    if contact_key == "runner":
        return truncate_text(
            f"{crew.name} flooded {crew.supply_drug} around {crew.district}. Buy low or duck out.",
            88,
        )
    if contact_key == "driver":
        return truncate_text(
            f"{crew.name} got eyes around {crew.district}. Take side streets if you move.",
            88,
        )
    if contact_key == "promoter":
        return truncate_text(
            f"{crew.name} is chasing velvet money in {crew.district}. {crew.demand_drug} may spike.",
            88,
        )
    if contact_key == "cop":
        return truncate_text(
            f"{crew.name} stirred {crew.district} up. Makes your line easier to hear.",
            88,
        )
    return truncate_text(crew.last_move, 88)


def advance_rival_board(state: GameState, reason: str) -> None:
    if not state.rival_crews or state.finished:
        return
    state.director_tick += 1
    action_terms = text_terms(reason.replace(":", " "))
    mission = current_primary_mission(state)
    mission_faction = mission.context.get("faction", "") if mission else ""
    mission_drug = mission.context.get("drug", "") if mission else ""
    current_district = state.engine.districts[state.city_index]

    for idx, crew in enumerate(sorted_rivals(state)):
        salt = 0xD1CEC7 + reason_salt(reason) + (state.director_tick * 137) + ((idx + 1) * 977)
        rng = engine_rng(state, salt)
        prev_pressure = crew.pressure
        prev_status = rival_pressure_label(crew)
        prev_district = crew.district

        drift = rng.randint(-2, 3)
        if crew.district == current_district:
            drift += 1
        if mission_faction and crew.name == mission_faction:
            drift += 2
        if mission_drug and crew.demand_drug == mission_drug:
            drift += 1
        if crew.demand_drug.casefold() in action_terms or crew.supply_drug.casefold() in action_terms:
            drift += 2
        if "travel" in action_terms and crew.district == current_district:
            drift += 2
        if "sell" in action_terms and crew.demand_drug.casefold() in action_terms:
            drift += 2
        if "fight" in action_terms and text_terms(crew.name) & action_terms:
            drift -= 4
        if "run" in action_terms and text_terms(crew.name) & action_terms:
            drift += 2
        if state.heat >= 50 and crew.district == current_district:
            drift += 1
        if state.net_worth() >= max(state.engine.starting_cash * 3, 5000) and crew.district == current_district:
            drift += 1

        crew.pressure = int(clamp(crew.pressure + drift, 8, 96))
        crew.aggression = int(
            clamp(
                crew.aggression + rng.randint(-1, 1) + (1 if crew.pressure >= 72 else 0) - (1 if crew.pressure <= 24 else 0),
                18,
                96,
            )
        )
        crew.ambition = int(clamp(crew.ambition + rng.randint(-1, 1), 24, 96))

        if rng.random() < 0.10 + (crew.pressure / 260.0):
            options = [district for district in state.engine.districts if district != crew.district] or state.engine.districts
            crew.district = rng.choice(options)

        if crew.pressure >= 78:
            crew.last_move = truncate_text(f"{crew.name} is squeezing {crew.district} for {crew.demand_drug}.", 72)
        elif crew.pressure >= 60 and crew.aggression <= 42:
            crew.last_move = truncate_text(f"{crew.name} is flooding {crew.supply_drug} through {crew.district}.", 72)
        elif crew.pressure >= 56:
            crew.last_move = truncate_text(f"{crew.name} is leaning on {crew.district} buyers for {crew.demand_drug}.", 72)
        elif crew.pressure <= 28:
            crew.last_move = truncate_text(f"{crew.name} went quiet around {crew.district}.", 72)
        else:
            crew.last_move = truncate_text(f"{crew.name} is feeling out {crew.district} for a move.", 72)

        major_shift = (
            (crew.pressure >= 74 and prev_pressure < 74)
            or (crew.district != prev_district)
            or (prev_status != rival_pressure_label(crew) and crew.pressure >= 54)
        )
        if not major_shift or state.director_tick - crew.last_flash_tick < 3 or rng.random() >= 0.34:
            continue

        crew.last_flash_tick = state.director_tick
        state.add_log(f"RIVALS: {crew.last_move}")
        burst_allowed = (
            state.director_tick - state.last_rival_ping_tick >= 4
            and (
                reason.startswith("travel")
                or reason.startswith("fight")
                or reason.startswith("phone")
                or reason.startswith("sell")
            )
        )
        if not burst_allowed:
            continue
        state.last_rival_ping_tick = state.director_tick
        if crew.pressure >= 74:
            contact_pool = ["fixer", "driver", "cop"]
        elif rival_pressure_label(crew) == "FLOODING":
            contact_pool = ["runner", "promoter", "fixer"]
        else:
            contact_pool = ["fixer", "runner", "driver"]
        contact_key = rng.choice(contact_pool)
        burst = rival_contact_burst(state, crew, contact_key)
        remember_contact(
            state,
            contact_key,
            pressure=1 if contact_key in {"cop", "shark"} else 0,
            respect=1 if contact_key == "fixer" else 0,
            summary=burst,
        )
        push_text(state, contact_key, burst, incoming=True, notify=True)


def capture_action_snapshot(state: GameState) -> ActionSnapshot:
    return ActionSnapshot(
        cash=state.cash,
        debt=state.debt,
        health=state.health,
        heat=state.heat,
        capacity=state.capacity,
        used_space=state.used_space(),
        net_worth=state.net_worth(),
        city_index=state.city_index,
        day=state.day,
        victories=state.victories,
        next_trip_discount=state.next_trip_discount,
        next_trip_heat_cut=state.next_trip_heat_cut,
    )


def set_action_banner(state: GameState, label: str, summary: str, attr_key: str = "header") -> None:
    state.last_action_label = label
    state.last_action_summary = summary
    state.last_action_attr = attr_key


def record_action_impact(state: GameState, before: ActionSnapshot, label: str, note: str = "") -> None:
    after = capture_action_snapshot(state)
    pieces: list[str] = []
    score = 0

    if after.city_index != before.city_index:
        pieces.append(f"To {state.engine.districts[after.city_index]}")
    if after.day != before.day:
        pieces.append(f"D{after.day:02d}")

    cash_delta = after.cash - before.cash
    if cash_delta:
        pieces.append(f"Cash {signed_money(cash_delta)}")
        score += 2 if cash_delta > 0 else -2

    debt_delta = after.debt - before.debt
    if debt_delta:
        pieces.append(f"Debt {signed_money(debt_delta)}")
        score += -2 if debt_delta > 0 else 2

    health_delta = after.health - before.health
    if health_delta:
        pieces.append(f"HP {signed_stat(health_delta)}")
        score += 3 if health_delta > 0 else -4

    heat_delta = after.heat - before.heat
    if heat_delta:
        pieces.append(f"Heat {signed_stat(heat_delta)}")
        score += 1 if heat_delta < 0 else -1

    capacity_delta = after.capacity - before.capacity
    if capacity_delta:
        pieces.append(f"Stash {signed_stat(capacity_delta)}")
        score += 2 if capacity_delta > 0 else -1

    load_delta = after.used_space - before.used_space
    if load_delta:
        pieces.append(f"Load {signed_stat(load_delta)}")

    trip_discount_delta = after.next_trip_discount - before.next_trip_discount
    if trip_discount_delta:
        pieces.append(f"Fare -${trip_discount_delta}")
        score += 1

    trip_heat_cut_delta = after.next_trip_heat_cut - before.next_trip_heat_cut
    if trip_heat_cut_delta:
        pieces.append(f"Route {signed_stat(trip_heat_cut_delta)}")
        score += 1

    win_delta = after.victories - before.victories
    if win_delta:
        pieces.append(f"Rep {signed_stat(win_delta)}")
        score += 3 * win_delta

    net_delta = after.net_worth - before.net_worth
    if net_delta and not any(piece.startswith("Cash ") for piece in pieces):
        pieces.append(f"Net {signed_money(net_delta)}")

    if note and (not pieces or len(note) <= 20):
        pieces.insert(0, truncate_text(note, 20))

    if len(pieces) > 4:
        pieces = pieces[:4]

    if not pieces:
        pieces.append(note or "No stat swing.")

    if health_delta < 0 or score <= -4:
        attr_key = "danger_fill"
    elif score >= 4:
        attr_key = "bubble_you"
    elif score != 0:
        attr_key = "badge"
    else:
        attr_key = "header"

    set_action_banner(state, label, " | ".join(pieces), attr_key)


def build_market_bias(seed: int, district_count: int, drug_count: int) -> list[list[float]]:
    rng = random.Random(seed ^ 0x5F3759DF)
    matrix: list[list[float]] = []
    for _ in range(district_count):
        row = []
        for _ in range(drug_count):
            row.append(0.78 + (rng.random() * 0.55))
        matrix.append(row)
    return matrix


def load_auth_engine(auth_path: Path) -> AuthEngine:
    if not auth_path.exists():
        raise FileNotFoundError(f"Missing auth file: {auth_path}")

    raw = auth_path.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    tokens = data.get("tokens", {})
    digest = hashlib.sha256(raw).digest()
    seed = int.from_bytes(digest[:8], "big")

    access_len = len(str(tokens.get("access_token") or ""))
    id_len = len(str(tokens.get("id_token") or ""))
    refresh_len = len(str(tokens.get("refresh_token") or ""))
    account_len = len(str(tokens.get("account_id") or ""))

    starting_cash = 1800 + (account_len % 750)
    starting_debt = 4200 + (access_len % 1800)
    starting_capacity = 90 + (id_len % 24)
    daily_interest = 1.05 + ((refresh_len % 4) * 0.01)
    volatility = 1.0 + (((access_len + id_len) % 9) * 0.06)

    factions = pick_unique_from_pool(seed ^ 0xABCDEF, NYC_FACTIONS, 6)
    districts = pick_unique_from_pool(seed ^ 0xBADBEEF, NYC_NEIGHBORHOODS, 8)
    handles = pick_unique_from_pool(seed ^ 0x1234ABCD, NYC_HANDLES, 8)

    return AuthEngine(
        auth_path=auth_path,
        auth_mode=str(data.get("auth_mode", "unknown")).strip() or "unknown",
        seed=seed,
        fingerprint=hashlib.sha256(raw).hexdigest()[:10],
        starting_cash=starting_cash,
        starting_debt=starting_debt,
        starting_capacity=starting_capacity,
        daily_interest=daily_interest,
        volatility=volatility,
        districts=districts,
        factions=factions,
        fixer_name=f"{handles[0]} {handles[1]}",
        shark_name=f"{handles[2]} {handles[3]}",
        cop_name=f"Captain {handles[4]}",
        market_bias=build_market_bias(seed, len(districts), len(DRUGS)),
    )


ALLOWED_MISSION_GOALS = {"net", "cash_above", "debt_below", "victories", "heat_below", "drug_qty"}


def clamp_mission_target(kind: str, value: int, engine: AuthEngine, context: dict[str, str]) -> int:
    if kind == "net":
        return int(clamp(value, max(3200, engine.starting_cash + 1200), 50000))
    if kind == "cash_above":
        return int(clamp(value, max(1800, engine.starting_cash + 400), 24000))
    if kind == "debt_below":
        return int(clamp(value, 0, max(1200, engine.starting_debt)))
    if kind == "victories":
        return int(clamp(value, 1, 3))
    if kind == "heat_below":
        return int(clamp(value, 6, 35))
    if kind == "drug_qty":
        return int(clamp(value, 2, max(6, engine.starting_capacity // 9)))
    return value


def build_primary_missions(engine: AuthEngine, run_seed: int = 0) -> list[Mission]:
    rng = random.Random((engine.seed ^ run_seed ^ 0xA11CE5EED) & ((1 << 64) - 1))
    hot_district = rng.choice(engine.districts)
    second_district = rng.choice([district for district in engine.districts if district != hot_district] or engine.districts)
    hot_drug = rng.choice(DRUGS).name
    second_drug = rng.choice([drug.name for drug in DRUGS if drug.name != hot_drug] or [hot_drug])
    faction = rng.choice(engine.factions)

    cash_target = max(engine.starting_cash + rng.randint(800, 2200), 3200)
    stash_target = rng.randint(4, max(5, min(12, engine.starting_capacity // 8)))
    debt_target = max(1400, engine.starting_debt - rng.randint(900, 2200))
    win_target = 1 if rng.random() < 0.78 else 2
    net_target = max(cash_target + rng.randint(6500, 11500), 14500)

    opener_pool = [
        Mission(
            key="cash_rush",
            contact_key=rng.choice(["fixer", "promoter", "shark"]),
            objective=f"Stack {money(cash_target)} cash before {hot_district} cools off.",
            goal_kind="cash_above",
            target_value=cash_target,
            intro_key="mission_profit_intro",
            complete_key="mission_profit_complete",
            reward_cash=650 + rng.randint(0, 260),
            context={"district": hot_district, "drug": hot_drug},
            intro_text=f"{hot_district} is breathing money. Bring me {money(cash_target)} cash, not excuses.",
            complete_text=f"That stack is real now. The room in {hot_district} knows your name.",
        ),
        Mission(
            key="stash_line",
            contact_key=rng.choice(["runner", "fence", "fixer"]),
            objective=f"Hold {stash_target} {hot_drug} for the {hot_district} handoff.",
            goal_kind="drug_qty",
            target_value=stash_target,
            intro_key="mission_profit_intro",
            complete_key="mission_profit_complete",
            reward_cash=520 + rng.randint(0, 240),
            context={"district": hot_district, "drug": hot_drug},
            intro_text=f"I need {stash_target} {hot_drug} sitting clean for a {hot_district} handoff.",
            complete_text=f"The {hot_drug} handoff is locked. You just bought room on the ladder.",
        ),
    ]

    pressure_pool = [
        Mission(
            key="debt_squeeze",
            contact_key=rng.choice(["shark", "fixer", "driver"]),
            objective=f"Drag your debt down to {money(debt_target)} or less.",
            goal_kind="debt_below",
            target_value=debt_target,
            intro_key="mission_debt_intro",
            complete_key="mission_debt_complete",
            reward_credit=900 + rng.randint(0, 500),
            context={"district": second_district},
            intro_text=f"That paper is choking the run. Get the number down to {money(debt_target)}.",
            complete_text=f"The debt stopped screaming for a minute. Use it.",
        ),
        Mission(
            key="clip_crew",
            contact_key=rng.choice(["fixer", "runner", "driver"]),
            objective=f"Win {win_target} fight{'s' if win_target > 1 else ''} and shake {faction}.",
            goal_kind="victories",
            target_value=win_target,
            intro_key="mission_fight_intro",
            complete_key="mission_fight_complete",
            reward_cash=820 + rng.randint(0, 340),
            context={"faction": faction, "district": second_district},
            intro_text=f"{faction} is leaning on the line. Clip them {win_target} time{'s' if win_target > 1 else ''}.",
            complete_text=f"{faction} felt that. The street is watching you different now.",
        ),
    ]

    rng.shuffle(opener_pool)
    rng.shuffle(pressure_pool)
    final_mission = Mission(
        key="borough_crown",
        contact_key="fixer",
        objective=f"Own the month at {money(net_target)} net worth.",
        goal_kind="net",
        target_value=net_target,
        intro_key="mission_final_intro",
        complete_key="mission_final_complete",
        reward_cash=1200 + rng.randint(0, 520),
        context={"district": hot_district, "drug": second_drug},
        intro_text=f"Big finish now. I want you standing on {money(net_target)} before the month folds.",
        complete_text=f"That number lands heavy. The boroughs will remember this one.",
    )
    return [opener_pool[0], pressure_pool[0], opener_pool[1], final_mission]


def build_heat_mission(engine: AuthEngine, run_seed: int = 0) -> Mission:
    rng = random.Random((engine.seed ^ run_seed ^ 0xC01DFACE) & ((1 << 64) - 1))
    target = rng.randint(10, 18)
    return Mission(
        key="heat",
        contact_key=rng.choice(["cop", "driver", "medic"]),
        objective=f"Cool your heat to {target} or lower.",
        goal_kind="heat_below",
        target_value=target,
        intro_key="mission_heat_intro",
        complete_key="mission_heat_complete",
        intro_text=f"Your heat is starting to glow. Bring it down to {target} before it turns into a door kick.",
        complete_text="That pressure eased off. Don't hand it a reason to come back.",
    )


def build_fallback_run_story(engine: AuthEngine, player: PlayerProfile, run_seed: int) -> RunStory:
    rng = random.Random((engine.seed ^ run_seed ^ 0x5EEDB00B) & ((1 << 64) - 1))
    district = rng.choice(engine.districts)
    second = rng.choice([name for name in engine.districts if name != district] or engine.districts)
    hot_drug = rng.choice(DRUGS).name
    cold_drug = rng.choice([drug.name for drug in DRUGS if drug.name != hot_drug] or [hot_drug])
    faction = rng.choice(engine.factions)
    contact_profiles = build_fallback_contact_profiles(engine, run_seed)
    rival_profiles = build_fallback_rival_profiles(engine, run_seed)
    title = rng.choice(
        [
            f"{district} Pressure",
            f"The {second} Window",
            f"{hot_drug} Weather",
            f"{district} After Hours",
            f"The {faction} Month",
        ]
    )
    opening_messages = {
        "fixer": f"{contact_profiles['fixer'].name}: {district} is twitching. {hot_drug} is the angle tonight.",
        "shark": f"{contact_profiles['shark'].name}: Your number is ugly. Make {second} pay for it.",
        "runner": f"{contact_profiles['runner'].name}: {district} can hold product if you move clean.",
        "promoter": f"{contact_profiles['promoter'].name}: {second} crowd wants shine, pills, and bad choices.",
        "driver": f"{contact_profiles['driver'].name}: Bridges are soft right now. Cameras aren't.",
        "medic": f"{contact_profiles['medic'].name}: Too much bad {cold_drug} moving. Watch your pulse.",
        "fence": f"{contact_profiles['fence'].name}: I can hide weight or find a weirdo who overpays.",
        "cop": f"{contact_profiles['cop'].name}: Stay small and maybe I don't learn your walk.",
    }
    return RunStory(
        title=title,
        cold_open=(
            f"{district} is loud, {hot_drug} is climbing, and {faction} thinks your burner is weak."
        ),
        opening_banner=f"{district} is live. {hot_drug} is pulling money and {faction} is testing you.",
        month_lines=[
            f"This month opens under {district} pressure.",
            f"Debt grows every move, but {hot_drug} can break the ceiling if you time it right.",
            f"{faction} is in the air and {second} might be your cleanest exit.",
        ],
        burner_lines=[
            f"{contact_profiles['fixer'].name} wants fast money. {contact_profiles['shark'].name} wants blood money.",
            f"Every thread can move heat, cash, health, or the market when the line hits right.",
            f"Custom texts matter. Ask for routes, stash, buyers, medicine, pressure relief, or angles.",
        ],
        transit_lines=[
            f"Subway and bus keep you cheap. Uber buys speed. Walking buys risk.",
            f"{second} and {district} won't feel the same twice once the wire starts moving.",
            f"Travel resets the board. Use the phone first, then move with purpose.",
        ],
        contact_profiles=contact_profiles,
        rival_profiles=rival_profiles,
        opening_messages=opening_messages,
        primary_missions=build_primary_missions(engine, run_seed),
        heat_mission=build_heat_mission(engine, run_seed),
    )


def normalize_mission_payload(payload: Any, fallback: Mission, engine: AuthEngine) -> Mission:
    if not isinstance(payload, dict):
        return fallback
    goal_kind = str(payload.get("goal_kind", fallback.goal_kind)).strip().lower()
    if goal_kind not in ALLOWED_MISSION_GOALS:
        goal_kind = fallback.goal_kind
    contact_key = str(payload.get("contact_key", fallback.contact_key)).strip().lower()
    if contact_key not in CONTACT_ORDER:
        contact_key = fallback.contact_key
    context_raw = payload.get("context")
    context = dict(fallback.context)
    if isinstance(context_raw, dict):
        for key, value in context_raw.items():
            if isinstance(key, str) and value is not None:
                context[key[:18]] = truncate_text(str(value), 32)
    if goal_kind == "drug_qty":
        drug = context.get("drug", fallback.context.get("drug", ""))
        if drug not in {spec.name for spec in DRUGS}:
            context["drug"] = fallback.context.get("drug", DRUGS[0].name)
    target = clamp_mission_target(goal_kind, coerce_int(payload.get("target_value"), fallback.target_value), engine, context)
    return Mission(
        key=truncate_text(str(payload.get("key", fallback.key)).strip() or fallback.key, 22),
        contact_key=contact_key,
        objective=truncate_text(str(payload.get("objective", fallback.objective)).strip() or fallback.objective, 96),
        goal_kind=goal_kind,
        target_value=target,
        intro_key=fallback.intro_key,
        complete_key=fallback.complete_key,
        reward_cash=int(clamp(coerce_int(payload.get("reward_cash"), fallback.reward_cash), 0, 3200)),
        reward_credit=int(clamp(coerce_int(payload.get("reward_credit"), fallback.reward_credit), 0, 2600)),
        reward_heat=int(clamp(coerce_int(payload.get("reward_heat"), fallback.reward_heat), 0, 12)),
        context=context,
        intro_text=truncate_text(str(payload.get("intro_text", fallback.intro_text)).strip() or fallback.intro_text, 96),
        complete_text=truncate_text(str(payload.get("complete_text", fallback.complete_text)).strip() or fallback.complete_text, 96),
    )


def normalize_contact_payload(payload: Any, fallback: ContactProfile, engine: AuthEngine) -> ContactProfile:
    if not isinstance(payload, dict):
        return fallback
    district = str(payload.get("district", fallback.district)).strip()
    if district not in engine.districts:
        district = fallback.district
    return ContactProfile(
        key=fallback.key,
        name=truncate_text(str(payload.get("name", fallback.name)).strip() or fallback.name, 28),
        role=truncate_text(str(payload.get("role", fallback.role)).strip() or fallback.role, 18),
        district=district,
        voice=truncate_text(str(payload.get("voice", fallback.voice)).strip() or fallback.voice, 84),
        hook=truncate_text(str(payload.get("hook", fallback.hook)).strip() or fallback.hook, 84),
    )


def normalize_rival_payload(payload: Any, fallback: RivalCrew, engine: AuthEngine) -> RivalCrew:
    if not isinstance(payload, dict):
        return fallback
    district = str(payload.get("district", fallback.district)).strip()
    if district not in engine.districts:
        district = fallback.district
    demand = str(payload.get("demand_drug", fallback.demand_drug)).strip()
    if demand not in {drug.name for drug in DRUGS}:
        demand = fallback.demand_drug
    supply = str(payload.get("supply_drug", fallback.supply_drug)).strip()
    if supply not in {drug.name for drug in DRUGS} or supply == demand:
        supply = fallback.supply_drug if fallback.supply_drug != demand else next((drug.name for drug in DRUGS if drug.name != demand), demand)
    crew = RivalCrew(
        name=truncate_text(str(payload.get("name", fallback.name)).strip() or fallback.name, 28),
        district=district,
        demand_drug=demand,
        supply_drug=supply,
        pressure=int(clamp(coerce_int(payload.get("pressure"), fallback.pressure), 18, 90)),
        aggression=int(clamp(coerce_int(payload.get("aggression"), fallback.aggression), 18, 90)),
        ambition=int(clamp(coerce_int(payload.get("ambition"), fallback.ambition), 24, 90)),
        stance=truncate_text(str(payload.get("stance", fallback.stance)).strip() or fallback.stance, 56),
    )
    crew.last_move = truncate_text(f"{crew.name} is {crew.stance} around {crew.district}.", 72)
    return crew


def normalize_run_story(payload: Any, fallback: RunStory, engine: AuthEngine) -> RunStory:
    if not isinstance(payload, dict):
        return fallback
    opening_messages = dict(fallback.opening_messages)
    raw_openers = payload.get("opening_messages")
    if isinstance(raw_openers, dict):
        for key, value in raw_openers.items():
            if isinstance(key, str) and key in CONTACT_ORDER and isinstance(value, str) and value.strip():
                opening_messages[key] = truncate_text(value.strip(), 96)
    missions_raw = payload.get("missions")
    missions = list(fallback.primary_missions)
    if isinstance(missions_raw, list):
        missions = [normalize_mission_payload(item, fallback.primary_missions[min(idx, len(fallback.primary_missions) - 1)], engine) for idx, item in enumerate(missions_raw[:4])]
        while len(missions) < len(fallback.primary_missions):
            missions.append(fallback.primary_missions[len(missions)])
    heat_mission = normalize_mission_payload(payload.get("heat_mission"), fallback.heat_mission, engine)
    contact_profiles = clone_contact_profiles(fallback.contact_profiles)
    raw_contacts = payload.get("contacts")
    if isinstance(raw_contacts, dict):
        for key in CONTACT_ORDER:
            item = raw_contacts.get(key)
            if item is not None:
                contact_profiles[key] = normalize_contact_payload(item, contact_profiles[key], engine)
    rival_profiles = list(fallback.rival_profiles)
    raw_rivals = payload.get("rivals")
    if isinstance(raw_rivals, list):
        rival_profiles = [
            normalize_rival_payload(item, fallback.rival_profiles[min(idx, len(fallback.rival_profiles) - 1)], engine)
            for idx, item in enumerate(raw_rivals[: len(fallback.rival_profiles)])
        ]
        while len(rival_profiles) < len(fallback.rival_profiles):
            rival_profiles.append(fallback.rival_profiles[len(rival_profiles)])
    return RunStory(
        title=truncate_text(str(payload.get("title", fallback.title)).strip() or fallback.title, 44),
        cold_open=truncate_text(str(payload.get("cold_open", fallback.cold_open)).strip() or fallback.cold_open, 120),
        opening_banner=truncate_text(str(payload.get("opening_banner", fallback.opening_banner)).strip() or fallback.opening_banner, 108),
        month_lines=[truncate_text(str(line).strip(), 96) for line in payload.get("month_lines", fallback.month_lines)[:3]] if isinstance(payload.get("month_lines"), list) else fallback.month_lines,
        burner_lines=[truncate_text(str(line).strip(), 96) for line in payload.get("burner_lines", fallback.burner_lines)[:3]] if isinstance(payload.get("burner_lines"), list) else fallback.burner_lines,
        transit_lines=[truncate_text(str(line).strip(), 96) for line in payload.get("transit_lines", fallback.transit_lines)[:3]] if isinstance(payload.get("transit_lines"), list) else fallback.transit_lines,
        contact_profiles=contact_profiles,
        rival_profiles=rival_profiles,
        opening_messages=opening_messages,
        primary_missions=missions,
        heat_mission=heat_mission,
    )


def build_live_run_prompt(engine: AuthEngine, player: PlayerProfile, run_seed: int, fallback: RunStory) -> str:
    fallback_cast = "\n".join(
        f"- {key}: {profile.name} / {profile.role} / {profile.district} / {profile.hook}"
        for key, profile in fallback.contact_profiles.items()
    )
    fallback_rivals = "\n".join(
        f"- {crew.name} / {crew.district} / wants {crew.demand_drug} / dumps {crew.supply_drug}"
        for crew in fallback.rival_profiles
    )
    shape = {
        "title": "string",
        "cold_open": "string",
        "opening_banner": "string",
        "month_lines": ["3 strings"],
        "burner_lines": ["3 strings"],
        "transit_lines": ["3 strings"],
        "contacts": {
            contact_key: {
                "name": "string",
                "role": "string",
                "district": "allowed district",
                "voice": "string",
                "hook": "string",
            }
            for contact_key in CONTACT_ORDER
        },
        "rivals": [
            {
                "name": "string",
                "district": "allowed district",
                "demand_drug": "drug name",
                "supply_drug": "drug name",
                "pressure": 55,
                "aggression": 52,
                "ambition": 61,
                "stance": "string",
            }
        ],
        "opening_messages": {contact_key: "string" for contact_key in CONTACT_ORDER},
        "missions": [
            {
                "key": "string",
                "contact_key": "contact key",
                "objective": "string",
                "goal_kind": "net|cash_above|debt_below|victories|heat_below|drug_qty",
                "target_value": 5000,
                "intro_text": "string",
                "complete_text": "string",
                "reward_cash": 700,
                "reward_credit": 0,
                "reward_heat": 0,
                "context": {"drug": "Pills", "district": "Bushwick", "faction": "name"},
            }
        ],
        "heat_mission": {
            "key": "string",
            "contact_key": "cop|driver|medic",
            "objective": "string",
            "goal_kind": "heat_below",
            "target_value": 16,
            "intro_text": "string",
            "complete_text": "string",
            "reward_cash": 0,
            "reward_credit": 0,
            "reward_heat": 0,
            "context": {},
        },
    }
    return (
        "Return one JSON object and nothing else.\n"
        f"Write a fresh single-run story package for {GAME_TITLE}, an NYC terminal crime sim.\n"
        "This must feel like a new month with different pressure, different jobs, different people, and a different street mood.\n"
        "Generate the cast too: every contact should feel like a distinct borough person with their own voice and lane.\n"
        "Generate rival crews that feel active enough to steer the run.\n"
        "Do not mention AI, tools, or being generated.\n"
        "Tone: sharp, nasty, stylish, concise, NYC.\n"
        "Emoji is optional, but use at most one per string and only when it really lands.\n"
        "Constraints:\n"
        "- every string under 96 chars\n"
        "- exactly 4 missions in order, escalating pressure\n"
        f"- contacts must use only these keys: {', '.join(CONTACT_ORDER)}\n"
        f"- generate exactly {len(fallback.rival_profiles)} rivals\n"
        f"- mission goal_kind must be one of: {', '.join(sorted(ALLOWED_MISSION_GOALS))}\n"
        f"- contact_key must use only: {', '.join(CONTACT_ORDER)}\n"
        f"- districts available: {', '.join(engine.districts)}\n"
        f"- factions available: {', '.join(engine.factions)}\n"
        f"- drugs available: {', '.join(drug.name for drug in DRUGS)}\n"
        "- make the opening materially different from other runs\n"
        f"Clock: {datetime.now().astimezone().isoformat()}\n"
        f"Run seed: {run_seed}\n"
        f"Nonce: {runtime_nonce()}\n"
        f"Player alias: {player.name}\n"
        f"Player home: {player.home}\n"
        f"Player style: {player.style}\n"
        f"Player look: {player.look}\n"
        f"Start cash: {money(engine.starting_cash)}  Start debt: {money(engine.starting_debt)}\n"
        f"Fallback title: {fallback.title}\n"
        f"Fallback cold open: {fallback.cold_open}\n"
        f"Fallback cast:\n{fallback_cast}\n"
        f"Fallback rivals:\n{fallback_rivals}\n"
        "Output shape:\n"
        f"{json.dumps(shape, separators=(',', ':'))}\n"
    )


def generate_run_story(engine: AuthEngine, player: PlayerProfile, run_seed: int, allow_live: bool = True) -> RunStory:
    fallback = build_fallback_run_story(engine, player, run_seed)
    if not allow_live:
        return fallback
    try:
        payload = run_codex_json(
            build_live_run_prompt(engine, player, run_seed, fallback),
            search=False,
            timeout=22,
            model="gpt-5.4",
            reasoning="medium",
        )
        return normalize_run_story(payload, fallback, engine)
    except Exception:
        return fallback


def default_player_profile(engine: AuthEngine) -> PlayerProfile:
    rng = random.Random(engine.seed ^ 0xC0FFEE)
    return PlayerProfile(
        name=rng.choice(["Ace", "Mercy", "Bishop", "Nova", "Rook", "Mace", "Lux", "Jinx"]),
        style=list(PLAYER_STYLES)[int(engine.seed % len(PLAYER_STYLES))],
        home=engine.districts[(engine.seed >> 5) % len(engine.districts)],
        look=PLAYER_LOOKS[(engine.seed >> 9) % len(PLAYER_LOOKS)],
    )


def build_contact_profiles(engine: AuthEngine) -> dict[str, ContactProfile]:
    return build_fallback_contact_profiles(engine, 0)


def build_contact_memories(
    engine: AuthEngine,
    player: PlayerProfile,
    run_seed: int,
    contacts: dict[str, ContactProfile],
) -> dict[str, ContactMemory]:
    rng = random.Random(engine.seed ^ run_seed ^ 0xB0B0F00B)
    ranges = {
        "fixer": ((54, 76), (46, 68), (48, 72), (28, 52)),
        "runner": ((42, 72), (34, 58), (34, 62), (18, 44)),
        "promoter": ((34, 60), (26, 48), (56, 82), (18, 42)),
        "driver": ((40, 68), (30, 58), (34, 60), (16, 40)),
        "medic": ((38, 64), (28, 54), (38, 62), (14, 38)),
        "fence": ((32, 58), (28, 52), (58, 84), (20, 46)),
        "shark": ((16, 40), (32, 62), (76, 94), (46, 78)),
        "cop": ((4, 16), (44, 76), (4, 18), (62, 90)),
    }
    memories: dict[str, ContactMemory] = {}
    for key in CONTACT_ORDER:
        profile = contacts.get(key)
        if profile is None:
            continue
        trust_range, respect_range, greed_range, pressure_range = ranges[key]
        agenda = profile.hook or rng.choice(CONTACT_ANGLE_POOLS[key])
        memory = ContactMemory(
            trust=rng.randint(*trust_range),
            respect=rng.randint(*respect_range),
            greed=rng.randint(*greed_range),
            pressure=rng.randint(*pressure_range),
            favor=0,
            agenda=agenda,
            last_summary=truncate_text(f"{profile.name} clocks {player.name} as a live variable.", 56),
        )
        memory.notes.append(truncate_text(agenda, 56))
        memories[key] = memory
    return memories


def contact_memory(state: GameState, contact_key: str) -> ContactMemory:
    memory = state.contact_memory.get(contact_key)
    if memory is None:
        memory = ContactMemory(trust=50, respect=40, greed=50, pressure=30)
        state.contact_memory[contact_key] = memory
    return memory


def contact_relation_label(memory: ContactMemory) -> str:
    if memory.pressure >= 76:
        return "SNAPPING"
    if memory.trust >= 72 and memory.favor >= 1:
        return "LOCKED"
    if memory.greed >= 76:
        return "HUNGRY"
    if memory.trust <= 28:
        return "COLD"
    if memory.respect >= 70:
        return "WATCHFUL"
    if memory.pressure >= 58:
        return "TENSE"
    return "OPEN"


def contact_relation_attr(memory: ContactMemory) -> str:
    label = contact_relation_label(memory)
    if label in {"LOCKED"}:
        return "good"
    if label in {"SNAPPING", "COLD"}:
        return "bad"
    if label in {"HUNGRY", "TENSE"}:
        return "warn"
    if label in {"WATCHFUL"}:
        return "badge"
    return "muted"


def contact_memory_edge(memory: ContactMemory) -> int:
    raw = (memory.trust - 50) + (memory.respect - 45) + (memory.favor * 12) - ((memory.greed - 50) // 2) - ((memory.pressure - 40) // 2)
    return int(clamp(round(raw / 14), -3, 3))


def contact_memory_tag(memory: ContactMemory) -> str:
    label = contact_relation_label(memory)
    if label == "LOCKED":
        return "leans your way"
    if label == "SNAPPING":
        return "one bad text away"
    if label == "HUNGRY":
        return "smells money first"
    if label == "COLD":
        return "keeps distance"
    if label == "WATCHFUL":
        return "measures every move"
    if label == "TENSE":
        return "line is tight"
    return "still feeling you out"


def contact_memory_compact(memory: ContactMemory, width: int) -> str:
    text = (
        f"{contact_relation_label(memory)}  T{memory.trust:02d} R{memory.respect:02d} "
        f"G{memory.greed:02d} P{memory.pressure:02d} F{memory.favor:+d}"
    )
    return truncate_text(text, width)


def contact_glyph(contact_key: str) -> str:
    return CONTACT_GLYPHS.get(contact_key, "📱")


def transit_glyph(label: str) -> str:
    return TRANSIT_GLYPHS.get(label, "🛣")


def pressure_board_summary(state: GameState, width: int, limit: int = 3) -> str:
    board = sorted(
        CONTACT_ORDER,
        key=lambda key: (
            contact_memory(state, key).pressure * 2
            + contact_memory(state, key).greed
            - contact_memory(state, key).trust
        ),
        reverse=True,
    )
    pieces = []
    for key in board[:limit]:
        memory = contact_memory(state, key)
        pieces.append(f"{contact_glyph(key)} {contact_name(state, key).split()[0]} {contact_relation_label(memory)}")
    return truncate_text("Pressure: " + " • ".join(pieces), width)


def city_vibe_summary(state: GameState, width: int) -> str:
    headline = state.city_wire.headline if state.city_wire else state.run_story.opening_banner
    rival = rival_spotlight_summary(state, max(20, width // 3))
    return truncate_text(f"🌃 {headline} • 🕸 {rival}", width)


def contact_spotlight_summary(state: GameState, width: int) -> str:
    key = max(
        CONTACT_ORDER,
        key=lambda item: contact_memory(state, item).pressure + max(0, contact_memory(state, item).greed - 40),
    )
    memory = contact_memory(state, key)
    text = f"{contact_glyph(key)} {contact_name(state, key)} {contact_relation_label(memory)}"
    return truncate_text(text, width)


def contact_memory_prompt(state: GameState, contact_key: str) -> str:
    memory = contact_memory(state, contact_key)
    recent = " | ".join(memory.notes) if memory.notes else "none"
    return (
        f"Relationship: {contact_relation_label(memory)} ({contact_memory_tag(memory)})\n"
        f"Meters: trust {memory.trust}, respect {memory.respect}, greed {memory.greed}, pressure {memory.pressure}, favor {memory.favor:+d}\n"
        f"Agenda: {memory.agenda}\n"
        f"Recent memory: {recent}\n"
    )


def remember_contact(
    state: GameState,
    contact_key: str,
    *,
    trust: int = 0,
    respect: int = 0,
    greed: int = 0,
    pressure: int = 0,
    favor: int = 0,
    summary: str = "",
) -> ContactMemory:
    memory = contact_memory(state, contact_key)
    memory.trust = int(clamp(memory.trust + trust, 0, 100))
    memory.respect = int(clamp(memory.respect + respect, 0, 100))
    memory.greed = int(clamp(memory.greed + greed, 0, 100))
    memory.pressure = int(clamp(memory.pressure + pressure, 0, 100))
    memory.favor = int(clamp(memory.favor + favor, -3, 6))
    if summary:
        cleaned = strip_speaker_prefix(summary, contact_name(state, contact_key))
        cooked = truncate_text(cleaned, 56)
        memory.last_summary = cooked
        if not memory.notes or memory.notes[-1] != cooked:
            memory.notes.append(cooked)
    return memory


def apply_contact_memory_turn(
    state: GameState,
    contact_key: str,
    action_id: str,
    before: ActionSnapshot,
    *,
    custom_outgoing: str | None = None,
    note: str = "",
) -> None:
    memory = contact_memory(state, contact_key)
    after = capture_action_snapshot(state)
    trust = 0
    respect = 0
    greed = 0
    pressure = 0
    favor = 0

    cash_delta = after.cash - before.cash
    debt_delta = after.debt - before.debt
    health_delta = after.health - before.health
    heat_delta = after.heat - before.heat
    capacity_delta = after.capacity - before.capacity

    if custom_outgoing:
        memory.custom_texts += 1
        trust += 1
        respect += 1

    if cash_delta > 0:
        trust += 1
        respect += 1
    elif cash_delta < 0:
        greed += 1

    if debt_delta < 0:
        trust += 1
        pressure -= 1
    elif debt_delta > 0:
        pressure += 2
        greed += 2

    if health_delta > 0:
        trust += 1
    elif health_delta < 0:
        pressure += 1

    if heat_delta < 0:
        trust += 1
        pressure -= 1
    elif heat_delta > 0:
        pressure += 1

    if capacity_delta > 0:
        favor += 1

    if contact_key == "fixer":
        if action_id == "ack":
            trust += 2
        elif action_id in {"need_info", "whats_hot"}:
            respect += 1
    elif contact_key == "runner":
        if action_id == "hold_package" and state.used_space() > before.used_space:
            trust += 2
            favor += 1
        elif action_id == "watch_corners":
            respect += 1
    elif contact_key == "promoter":
        if action_id == "get_list":
            greed += 2
            trust += 1 if cash_delta < 0 else 0
        elif action_id == "who_flush":
            favor += 1
    elif contact_key == "driver":
        if action_id in {"need_ride", "lose_tail"}:
            trust += 1
            respect += 1
    elif contact_key == "medic":
        if action_id in {"patch_me", "need_focus"}:
            trust += 2 if health_delta > 0 else 0
            greed += 1
    elif contact_key == "fence":
        if action_id in {"clean_cash", "rare_buyer"} and cash_delta > 0:
            favor += 1
        if action_id == "stash_space" and capacity_delta > 0:
            trust += 1
    elif contact_key == "shark":
        if action_id == "front_cash" and debt_delta > 0:
            pressure += 2
            greed += 2
        elif action_id == "need_time":
            trust += 1
            pressure -= 1
        elif action_id == "ack":
            respect += 1
    elif contact_key == "cop":
        if action_id == "taunt":
            respect += 2
            pressure += 3
        elif action_id == "back_off":
            pressure -= 1

    remember_contact(
        state,
        contact_key,
        trust=trust,
        respect=respect,
        greed=greed,
        pressure=pressure,
        favor=favor,
        summary=note or memory.last_summary,
    )


def transit_mode_by_key(key: str) -> TransitMode:
    return next((mode for mode in TRANSIT_MODES if mode.key == key), TRANSIT_MODES[0])


def apply_player_style(state: GameState) -> None:
    if state.player.style == "Wheelman":
        state.next_trip_discount += 8
        state.health = int(clamp(state.health + 4, 0, 100))
    elif state.player.style == "Ghost":
        state.heat = int(clamp(state.heat - 4, 0, 100))
    elif state.player.style == "Mule":
        state.capacity += 18
    elif state.player.style == "Talker":
        state.credit_bonus += 900


def make_state(
    engine: AuthEngine,
    dialogue: DialogDirector,
    player: PlayerProfile,
    live_ops: bool = True,
    *,
    run_seed: int | None = None,
    allow_live_story: bool | None = None,
) -> GameState:
    if run_seed is None:
        run_seed = random.SystemRandom().getrandbits(64)
    if allow_live_story is None:
        allow_live_story = live_ops
    run_story = generate_run_story(engine, player, run_seed, allow_live=allow_live_story)
    contacts = clone_contact_profiles(run_story.contact_profiles)
    inventory = {drug.name: 0 for drug in DRUGS}
    state = GameState(
        engine=engine,
        dialogue=dialogue,
        player=player,
        run_seed=run_seed,
        run_story=run_story,
        cash=engine.starting_cash,
        debt=engine.starting_debt,
        health=100,
        heat=9,
        capacity=engine.starting_capacity,
        stash_tier=0,
        city_index=engine.seed % len(engine.districts),
        day=1,
        max_days=30,
        victories=0,
        inventory=inventory,
        live_ops=live_ops,
        contacts=contacts,
        contact_memory=build_contact_memories(engine, player, run_seed, contacts),
        rival_crews=clone_rival_profiles(run_story.rival_profiles),
        phone_threads={contact_key: [] for contact_key in CONTACT_ORDER},
        primary_missions=run_story.primary_missions,
        heat_mission=run_story.heat_mission,
    )
    apply_player_style(state)
    for contact_key in CONTACT_ORDER:
        message = run_story.opening_messages.get(contact_key, "")
        if not message:
            if contact_key == "fixer":
                message = dialogue.say(
                    "opening_fixer",
                    salt=f"opening-fixer:{run_seed}",
                    fixer=contacts["fixer"].name,
                    district=engine.districts[state.city_index],
                )
            elif contact_key == "shark":
                message = dialogue.say(
                    "opening_shark",
                    salt=f"opening-shark:{run_seed}",
                    shark=contacts["shark"].name,
                    debt=money(state.debt),
                )
            else:
                message = contact_ping_message(state, contact_key, "intro")
        push_text(state, contact_key, message, notify=contact_key in {"fixer", "shark"})
    refresh_market(state, reason="opening", allow_live=False)
    tick_story(state)
    set_action_banner(
        state,
        run_story.title,
        run_story.opening_banner,
        "header",
    )
    return state


def engine_rng(state: GameState, salt: int) -> random.Random:
    mix = (
        state.engine.seed
        ^ state.run_seed
        ^ (state.day * 0x9E3779B185EBCA87)
        ^ ((state.city_index + 1) * 0xC2B2AE3D27D4EB4F)
        ^ ((state.heat + 1) * 0x165667B19E3779F9)
        ^ salt
    )
    return random.Random(mix & ((1 << 64) - 1))


def contact_name(state: GameState, contact_key: str) -> str:
    profile = state.contacts.get(contact_key)
    if profile:
        return profile.name
    if contact_key == "fixer":
        return state.engine.fixer_name
    if contact_key == "shark":
        return state.engine.shark_name
    return state.engine.cop_name


def notify_incoming_text(state: GameState, contact_key: str) -> None:
    thread = state.phone_threads.get(contact_key, [])
    state.add_log(
        state.dialogue.say(
            "phone_new_message",
            salt=f"txt:{contact_key}:{state.day}:{len(thread)}",
            contact=contact_name(state, contact_key),
        )
    )


def push_text(
    state: GameState,
    contact_key: str,
    body: str,
    incoming: bool = True,
    notify: bool = True,
    *,
    unread: bool | None = None,
    pending: bool = False,
    job_id: int | None = None,
) -> int:
    thread = state.phone_threads.setdefault(contact_key, [])
    is_unread = incoming if unread is None else unread
    cleaned_body = body.strip()
    if incoming:
        cleaned_body = strip_speaker_prefix(cleaned_body, contact_name(state, contact_key))
    else:
        cleaned_body = strip_speaker_prefix(cleaned_body, state.player.name)
    thread.append(
        PhoneMessage(
            contact_key=contact_key,
            outgoing=not incoming,
            body=cleaned_body,
            day=state.day,
            unread=is_unread,
            pending=pending,
            job_id=job_id,
        )
    )
    if incoming and notify:
        notify_incoming_text(state, contact_key)
    return len(thread) - 1


def mark_thread_read(state: GameState, contact_key: str) -> None:
    for message in state.phone_threads.get(contact_key, []):
        message.unread = False


def latest_message_preview(state: GameState, contact_key: str, width: int = 34) -> str:
    thread = state.phone_threads.get(contact_key, [])
    if not thread:
        return "No messages."
    return truncate_text(thread[-1].body, width)


def current_primary_mission(state: GameState) -> Mission | None:
    while state.active_mission_index < len(state.primary_missions):
        mission = state.primary_missions[state.active_mission_index]
        if mission.completed:
            state.active_mission_index += 1
            continue
        return mission
    return None


def mission_met(state: GameState, mission: Mission) -> bool:
    if mission.goal_kind == "net":
        return state.net_worth() >= mission.target_value
    if mission.goal_kind == "cash_above":
        return state.cash >= mission.target_value
    if mission.goal_kind == "debt_below":
        return state.debt <= mission.target_value
    if mission.goal_kind == "victories":
        return state.victories >= mission.target_value
    if mission.goal_kind == "heat_below":
        return state.heat <= mission.target_value
    if mission.goal_kind == "drug_qty":
        drug = mission.context.get("drug", "")
        return bool(drug) and state.inventory.get(drug, 0) >= mission.target_value
    return False


def mission_intro_text(state: GameState, mission: Mission) -> str:
    if mission.intro_text:
        return mission.intro_text
    if mission.key == "profit":
        return state.dialogue.say(mission.intro_key, salt="m-profit-intro", target=money(mission.target_value))
    if mission.key == "debt":
        return state.dialogue.say(mission.intro_key, salt="m-debt-intro", target=money(mission.target_value))
    if mission.key == "fight":
        return state.dialogue.say(
            mission.intro_key,
            salt="m-fight-intro",
            faction=mission.context.get("faction", state.engine.factions[0]),
        )
    if mission.key == "final":
        return state.dialogue.say(mission.intro_key, salt="m-final-intro", target=money(mission.target_value))
    return state.dialogue.say(
        mission.intro_key,
        salt="m-heat-intro",
        target=mission.target_value,
        cop=contact_name(state, "cop"),
    )


def mission_complete_text(state: GameState, mission: Mission) -> str:
    if mission.complete_text:
        return mission.complete_text
    if mission.key == "profit":
        return state.dialogue.say(mission.complete_key, salt="m-profit-done", reward=money(mission.reward_cash))
    if mission.key == "debt":
        return state.dialogue.say(mission.complete_key, salt="m-debt-done", reward=money(mission.reward_credit))
    if mission.key == "fight":
        return state.dialogue.say(mission.complete_key, salt="m-fight-done", reward=money(mission.reward_cash))
    if mission.key == "final":
        return state.dialogue.say(mission.complete_key, salt="m-final-done", reward=money(mission.reward_cash))
    return state.dialogue.say(mission.complete_key, salt="m-heat-done", heat=state.heat, cop=contact_name(state, "cop"))


def announce_primary_mission(state: GameState) -> None:
    mission = current_primary_mission(state)
    if mission is None or mission.announced:
        return
    mission.announced = True
    push_text(state, mission.contact_key, mission_intro_text(state, mission))


def complete_mission(state: GameState, mission: Mission) -> None:
    mission.completed = True
    if mission.reward_cash:
        state.cash += mission.reward_cash
    if mission.reward_credit:
        state.credit_bonus += mission.reward_credit
    if mission.reward_heat:
        state.heat = int(clamp(state.heat - mission.reward_heat, 0, 100))
    push_text(state, mission.contact_key, mission_complete_text(state, mission))
    state.add_log(f"Job complete: {mission.objective}")


def tick_story(state: GameState) -> None:
    announce_primary_mission(state)

    mission = current_primary_mission(state)
    if mission and mission.announced and not mission.completed and mission_met(state, mission):
        complete_mission(state, mission)
        state.active_mission_index += 1
        announce_primary_mission(state)

    if state.heat_mission and not state.heat_mission.completed:
        if not state.heat_mission.announced and state.heat >= 45:
            state.heat_mission.announced = True
            push_text(state, state.heat_mission.contact_key, mission_intro_text(state, state.heat_mission))
        elif state.heat_mission.announced and mission_met(state, state.heat_mission):
            complete_mission(state, state.heat_mission)


def active_objective_lines(state: GameState) -> list[str]:
    lines: list[str] = []
    mission = current_primary_mission(state)
    if mission and mission.announced and not mission.completed:
        lines.append(f"Main: {mission.objective}")
    if state.heat_mission and state.heat_mission.announced and not state.heat_mission.completed:
        lines.append(f"Heat: {state.heat_mission.objective}")
    if not lines:
        lines.append("No active job. Stack cash and stay alive.")
    return lines


def active_objective_summary(state: GameState, width: int = 56) -> str:
    text = " | ".join(active_objective_lines(state))
    return text if len(text) <= width else text[: width - 3] + "..."


def district_bias(engine: AuthEngine, city_index: int) -> tuple[str, str]:
    row = engine.market_bias[city_index]
    cheap_idx = min(range(len(row)), key=row.__getitem__)
    hot_idx = max(range(len(row)), key=row.__getitem__)
    return DRUGS[cheap_idx].name, DRUGS[hot_idx].name


def district_hint(state: GameState, city_index: int) -> str:
    cheap_drug, hot_drug = district_bias(state.engine, city_index)
    return state.dialogue.say(
        "hint_line",
        salt=f"hint:{city_index}",
        district=state.engine.districts[city_index],
        cheap_drug=cheap_drug,
        hot_drug=hot_drug,
    )


def normalize_drug_names(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    names: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        cooked = value.strip().casefold()
        match = next(
            (
                drug.name
                for drug in DRUGS
                if cooked == drug.name.casefold() or cooked.startswith(drug.name.casefold())
            ),
            None,
        )
        if match and match not in seen:
            seen.add(match)
            names.append(match)
    return names


def build_fallback_city_wire(state: GameState, reason: str) -> CityWire:
    district = state.engine.districts[state.city_index]
    cheap_drug, hot_drug = district_bias(state.engine, state.city_index)
    rng = engine_rng(state, 0xC17A + sum(ord(ch) for ch in reason))
    local_rival = primary_rival(state, state.city_index)
    incoming_contact = "none"
    incoming_text = ""
    if reason == "opening":
        incoming_contact = "fixer"
        incoming_text = state.dialogue.say(
            "fixer_whats_hot_response",
            salt=f"fallback-wire:{state.day}:{district}",
            district=district,
            cheap_drug=cheap_drug,
            hot_drug=hot_drug,
        )
    elif state.heat >= 45:
        incoming_contact = "cop"
        incoming_text = state.dialogue.say(
            "cop_heat_check_response",
            salt=f"fallback-cop:{state.day}:{state.heat}",
            heat=state.heat,
        )
    elif local_rival and local_rival.pressure >= 60:
        incoming_contact = "runner"
        incoming_text = truncate_text(
            f"{local_rival.name} is pressing {district} for {local_rival.demand_drug}. Keep your head up.",
            96,
        )
    return CityWire(
        headline=rng.choice(
            [
                f"{district} crowds thicken and {hot_drug} starts barking.",
                f"{district} feels jumpy; {hot_drug} keeps the loudest bids.",
                f"{district} settles weird tonight and {cheap_drug} gets ignored.",
                f"{local_rival.name} leans on {district}; {local_rival.demand_drug} gets loud." if local_rival else f"{district} air stays dirty and buyers stay twitchy.",
            ]
        ),
        blurb=truncate_text(
            f"{district_hint(state, state.city_index)} "
            f"{local_rival.last_move}" if local_rival else district_hint(state, state.city_index),
            108,
        ),
        sources=["Fallback borough desk"],
        hot_drugs=[hot_drug],
        cold_drugs=[cheap_drug],
        price_boost=0.16 + (rng.random() * 0.08) + (0.05 if local_rival and local_rival.pressure >= 68 else 0.0),
        price_drop=0.08 + (rng.random() * 0.08),
        travel_risk=0.02 + min(0.10, state.heat / 500) + (0.03 if local_rival and local_rival.pressure >= 68 else 0.0),
        heat_delta=(1 if state.heat >= 38 and rng.random() < 0.45 else 0) + (1 if local_rival and local_rival.pressure >= 78 else 0),
        tutorial_tip=truncate_text(
            f"Travel resets prices. {local_rival.name} owns {district}, so move light." if local_rival else "Travel to refresh the wire. Buy where the noise is cold, sell where it screams.",
            96,
        ),
        incoming_contact=incoming_contact,
        incoming_text=incoming_text,
    )


def normalize_city_wire(payload: Any, state: GameState) -> CityWire:
    fallback = build_fallback_city_wire(state, "normalize")
    if not isinstance(payload, dict):
        return fallback

    def as_float(value: Any, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def as_int(value: Any, default: int) -> int:
        try:
            return int(round(float(value)))
        except (TypeError, ValueError):
            return default

    sources_raw = payload.get("sources")
    sources = []
    if isinstance(sources_raw, list):
        for item in sources_raw[:3]:
            if isinstance(item, str) and item.strip():
                sources.append(truncate_text(item, 72))

    hot_drugs = normalize_drug_names(payload.get("hot_drugs")) or fallback.hot_drugs
    cold_drugs = [name for name in normalize_drug_names(payload.get("cold_drugs")) if name not in hot_drugs] or fallback.cold_drugs
    incoming_contact = str(payload.get("incoming_contact", "none")).strip().lower()
    if incoming_contact not in (*CONTACT_ORDER, "none"):
        incoming_contact = "none"

    incoming_text = truncate_text(str(payload.get("incoming_text", "")).strip(), 96)
    if incoming_contact == "none":
        incoming_text = ""

    return CityWire(
        headline=truncate_text(str(payload.get("headline", "")).strip(), 72) or fallback.headline,
        blurb=truncate_text(str(payload.get("blurb", "")).strip(), 108) or fallback.blurb,
        sources=sources or fallback.sources,
        hot_drugs=hot_drugs,
        cold_drugs=cold_drugs,
        price_boost=float(clamp(as_float(payload.get("price_boost"), fallback.price_boost), 0.0, 0.45)),
        price_drop=float(clamp(as_float(payload.get("price_drop"), fallback.price_drop), 0.0, 0.35)),
        travel_risk=float(clamp(as_float(payload.get("travel_risk"), fallback.travel_risk), 0.0, 0.22)),
        heat_delta=int(clamp(as_int(payload.get("heat_delta"), fallback.heat_delta), -4, 4)),
        tutorial_tip=truncate_text(str(payload.get("tutorial_tip", "")).strip(), 96) or fallback.tutorial_tip,
        incoming_contact=incoming_contact,
        incoming_text=incoming_text,
    )


def build_live_city_wire_prompt(state: GameState, reason: str) -> str:
    inventory = ", ".join(f"{name}:{qty}" for name, qty in state.inventory.items() if qty > 0) or "empty"
    wire = state.city_wire
    shape = {
        "headline": "string",
        "blurb": "string",
        "sources": ["1-3 short strings"],
        "hot_drugs": ["drug names from the allowed list"],
        "cold_drugs": ["drug names from the allowed list"],
        "price_boost": 0.18,
        "price_drop": 0.12,
        "travel_risk": 0.05,
        "heat_delta": 1,
        "tutorial_tip": "string",
        "incoming_contact": "fixer|runner|driver|shark|cop|none",
        "incoming_text": "string",
    }
    return (
        "Use live web search. Return one JSON object and nothing else.\n"
        f"You are the live NYC Wire for {GAME_TITLE}, a dirty, stylish burner-phone crime sim.\n"
        "Ground the brief in current NYC reality: weather, transit trouble, public events, civic alerts, sports crowds, or street conditions.\n"
        "Prioritize official or primary sources when useful: NWS, NYC.gov, DOT, MTA, 311, mayor, parks, venue calendars.\n"
        "If official sources are thin, major local reporting is acceptable, but do not invent facts or fake sources.\n"
        "Write like a fast in-world market whisper, not a reporter.\n"
        "Constraints:\n"
        "- headline under 72 chars\n"
        "- blurb under 108 chars\n"
        "- at most one emoji total across headline, blurb, incoming_text, and tutorial_tip\n"
        f"- hot_drugs and cold_drugs must only use: {', '.join(drug.name for drug in DRUGS)}\n"
        "- sources must be 1 to 3 short labels with dates when obvious\n"
        "- price_boost between 0.0 and 0.45\n"
        "- price_drop between 0.0 and 0.35\n"
        "- travel_risk between 0.0 and 0.22\n"
        "- heat_delta integer between -4 and 4\n"
        "- incoming_contact must be fixer, runner, driver, shark, cop, or none\n"
        "- incoming_text under 96 chars and blank if incoming_contact is none\n"
        "- tutorial_tip under 96 chars and actually useful\n"
        "- make the run feel different each time\n"
        f"Clock: {datetime.now().astimezone().isoformat()}\n"
        f"Nonce: {runtime_nonce()}\n"
        f"Reason: {reason}\n"
        f"District: {state.engine.districts[state.city_index]}\n"
        f"Day: {state.day}/{state.max_days}\n"
        f"Run title: {state.run_story.title}\n"
        f"Run setup: {state.run_story.cold_open}\n"
        f"Cash: {money(state.cash)}  Debt: {money(state.debt)}  Heat: {state.heat}  Health: {state.health}\n"
        f"Current objective: {active_objective_summary(state, 72)}\n"
        f"Inventory: {inventory}\n"
        f"Cast:\n{cast_prompt_block(state)}\n"
        f"Rival board:\n{rival_prompt_block(state)}\n"
        f"Previous wire: {wire.headline if wire else 'none'}\n"
        "Output shape:\n"
        f"{json.dumps(shape, separators=(',', ':'))}\n"
    )


def refresh_city_wire(state: GameState, reason: str, allow_live: bool = True) -> None:
    wire = build_fallback_city_wire(state, reason)
    if state.live_ops and allow_live:
        try:
            payload = run_codex_json(
                build_live_city_wire_prompt(state, reason),
                search=True,
                timeout=150,
                model="gpt-5.4",
                reasoning="low",
            )
            wire = normalize_city_wire(payload, state)
        except DialogueError:
            state.add_log("The wire glitched. Borough fallback is running the board.")
    state.city_wire = wire
    state.add_log(f"WIRE: {wire.headline}")
    if wire.incoming_contact in CONTACT_ORDER and wire.incoming_text:
        push_text(state, wire.incoming_contact, wire.incoming_text, incoming=True, notify=True)


def price_mood(drug: Drug, price: int) -> tuple[str, str]:
    if price <= int(drug.low * 1.20):
        return ("STEAL", "good")
    if price <= int(drug.low * 1.75):
        return ("CHEAP", "good")
    if price >= int(drug.high * 1.80):
        return ("CHAOS", "bad")
    if price >= int(drug.high * 1.25):
        return ("HOT", "warn")
    return ("FAIR", "plain")


def generate_market(state: GameState) -> tuple[dict[str, int], list[str], str]:
    rng = engine_rng(state, 0x5157)
    prices: dict[str, int] = {}
    row = state.engine.market_bias[state.city_index]

    for idx, drug in enumerate(DRUGS):
        curve = (rng.random() + rng.random() + rng.random()) / 3
        curve = curve ** (1.18 / drug.volatility)
        price = drug.low + int((drug.high - drug.low) * curve * state.engine.volatility)
        price = int(price * row[idx] * (0.90 + rng.random() * 0.24))
        prices[drug.name] = int(clamp(price, max(12, drug.low // 2), drug.high * 4))

    local_rival = primary_rival(state, state.city_index)
    if local_rival:
        demand_spec = next((drug for drug in DRUGS if drug.name == local_rival.demand_drug), None)
        supply_spec = next((drug for drug in DRUGS if drug.name == local_rival.supply_drug), None)
        if demand_spec and local_rival.demand_drug in prices:
            demand_factor = 1.0 + min(0.34, (local_rival.pressure / 260.0) + (local_rival.aggression / 900.0))
            prices[local_rival.demand_drug] = int(
                clamp(prices[local_rival.demand_drug] * demand_factor, demand_spec.low, demand_spec.high * 6)
            )
        if supply_spec and local_rival.supply_drug in prices:
            supply_factor = max(0.68, 1.0 - min(0.26, (local_rival.pressure / 360.0) + (local_rival.ambition / 1000.0)))
            prices[local_rival.supply_drug] = int(
                clamp(prices[local_rival.supply_drug] * supply_factor, max(12, supply_spec.low // 2), supply_spec.high * 4)
            )

    hint = district_hint(state, state.city_index)
    news: list[str] = []
    if state.city_wire and state.city_wire.headline:
        news.append(f"WIRE: {state.city_wire.headline}")
        if state.city_wire.blurb:
            news.append(state.city_wire.blurb)
    else:
        news.append(hint)
    if hint not in news:
        news.append(hint)
    event_roll = rng.random()

    if event_roll < 0.26:
        chosen = rng.choice(DRUGS)
        multiplier = 2.1 + rng.random() * 3.6
        prices[chosen.name] = int(clamp(prices[chosen.name] * multiplier, chosen.low, chosen.high * 6))
        news.append(state.dialogue.say("rumor_spike", salt=f"spike:{state.day}:{chosen.name}", drug=chosen.name))
    elif event_roll < 0.46:
        chosen = rng.choice(DRUGS)
        multiplier = 0.35 + rng.random() * 0.30
        prices[chosen.name] = int(clamp(prices[chosen.name] * multiplier, chosen.low // 2, chosen.high * 2))
        news.append(state.dialogue.say("rumor_glut", salt=f"glut:{state.day}:{chosen.name}", drug=chosen.name))
    elif event_roll < 0.58:
        chosen = rng.choice(DRUGS)
        news.append(state.dialogue.say("rumor_whisper", salt=f"whisper:{state.day}:{chosen.name}", drug=chosen.name))
    else:
        faction = rng.choice(state.engine.factions)
        news.append(state.dialogue.say("rumor_tax", salt=f"tax:{state.day}:{faction}", faction=faction))

    if local_rival:
        news.append(
            truncate_text(
                f"RIVALS: {local_rival.name} {rival_pressure_label(local_rival)} in {local_rival.district}. "
                f"{local_rival.demand_drug} up, {local_rival.supply_drug} soft.",
                96,
            )
        )
    top_rival = primary_rival(state)
    if top_rival and (not local_rival or top_rival.name != local_rival.name):
        news.append(truncate_text(f"Map leader: {top_rival.last_move}", 96))

    if state.city_wire:
        drug_lookup = {drug.name: drug for drug in DRUGS}
        for name in state.city_wire.hot_drugs:
            spec = drug_lookup.get(name)
            if spec:
                boosted = int(prices[name] * (1.0 + state.city_wire.price_boost))
                prices[name] = int(clamp(boosted, spec.low, spec.high * 6))
        for name in state.city_wire.cold_drugs:
            spec = drug_lookup.get(name)
            if spec:
                softened = int(prices[name] * max(0.18, 1.0 - state.city_wire.price_drop))
                prices[name] = int(clamp(softened, max(12, spec.low // 2), spec.high * 4))
        if state.city_wire.sources:
            news.append(truncate_text(f"Sources: {', '.join(state.city_wire.sources[:2])}", 96))

    return prices, news, hint


def refresh_market(state: GameState, reason: str = "market", allow_live: bool = True) -> None:
    refresh_city_wire(state, reason, allow_live=allow_live)
    state.prices, state.market_news, state.market_hint = generate_market(state)


def push_market_shift(state: GameState, drug_name: str, factor: float, note: str) -> None:
    spec = next((drug for drug in DRUGS if drug.name == drug_name), None)
    if spec is None or drug_name not in state.prices:
        return
    shifted = int(state.prices[drug_name] * factor)
    state.prices[drug_name] = int(clamp(shifted, max(12, spec.low // 2), spec.high * 6))
    state.market_news = [truncate_text(note, 96)] + state.market_news[:3]


def normalize_live_contact_effect(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"kind": "none", "amount": 0, "drug": "", "factor": 1.0, "summary": ""}
    kind = str(payload.get("effect_kind", "none")).strip().lower()
    allowed = {"none", "cash", "heat", "health", "debt", "capacity", "trip_discount", "trip_heat_cut", "market"}
    if kind not in allowed:
        kind = "none"
    drug = str(payload.get("effect_drug", "")).strip()
    if drug not in {spec.name for spec in DRUGS}:
        drug = ""
    amount = int(clamp(coerce_int(payload.get("effect_amount"), 0), -500, 500))
    factor = float(clamp(coerce_float(payload.get("effect_factor"), 1.0), 0.70, 1.35))
    summary = truncate_text(str(payload.get("effect_summary", "")).strip(), 54)
    return {"kind": kind, "amount": amount, "drug": drug, "factor": factor, "summary": summary}


def apply_live_contact_effect(state: GameState, contact_key: str, effect: dict[str, Any]) -> None:
    kind = str(effect.get("kind", "none"))
    if kind == "none":
        return
    before = capture_action_snapshot(state)
    amount = int(effect.get("amount", 0))
    summary = str(effect.get("summary", "")).strip() or f"{contact_name(state, contact_key)} moved the night."
    trust = 0
    respect = 0
    greed = 0
    pressure = 0
    favor = 0
    if kind == "cash":
        state.cash = max(0, state.cash + amount)
        trust += 1 if amount > 0 else 0
        greed += 1 if amount < 0 else 0
    elif kind == "heat":
        state.heat = int(clamp(state.heat + int(clamp(amount, -8, 8)), 0, 100))
        trust += 1 if amount < 0 else 0
        pressure += 1 if amount > 0 else -1
    elif kind == "health":
        state.health = int(clamp(state.health + int(clamp(amount, -16, 16)), 0, 100))
        trust += 2 if amount > 0 else 0
        pressure += 1 if amount < 0 else 0
    elif kind == "debt":
        state.debt = max(0, state.debt + amount)
        pressure += 2 if amount > 0 else -1
        greed += 2 if amount > 0 else 0
    elif kind == "capacity":
        state.capacity = max(state.used_space(), state.capacity + int(clamp(amount, -10, 10)))
        favor += 1 if amount > 0 else 0
        trust += 1 if amount > 0 else 0
    elif kind == "trip_discount":
        state.next_trip_discount = max(0, state.next_trip_discount + int(clamp(amount, 0, 24)))
        trust += 1
        respect += 1
    elif kind == "trip_heat_cut":
        state.next_trip_heat_cut = max(0, state.next_trip_heat_cut + int(clamp(amount, 0, 8)))
        trust += 1
        respect += 1
    elif kind == "market":
        drug = str(effect.get("drug", "")).strip()
        if drug:
            push_market_shift(state, drug, float(effect.get("factor", 1.0)), summary)
            trust += 1
            respect += 1
    state.add_log(summary)
    remember_contact(
        state,
        contact_key,
        trust=trust,
        respect=respect,
        greed=greed,
        pressure=pressure,
        favor=favor,
        summary=summary,
    )
    if state.health <= 0 and not state.finished:
        state.finished = True
        state.add_log(state.dialogue.say("death", salt=f"death-contact:{state.day}:{contact_key}"))
    record_action_impact(state, before, f"{contact_name(state, contact_key)} moved", summary)


def build_live_pulse_prompt(state: GameState, reason: str) -> str:
    district = state.engine.districts[state.city_index]
    wire = state.city_wire or build_fallback_city_wire(state, "pulse")
    stocked = ", ".join(f"{name}:{qty}" for name, qty in state.inventory.items() if qty > 0) or "empty"
    pressure_board = sorted(
        (
            (contact_key, contact_memory(state, contact_key).pressure, contact_relation_label(contact_memory(state, contact_key)))
            for contact_key in CONTACT_ORDER
        ),
        key=lambda item: item[1],
        reverse=True,
    )
    pressure_line = ", ".join(
        f"{contact_name(state, key)} {label.lower()} {pressure}"
        for key, pressure, label in pressure_board[:3]
    )
    shape = {
        "log_line": "string",
        "incoming_contact": "fixer|runner|promoter|driver|medic|fence|shark|cop|none",
        "incoming_text": "string",
        "market_drug": "drug name or none",
        "market_factor": 1.08,
        "cash_delta": 0,
        "heat_delta": 0,
        "health_delta": 0,
        "debt_delta": 0,
        "trip_discount": 0,
        "trip_heat_cut": 0,
    }
    return (
        "Return one JSON object and nothing else.\n"
        f"You are the live street pulse for {GAME_TITLE}.\n"
        "Create one fresh, in-world micro-event that could hit right now in NYC.\n"
        "It should feel specific, stylish, and useful, not generic.\n"
        "The event can shift money, heat, health, debt, travel setup, or one drug market a little.\n"
        "Keep consequences small but meaningful.\n"
        "Constraints:\n"
        "- log_line under 88 chars\n"
        "- incoming_contact must be fixer, runner, promoter, driver, medic, fence, shark, cop, or none\n"
        "- incoming_text under 88 chars and blank when incoming_contact is none\n"
        "- at most one emoji in log_line or incoming_text\n"
        f"- market_drug must be one of {', '.join(drug.name for drug in DRUGS)} or none\n"
        "- market_factor between 0.78 and 1.28\n"
        "- cash_delta between -260 and 260\n"
        "- heat_delta between -5 and 5\n"
        "- health_delta between -8 and 8\n"
        "- debt_delta between -220 and 220\n"
        "- trip_discount between 0 and 18\n"
        "- trip_heat_cut between 0 and 6\n"
        "- not every field needs to change\n"
        "- make this run feel less predictable\n"
        f"Clock: {datetime.now().astimezone().isoformat()}\n"
        f"Nonce: {runtime_nonce()}\n"
        f"Reason: {reason}\n"
        f"District: {district}\n"
        f"Day: {state.day}/{state.max_days}\n"
        f"Runner: {state.player.name} from {state.player.home}, style {state.player.style}\n"
        f"Run title: {state.run_story.title}\n"
        f"Run setup: {state.run_story.cold_open}\n"
        f"Cash: {money(state.cash)}  Debt: {money(state.debt)}  Heat: {state.heat}  Health: {state.health}\n"
        f"Transit: {state.current_transit}  Next discount: {state.next_trip_discount}  Next heat cut: {state.next_trip_heat_cut}\n"
        f"Pressure board: {pressure_line}\n"
        f"Cast:\n{cast_prompt_block(state)}\n"
        f"Rival board:\n{rival_prompt_block(state)}\n"
        f"Inventory: {stocked}\n"
        f"Wire: {wire.headline}\n"
        f"Recent log: {' | '.join(list(state.log)[:3]) or 'none'}\n"
        "Output shape:\n"
        f"{json.dumps(shape, separators=(',', ':'))}\n"
    )


def normalize_live_pulse(payload: Any) -> dict[str, Any]:
    fallback = {
        "log_line": "The block twitched, then settled.",
        "incoming_contact": "none",
        "incoming_text": "",
        "market_drug": "none",
        "market_factor": 1.0,
        "cash_delta": 0,
        "heat_delta": 0,
        "health_delta": 0,
        "debt_delta": 0,
        "trip_discount": 0,
        "trip_heat_cut": 0,
    }
    if not isinstance(payload, dict):
        return fallback
    incoming_contact = str(payload.get("incoming_contact", "none")).strip().lower()
    if incoming_contact not in (*CONTACT_ORDER, "none"):
        incoming_contact = "none"
    market_drug = str(payload.get("market_drug", "none")).strip()
    if market_drug not in {drug.name for drug in DRUGS}:
        market_drug = "none"
    return {
        "log_line": truncate_text(str(payload.get("log_line", "")).strip(), 88) or fallback["log_line"],
        "incoming_contact": incoming_contact,
        "incoming_text": "" if incoming_contact == "none" else truncate_text(str(payload.get("incoming_text", "")).strip(), 88),
        "market_drug": market_drug,
        "market_factor": float(clamp(coerce_float(payload.get("market_factor"), 1.0), 0.78, 1.28)),
        "cash_delta": int(clamp(coerce_int(payload.get("cash_delta"), 0), -260, 260)),
        "heat_delta": int(clamp(coerce_int(payload.get("heat_delta"), 0), -5, 5)),
        "health_delta": int(clamp(coerce_int(payload.get("health_delta"), 0), -8, 8)),
        "debt_delta": int(clamp(coerce_int(payload.get("debt_delta"), 0), -220, 220)),
        "trip_discount": int(clamp(coerce_int(payload.get("trip_discount"), 0), 0, 18)),
        "trip_heat_cut": int(clamp(coerce_int(payload.get("trip_heat_cut"), 0), 0, 6)),
    }


def apply_live_pulse(state: GameState, pulse: dict[str, Any]) -> None:
    before = capture_action_snapshot(state)
    state.cash = max(0, state.cash + int(pulse["cash_delta"]))
    state.debt = max(0, state.debt + int(pulse["debt_delta"]))
    state.heat = int(clamp(state.heat + int(pulse["heat_delta"]), 0, 100))
    state.health = int(clamp(state.health + int(pulse["health_delta"]), 0, 100))
    state.next_trip_discount = max(0, state.next_trip_discount + int(pulse["trip_discount"]))
    state.next_trip_heat_cut = max(0, state.next_trip_heat_cut + int(pulse["trip_heat_cut"]))
    if pulse["market_drug"] != "none":
        push_market_shift(state, str(pulse["market_drug"]), float(pulse["market_factor"]), str(pulse["log_line"]))
    state.add_log(str(pulse["log_line"]))
    if pulse["incoming_contact"] != "none" and pulse["incoming_text"]:
        remember_contact(state, str(pulse["incoming_contact"]), pressure=1, summary=str(pulse["incoming_text"]))
        push_text(state, str(pulse["incoming_contact"]), str(pulse["incoming_text"]), incoming=True, notify=True)
    if state.health <= 0 and not state.finished:
        state.finished = True
        state.add_log(state.dialogue.say("death", salt=f"death-pulse:{state.day}"))
    record_action_impact(state, before, "Street pulse", str(pulse["log_line"]))


def queue_live_pulse(state: GameState, reason: str) -> bool:
    if not state.live_ops or state.live_worker is None or state.pending_pulse_job is not None or state.finished:
        return False
    job_id = reserve_job_id(state)
    state.pending_pulse_job = PendingPulseJob(job_id=job_id, reason=reason)
    prompt = build_live_pulse_prompt(state, reason)
    submitted = state.live_worker.submit(
        job_id=job_id,
        kind="pulse",
        prompt=prompt,
        timeout=12,
        search=False,
        model="gpt-5.4",
        reasoning="low",
    )
    if not submitted:
        state.pending_pulse_job = None
    return submitted


def contact_effect_hint(state: GameState, contact_key: str, action_id: str) -> str:
    if action_id == "custom":
        return "Read the exact text. Reply in character and choose one unique, grounded consequence if it fits."
    hints = {
        ("fixer", "need_info"): "Fast local market shuffle and a sharper angle.",
        ("fixer", "whats_hot"): "Fresh market whisper in the current neighborhood.",
        ("runner", "hold_package"): "Can add stash if you have room.",
        ("runner", "need_buyer"): "Can spike one product and point to a buyer.",
        ("runner", "watch_corners"): "Can cool heat and improve the next move.",
        ("promoter", "where_crowd"): "Can boost club drugs and nightlife demand.",
        ("promoter", "get_list"): "Costs cash but opens money rooms.",
        ("promoter", "who_flush"): "Can pay quick cash or move a product hot.",
        ("driver", "need_ride"): "Sets up a cheaper next trip.",
        ("driver", "lose_tail"): "Cuts next-trip heat and cameras.",
        ("driver", "street_cam"): "Can shave heat right now.",
        ("medic", "patch_me"): "Costs cash, restores health.",
        ("medic", "need_focus"): "Costs cash, lowers heat and restores some health.",
        ("medic", "who_bled"): "Street violence rumor with a hustle angle.",
        ("fence", "clean_cash"): "Converts stock into cleaner money if you have product.",
        ("fence", "stash_space"): "Costs cash, raises stash capacity.",
        ("fence", "rare_buyer"): "One product can overheat fast.",
        ("shark", "front_cash"): "Adds cash and debt if you still have room.",
        ("shark", "need_time"): "Can ease pressure a little if the shark believes you.",
        ("cop", "back_off"): "Might cost cash but can lower heat.",
        ("cop", "taunt"): "Raises heat hard.",
    }
    return hints.get((contact_key, action_id), "Can change your position tonight.")


def contact_ping_message(state: GameState, contact_key: str, reason: str) -> str:
    district = state.engine.districts[state.city_index]
    cheap_drug, hot_drug = district_bias(state.engine, state.city_index)
    rng = engine_rng(state, 0x8800 + sum(ord(ch) for ch in f"{contact_key}:{reason}:{state.turns}"))
    memory = contact_memory(state, contact_key)
    profile = state.contacts.get(contact_key)
    home_district = profile.district if profile and profile.district else district
    rival = primary_rival(state, state.city_index)
    tail = {
        "LOCKED": "I am still with you.",
        "SNAPPING": "Do not drag your feet.",
        "HUNGRY": "If money is there, answer fast.",
        "COLD": "Make the next move worth my time.",
        "WATCHFUL": "I am measuring this closely.",
        "TENSE": "The line is already tight.",
        "OPEN": "Say the word if you are moving.",
    }[contact_relation_label(memory)]
    if contact_key == "runner":
        return rng.choice(
            [
                f"{district} got loose hands tonight. I can hide {cheap_drug} or sell {hot_drug}. {tail}",
                f"Two kids near {district} want {hot_drug} bad. {tail}",
                f"{rival.name} is squeezing {district} for {rival.demand_drug}. I can still move. {tail}" if rival else f"{district} still has lanes if you stay light. {tail}",
                f"I can carry a pocket load through {home_district}. {tail}",
            ]
        )
    if contact_key == "promoter":
        return rng.choice(
            [
                f"Line wraps twice in {district}. Pills and Shrooms are flirting with panic. {tail}",
                f"VIP room near {district} wants noise, lights, and {hot_drug}. {tail}",
                f"{rival.name} is chasing doors in {district}. Velvet money is still breathing. {tail}" if rival else f"{district} still has one room spending blind. {tail}",
                f"{district} crowd feels rich. {tail}",
            ]
        )
    if contact_key == "driver":
        return rng.choice(
            [
                f"Subway cameras are mean near {district}. I got a softer route. {tail}",
                f"Need wheels? I can float you through {home_district} cheap. {tail}",
                f"{rival.name} has bodies near {district}. Side streets only. {tail}" if rival else f"Bridge feed is jumpy near {district}. {tail}",
                f"Bus lane is dead and the bridge is breathing. {tail}",
            ]
        )
    if contact_key == "medic":
        return rng.choice(
            [
                f"Clinic back room is open. If you got bruises, pull up. {tail}",
                f"Too many shaky hands near {district}. I can settle yours. {tail}",
                f"Somebody leaked bad {cheap_drug} in {district}. {tail}",
            ]
        )
    if contact_key == "fence":
        return rng.choice(
            [
                f"I know one buyer in {home_district} who pays extra for quiet bags. {tail}",
                f"{rival.name} keeps flooding {rival.supply_drug} in {district}. I know where it goes. {tail}" if rival else f"{district} has one landlord getting careless. {tail}",
                f"Need more stash? I got panels, vents, and worse ideas. {tail}",
                f"Clean money costs dirty trust. {tail}",
            ]
        )
    if contact_key == "shark":
        return rng.choice(
            [
                f"Clock still running. {money(state.debt)} looks ugly from my side. {tail}",
                f"Money late gets loud. {tail}",
                f"I can float you once more. It will not be pretty. {tail}",
            ]
        )
    if contact_key == "cop":
        return rng.choice(
            [
                f"Your name keeps bouncing around {district}. {tail}",
                f"{rival.name} just stirred {district} up. Makes you easier to hear. {tail}" if rival else f"{district} is getting noisier by the hour. {tail}",
                f"I can smell panic through cheap glass. {tail}",
                f"Easy night if you stay small. Hard night if you do not. {tail}",
            ]
        )
    return rng.choice(
        [
            f"Move clean in {district}. {hot_drug} still has teeth. {tail}",
            f"{rival.name} is walking heavy in {district}. {rival.demand_drug} is the bait. {tail}" if rival else f"{district} is open for the right kind of move. {tail}",
            f"{district} is soft on {cheap_drug}, loud on {hot_drug}. {tail}",
            f"I got ears on {district}. Do not waste the opening. {tail}",
        ]
    )


def maybe_spawn_phone_text(state: GameState, reason: str) -> None:
    rng = engine_rng(state, 0x9900 + state.turns + len(reason))
    count = 2 if reason == "travel" else 1
    used: set[str] = set()
    for idx in range(count):
        if reason != "travel" and rng.random() < 0.45:
            continue
        pool = SIDE_CONTACT_KEYS + ["fixer"]
        if state.heat >= 45:
            pool.append("cop")
        if state.debt >= state.engine.starting_debt:
            pool.append("shark")
        options = [key for key in dict.fromkeys(pool) if key not in used] or list(dict.fromkeys(pool))
        weights = []
        for key in options:
            memory = contact_memory(state, key)
            weight = 1.0 + (memory.pressure / 32.0)
            if reason in {"trade", "money"}:
                weight += memory.greed / 36.0
            if reason == "travel":
                weight += memory.respect / 42.0
            if reason == "phone":
                weight += max(0, memory.trust - 40) / 35.0
            if key == "cop":
                weight += state.heat / 20.0
            if key == "shark":
                weight += state.debt / max(1, state.credit_limit()) * 4.0
            weights.append(weight)
        contact_key = rng.choices(options, weights=weights, k=1)[0]
        used.add(contact_key)
        remember_contact(state, contact_key, pressure=1, summary=f"{contact_name(state, contact_key)} started leaning on the burner.")
        push_text(state, contact_key, contact_ping_message(state, contact_key, reason))


def apply_contact_effect(state: GameState, contact_key: str, action_id: str) -> str | None:
    rng = engine_rng(state, 0xA500 + sum(ord(ch) for ch in f"{contact_key}:{action_id}:{state.turns}"))
    district = state.engine.districts[state.city_index]
    cheap_drug, hot_drug = district_bias(state.engine, state.city_index)
    memory = contact_memory(state, contact_key)
    edge = contact_memory_edge(memory)

    if action_id == "custom":
        return None

    if contact_key == "fixer":
        if action_id in {"need_info", "whats_hot"}:
            refresh_market(state, reason=f"phone:{contact_key}:{action_id}", allow_live=False)
            return f"{contact_name(state, contact_key)} refreshed the local angle in {district}."
        return f"{contact_name(state, contact_key)} kept the main job hot."

    if contact_key == "runner":
        if action_id == "hold_package":
            gift = rng.choice(DRUGS).name
            qty = min(state.free_space(), rng.randint(2, 5 + max(0, edge)))
            if qty > 0:
                state.inventory[gift] += qty
                state.heat = int(clamp(state.heat + (1 if edge < 2 else 0), 0, 100))
                return f"Runner handoff: {qty} {gift} added to your stash."
            return "Runner had a package, but you had no space."
        if action_id == "need_buyer":
            target = max(state.inventory, key=state.inventory.get) if any(state.inventory.values()) else hot_drug
            push_market_shift(state, target, 1.16 + (max(0, edge) * 0.03), f"Runner found a thirsty buyer for {target}.")
            return f"{target} is paying hotter right now."
        state.heat = int(clamp(state.heat - int(clamp(3 + max(0, edge), 2, 6)), 0, 100))
        return "Runner cooled your corners and shaved some heat."

    if contact_key == "promoter":
        if action_id == "get_list":
            fee = min(state.cash, max(25, 70 + rng.randint(10, 40) - (max(0, edge) * 12)))
            state.cash -= fee
            target = rng.choice(["Pills", "Shrooms", "Weed"])
            push_market_shift(state, target, 1.20 + (max(0, edge) * 0.03), f"Promoter slipped you inside. {target} got louder.")
            return f"Door fee {money(fee)} paid. {target} just got hotter."
        if action_id == "who_flush":
            bonus = rng.randint(140, 260 + (max(0, edge) * 60))
            state.cash += bonus
            return f"Promoter pulled a quick side-door job for {money(bonus)}."
        target = rng.choice(["Pills", "Shrooms", "Weed", hot_drug])
        push_market_shift(state, target, 1.22 + (max(0, edge) * 0.03), f"{district} nightlife is boosting {target}.")
        return f"{target} is buzzing through the clubs."

    if contact_key == "driver":
        if action_id == "need_ride":
            state.next_trip_discount += int(clamp(16 + (max(0, edge) * 4), 12, 28))
            return "Next trip gets a route hookup and cheaper wheels."
        if action_id == "lose_tail":
            state.next_trip_heat_cut += int(clamp(4 + max(0, edge), 3, 8))
            return "Driver mapped a cleaner next move."
        state.heat = int(clamp(state.heat - int(clamp(2 + max(0, edge), 1, 5)), 0, 100))
        return "Street-cam chatter cut your visible heat."

    if contact_key == "medic":
        if action_id == "patch_me":
            fee = min(state.cash, max(35, 120 + rng.randint(10, 80) - (max(0, edge) * 14)))
            if fee <= 0:
                return "Medic wants cash before touching the damage."
            state.cash -= fee
            state.health = int(clamp(state.health + 18 + rng.randint(0, 6 + max(0, edge)), 0, 100))
            return f"Medic patched you for {money(fee)}."
        if action_id == "need_focus":
            fee = min(state.cash, max(20, 65 + rng.randint(5, 35) - (max(0, edge) * 10)))
            if fee <= 0:
                return "No cash, no calm."
            state.cash -= fee
            state.health = int(clamp(state.health + 8 + max(0, edge), 0, 100))
            state.heat = int(clamp(state.heat - int(clamp(4 + max(0, edge), 3, 7)), 0, 100))
            return f"Medic steadied you for {money(fee)}."
        push_market_shift(state, cheap_drug, max(0.74, 0.84 - (max(0, edge) * 0.02)), f"Medic says bad {cheap_drug} is flooding the floor.")
        return f"Medic flagged dirty {cheap_drug}. Prices softened."

    if contact_key == "fence":
        if action_id == "clean_cash":
            stocked = [name for name, qty in state.inventory.items() if qty > 0]
            if stocked:
                target = max(stocked, key=state.inventory.get)
                qty = min(state.inventory[target], max(1, rng.randint(1, 3)))
                payout = int(state.prices[target] * qty * (1.24 + (max(0, edge) * 0.03)))
                state.inventory[target] -= qty
                state.cash += payout
                return f"Fence moved {qty} {target} for {money(payout)}."
            bonus = rng.randint(90, 180 + (max(0, edge) * 35))
            state.cash += bonus
            return f"Fence floated you {money(bonus)} off a side flip."
        if action_id == "stash_space":
            fee = min(state.cash, max(70, 180 + rng.randint(20, 60) - (max(0, edge) * 16)))
            if fee <= 0:
                return "Fence laughed. No cash, no hidden panels."
            state.cash -= fee
            state.capacity += int(clamp(8 + max(0, edge), 6, 12))
            return f"Fence sold you stash space for {money(fee)}."
        target = max(state.inventory, key=state.inventory.get) if any(state.inventory.values()) else hot_drug
        push_market_shift(state, target, 1.24 + (max(0, edge) * 0.03), f"Fence found a rare buyer for {target}.")
        return f"Rare buyer lit up {target}."

    if contact_key == "shark":
        if action_id == "front_cash":
            room = max(0, state.credit_limit() - state.debt)
            if room <= 0:
                return "Shark says your paper is tapped out."
            advance = min(room, 420 + rng.randint(0, 420 + (max(0, edge) * 120)))
            state.cash += advance
            state.debt += advance
            state.heat = int(clamp(state.heat + max(1, 2 - max(0, edge)), 0, 100))
            return f"Shark fronted {money(advance)} and tightened the leash."
        if action_id == "need_time":
            state.heat = int(clamp(state.heat - int(clamp(1 + max(0, edge), 1, 3)), 0, 100))
            return "You bought a little breathing room."
        return None

    if contact_key == "cop":
        if action_id == "back_off":
            fee = 90 + max(0, memory.pressure - 45)
            if state.cash >= fee:
                state.cash -= fee
                state.heat = int(clamp(state.heat - int(clamp(4 + max(0, edge), 3, 7)), 0, 100))
                return f"That text cost you {money(fee)}, but the line went quieter."
            state.heat = int(clamp(state.heat - int(clamp(1 + max(0, edge), 1, 3)), 0, 100))
            return "The cop eased up a little, for now."
        if action_id == "taunt":
            state.heat = int(clamp(state.heat + int(clamp(4 + max(0, memory.pressure // 20), 4, 8)), 0, 100))
            return "Bad idea. Heat jumped."
        return f"Heat reads {state.heat} and the cop knows it."

    return None


def choose_cargo_with_stock(state: GameState, rng: random.Random) -> str | None:
    stocked = [name for name, qty in state.inventory.items() if qty > 0]
    return rng.choice(stocked) if stocked else None


def travel_event(state: GameState, extra_risk: float = 0.0) -> Encounter | None:
    rng = engine_rng(state, 0xA77E)
    roll = rng.random()
    local_rival = primary_rival(state, state.city_index)
    rival_risk = 0.0
    if local_rival:
        rival_risk = max(0.0, (local_rival.pressure - 44) / 280.0)
    risk = (state.city_wire.travel_risk if state.city_wire else 0.0) + extra_risk + rival_risk

    if roll < 0.11:
        profit = rng.randint(180, 820)
        state.cash += profit
        state.add_log(state.dialogue.say("event_windfall", salt=f"windfall:{state.day}:{profit}", cash=money(profit)))
        return None

    if roll < 0.19:
        loss = min(state.cash, rng.randint(90, 540))
        state.cash -= loss
        state.add_log(state.dialogue.say("event_mugging", salt=f"mugging:{state.day}:{loss}", cash=money(loss)))
        return None

    if roll < 0.28:
        gift = rng.choice(DRUGS)
        qty = min(state.free_space(), rng.randint(2, 8))
        if qty > 0:
            state.inventory[gift.name] += qty
            state.add_log(
                state.dialogue.say(
                    "event_dead_drop",
                    salt=f"drop:{state.day}:{gift.name}:{qty}",
                    fixer=contact_name(state, "fixer"),
                    qty=qty,
                    drug=gift.name,
                )
            )
        else:
            state.add_log(state.dialogue.say("event_dead_drop_full", salt=f"dropfull:{state.day}"))
        return None

    if roll < 0.35:
        heal = rng.randint(4, 14)
        state.health = int(clamp(state.health + heal, 0, 100))
        state.add_log(state.dialogue.say("event_heal", salt=f"heal:{state.day}:{heal}", health=state.health))
        return None

    if roll < 0.43 + (state.heat / 170) + risk:
        cargo = rng.choice(DRUGS).name
        bribe = 180 + rng.randint(90, 340) + (state.heat * 4)
        return Encounter(
            kind="cops",
            name=contact_name(state, "cop"),
            strength=15 + rng.randint(0, 11) + (state.heat // 8),
            bribe=bribe,
            cargo=cargo,
            stakes_cash=280 + rng.randint(60, 420),
            intro=state.dialogue.say("cop_intro", salt=f"cop:{state.day}:{state.heat}", cop=contact_name(state, "cop")),
        )

    if roll < 0.56 + (risk / 2):
        faction = local_rival.name if local_rival and (local_rival.pressure >= 40 or rng.random() < 0.75) else rng.choice(state.engine.factions)
        cargo = local_rival.demand_drug if local_rival and rng.random() < 0.66 else rng.choice(DRUGS).name
        return Encounter(
            kind="gang",
            name=faction,
            strength=12 + rng.randint(0, 13) + (0 if local_rival is None else local_rival.pressure // 10),
            bribe=0,
            cargo=cargo,
            stakes_cash=220 + rng.randint(50, 360) + (0 if local_rival is None else local_rival.aggression * 2),
            intro=state.dialogue.say("gang_intro", salt=f"gang:{state.day}:{faction}", faction=faction),
        )

    return None


def trip_fare(state: GameState, mode: TransitMode) -> int:
    style_discount = 5 if state.player.style == "Wheelman" and mode.key in {"subway", "bus", "uber", "ferry"} else 0
    return max(0, mode.fare - style_discount - state.next_trip_discount)


def roll_trip(state: GameState, new_city: int, mode: TransitMode) -> Encounter | None:
    fare = trip_fare(state, mode)
    if fare > state.cash:
        state.add_log(f"{mode.label} costs {money(fare)} and you're too light.")
        return None
    state.cash -= fare
    state.city_index = new_city
    state.day += 1
    state.debt = math.ceil(state.debt * state.engine.daily_interest)
    state.current_transit = mode.label
    base_cool = random.Random(state.engine.seed ^ state.day).randint(4, 10)
    ghost_bonus = 1 if state.player.style == "Ghost" else 0
    state.heat = int(
        clamp(
            state.heat - base_cool + mode.heat_delta - state.next_trip_heat_cut - ghost_bonus,
            0,
            100,
        )
    )
    state.health = int(clamp(state.health + 2 + mode.health_delta, 0, 100))
    refresh_market(state, reason=f"travel:{mode.key}", allow_live=False)
    if state.city_wire:
        state.heat = int(clamp(state.heat + state.city_wire.heat_delta, 0, 100))
    if fare > 0:
        state.add_log(f"{mode.label} fare burned {money(fare)}.")
    state.next_trip_discount = 0
    state.next_trip_heat_cut = 0
    state.add_log(
        state.dialogue.say(
            "travel_arrival",
            salt=f"arrival:{state.day}:{new_city}",
            district=state.engine.districts[state.city_index],
            shark=contact_name(state, "shark"),
            debt=money(state.debt),
        )
    )
    advance_rival_board(state, f"travel:{mode.key}:{state.engine.districts[state.city_index]}")
    maybe_spawn_phone_text(state, "travel")
    if state.day > state.max_days:
        state.finished = True
        return None
    return travel_event(state, extra_risk=mode.risk_bonus)


def buy_value(state: GameState, name: str, qty: int) -> int:
    return qty * state.prices[name]


def sell_value(state: GameState, name: str, qty: int) -> int:
    return qty * state.prices[name]


def buy_drug(state: GameState, name: str, qty: int) -> tuple[bool, str]:
    if qty <= 0:
        return False, state.dialogue.say("buy_fail_cash", salt="buy-zero", drug=name)
    price = buy_value(state, name, qty)
    if qty > state.free_space():
        return False, state.dialogue.say("buy_fail_space", salt=f"space:{name}")
    if price > state.cash:
        return False, state.dialogue.say("buy_fail_cash", salt=f"cash:{name}:{price}", drug=name)
    state.cash -= price
    state.inventory[name] += qty
    state.heat = int(clamp(state.heat + 1 + (qty // 8), 0, 100))
    advance_rival_board(state, f"buy:{name}:{qty}")
    return True, state.dialogue.say("buy_ok", salt=f"buy:{name}:{qty}:{price}", qty=qty, drug=name, cash=money(price))


def sell_drug(state: GameState, name: str, qty: int) -> tuple[bool, str]:
    if qty <= 0 or qty > state.inventory[name]:
        return False, state.dialogue.say("sell_fail_stock", salt=f"sellfail:{name}", drug=name)
    price = sell_value(state, name, qty)
    state.cash += price
    state.inventory[name] -= qty
    state.heat = int(clamp(state.heat + (qty // 10), 0, 100))
    advance_rival_board(state, f"sell:{name}:{qty}")
    return True, state.dialogue.say("sell_ok", salt=f"sell:{name}:{qty}:{price}", qty=qty, drug=name, cash=money(price))


def upgrade_cost(state: GameState) -> int:
    return 1450 + (state.stash_tier * state.stash_tier * 480)


def upgrade_stash(state: GameState) -> tuple[bool, str]:
    cost = upgrade_cost(state)
    if state.cash < cost:
        return False, state.dialogue.say("upgrade_fail", salt=f"upgradefail:{cost}", cash=money(cost))
    state.cash -= cost
    state.stash_tier += 1
    gain = 22 + (state.stash_tier * 8)
    state.capacity += gain
    advance_rival_board(state, f"stash:{gain}")
    return True, state.dialogue.say(
        "upgrade_ok",
        salt=f"upgrade:{state.stash_tier}:{cost}",
        cash=money(cost),
        capacity=state.capacity,
    )


def borrow_cash(state: GameState, qty: int) -> tuple[bool, str]:
    room = state.credit_limit() - state.debt
    if qty <= 0:
        return False, state.dialogue.say("loan_fail_limit", salt="loan-zero", limit=money(room), shark=contact_name(state, "shark"))
    if qty > room:
        return False, state.dialogue.say(
            "loan_fail_limit",
            salt=f"loanlimit:{room}",
            limit=money(room),
            shark=contact_name(state, "shark"),
        )
    state.cash += qty
    state.debt += qty
    state.heat = int(clamp(state.heat + 2, 0, 100))
    advance_rival_board(state, f"borrow:{qty}")
    return True, state.dialogue.say("loan_borrow", salt=f"borrow:{qty}:{state.debt}", cash=money(qty), shark=contact_name(state, "shark"))


def repay_debt(state: GameState, qty: int) -> tuple[bool, str]:
    if qty <= 0 or qty > state.cash:
        return False, state.dialogue.say("loan_repay", salt="repay-zero", cash=money(0))
    if qty > state.debt:
        qty = state.debt
    state.cash -= qty
    state.debt -= qty
    state.heat = int(clamp(state.heat - 3, 0, 100))
    advance_rival_board(state, f"repay:{qty}")
    return True, state.dialogue.say("loan_repay", salt=f"repay:{qty}:{state.debt}", cash=money(qty))


def resolve_run(state: GameState, encounter: Encounter) -> list[str]:
    rng = engine_rng(state, 0xC0DE)
    chance = clamp(0.58 + (state.health / 320) - (state.heat / 180), 0.18, 0.88)
    recap = [encounter.intro]
    if rng.random() <= chance:
        state.heat = int(clamp(state.heat + 3, 0, 100))
        recap.append(state.dialogue.say("run_ok", salt=f"runok:{state.day}:{encounter.kind}"))
    else:
        damage = rng.randint(8, 18)
        cash_loss = min(state.cash, rng.randint(80, encounter.stakes_cash))
        cargo = choose_cargo_with_stock(state, rng)
        state.health = int(clamp(state.health - damage, 0, 100))
        state.cash -= cash_loss
        recap.append(
            state.dialogue.say(
                "run_fail",
                salt=f"runfail:{state.day}:{damage}:{cash_loss}",
                damage=damage,
                cash=money(cash_loss),
            )
        )
        if cargo:
            qty = min(state.inventory[cargo], rng.randint(1, max(1, state.inventory[cargo] // 2)))
            state.inventory[cargo] -= qty
            recap.append(
                state.dialogue.say(
                    "run_fail_cargo",
                    salt=f"runfailcargo:{state.day}:{cargo}:{qty}",
                    qty=qty,
                    drug=cargo,
                )
            )
        state.heat = int(clamp(state.heat + 8, 0, 100))
    if state.health <= 0:
        state.finished = True
        recap.append(state.dialogue.say("death", salt=f"death-run:{state.day}"))
    advance_rival_board(state, f"run:{encounter.kind}:{encounter.name}")
    return recap


def resolve_bribe(state: GameState, encounter: Encounter) -> list[str]:
    recap = [encounter.intro]
    if encounter.bribe <= 0:
        recap.append(state.dialogue.say("bribe_fail_kind", salt=f"bribetype:{encounter.kind}"))
        return recap
    if state.cash < encounter.bribe:
        recap.append(state.dialogue.say("bribe_fail_cash", salt=f"bribefail:{encounter.bribe}", cash=money(encounter.bribe)))
        return recap
    state.cash -= encounter.bribe
    state.heat = int(clamp(state.heat - 2, 0, 100))
    recap.append(state.dialogue.say("bribe_ok", salt=f"bribeok:{encounter.bribe}", cash=money(encounter.bribe)))
    advance_rival_board(state, f"bribe:{encounter.kind}:{encounter.name}")
    return recap


def resolve_fight(state: GameState, encounter: Encounter) -> list[str]:
    rng = engine_rng(state, 0xBADA55)
    recap = [encounter.intro]
    enemy_health = encounter.strength * 6
    player_health = state.health
    rounds = 0

    while enemy_health > 0 and player_health > 0 and rounds < 6:
        rounds += 1
        player_hit = rng.randint(9, 18) + state.victories + (2 if encounter.kind == "gang" else 0)
        enemy_health -= player_hit
        recap.append(state.dialogue.say("fight_round_you", salt=f"you:{rounds}:{player_hit}", round=rounds, damage=player_hit))
        if enemy_health <= 0:
            break
        enemy_hit = rng.randint(7, 14) + (encounter.strength // 5)
        if encounter.kind == "cops":
            enemy_hit += max(0, state.heat // 22)
        player_health -= enemy_hit
        recap.append(state.dialogue.say("fight_round_them", salt=f"them:{rounds}:{enemy_hit}", round=rounds, damage=enemy_hit))

    state.health = int(clamp(player_health, 0, 100))

    if enemy_health <= 0:
        reward_cash = encounter.stakes_cash + rng.randint(60, 220)
        bonus_qty = min(state.free_space(), rng.randint(1, 4))
        state.cash += reward_cash
        if bonus_qty > 0:
            state.inventory[encounter.cargo] += bonus_qty
        state.victories += 1
        state.heat = int(clamp(state.heat + (8 if encounter.kind == "cops" else 5), 0, 100))
        recap.append(state.dialogue.say("fight_win_cash", salt=f"fwcash:{reward_cash}", cash=money(reward_cash)))
        if bonus_qty > 0:
            recap.append(
                state.dialogue.say(
                    "fight_win_cargo",
                    salt=f"fwcargo:{encounter.cargo}:{bonus_qty}",
                    qty=bonus_qty,
                    drug=encounter.cargo,
                )
            )
        advance_rival_board(state, f"fight:{encounter.kind}:{encounter.name}:win")
        return recap

    loss = min(state.cash, encounter.stakes_cash + rng.randint(60, 200))
    state.cash -= loss
    cargo = choose_cargo_with_stock(state, rng)
    if cargo:
        qty = min(state.inventory[cargo], rng.randint(1, max(1, state.inventory[cargo] // 2)))
        state.inventory[cargo] -= qty
        recap.append(state.dialogue.say("fight_lose_cargo", salt=f"flcargo:{cargo}:{qty}", qty=qty, drug=cargo))
    recap.append(state.dialogue.say("fight_lose_cash", salt=f"flcash:{loss}", cash=money(loss)))
    state.heat = int(clamp(state.heat + 10, 0, 100))
    if state.health <= 0:
        state.finished = True
        recap.append(state.dialogue.say("death", salt=f"death-fight:{state.day}"))
    advance_rival_board(state, f"fight:{encounter.kind}:{encounter.name}:loss")
    return recap


def score_title(net_worth: int) -> str:
    if net_worth < 0:
        return "Bus Stop Myth"
    if net_worth < 8000:
        return "Corner Amateur"
    if net_worth < 20000:
        return "Midnight Runner"
    if net_worth < 45000:
        return "District Predator"
    if net_worth < 90000:
        return "Neon Tyrant"
    return "Terminal Kingpin"


def load_scores(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text())
        return payload.get("scores", [])
    except (OSError, json.JSONDecodeError):
        return []


def save_score(path: Path, state: GameState) -> tuple[bool, int]:
    path.parent.mkdir(parents=True, exist_ok=True)
    scores = load_scores(path)
    score = state.net_worth()
    scores.append(
        {
            "score": score,
            "title": score_title(score),
            "fingerprint": state.engine.fingerprint,
            "mode": state.engine.auth_mode,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
    scores = sorted(scores, key=lambda item: int(item["score"]), reverse=True)[:15]
    path.write_text(json.dumps({"scores": scores}, indent=2))
    personal_best = max((int(item["score"]) for item in scores if item.get("fingerprint") == state.engine.fingerprint), default=score)
    return score >= personal_best, personal_best


def init_palette() -> None:
    if not curses.has_colors():
        return
    curses.start_color()
    try:
        curses.use_default_colors()
    except curses.error:
        pass
    custom = curses.can_change_color() and getattr(curses, "COLORS", 0) >= 32
    if custom:
        try:
            curses.init_color(16, 70, 110, 170)
            curses.init_color(17, 120, 760, 840)
            curses.init_color(18, 180, 820, 320)
            curses.init_color(19, 920, 280, 280)
            curses.init_color(20, 980, 760, 180)
            curses.init_color(21, 930, 960, 1000)
            curses.init_color(22, 420, 500, 650)
            curses.init_color(23, 35, 45, 95)
            curses.init_pair(1, 17, 23)
            curses.init_pair(2, 18, 23)
            curses.init_pair(3, 19, 23)
            curses.init_pair(4, 20, 23)
            curses.init_pair(5, 21, 23)
            curses.init_pair(6, 21, 16)
            curses.init_pair(7, 23, 17)
            curses.init_pair(8, 23, 20)
            curses.init_pair(9, 23, 18)
            curses.init_pair(10, 21, 23)
            curses.init_pair(11, 21, 16)
            curses.init_pair(12, 21, 19)
            curses.init_pair(13, 22, 23)
            curses.init_pair(14, 23, 21)
        except curses.error:
            custom = False
    if not custom:
        curses.init_pair(1, curses.COLOR_CYAN, curses.COLOR_BLACK)
        curses.init_pair(2, curses.COLOR_GREEN, curses.COLOR_BLACK)
        curses.init_pair(3, curses.COLOR_RED, curses.COLOR_BLACK)
        curses.init_pair(4, curses.COLOR_YELLOW, curses.COLOR_BLACK)
        curses.init_pair(5, curses.COLOR_WHITE, curses.COLOR_BLACK)
        curses.init_pair(6, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(7, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(8, curses.COLOR_BLACK, curses.COLOR_YELLOW)
        curses.init_pair(9, curses.COLOR_BLACK, curses.COLOR_GREEN)
        curses.init_pair(10, curses.COLOR_WHITE, curses.COLOR_BLACK)
        curses.init_pair(11, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(12, curses.COLOR_WHITE, curses.COLOR_RED)
        curses.init_pair(13, curses.COLOR_CYAN, curses.COLOR_BLACK)
        curses.init_pair(14, curses.COLOR_BLACK, curses.COLOR_WHITE)
    PALETTE.update(
        {
            "plain": curses.color_pair(10),
            "title": curses.color_pair(1) | curses.A_BOLD,
            "bar_title": curses.color_pair(6) | curses.A_BOLD,
            "good": curses.color_pair(2) | curses.A_BOLD,
            "bad": curses.color_pair(3) | curses.A_BOLD,
            "warn": curses.color_pair(4) | curses.A_BOLD,
            "accent": curses.color_pair(5) | curses.A_BOLD,
            "dim": curses.color_pair(13) | curses.A_DIM,
            "muted": curses.color_pair(13),
            "header": curses.color_pair(6) | curses.A_BOLD,
            "panel": curses.color_pair(10),
            "footer": curses.color_pair(6) | curses.A_BOLD,
            "section": curses.color_pair(5) | curses.A_BOLD,
            "label": curses.color_pair(7) | curses.A_BOLD,
            "select": curses.color_pair(14) | curses.A_BOLD,
            "bubble_you": curses.color_pair(9) | curses.A_BOLD,
            "bubble_them": curses.color_pair(11) | curses.A_BOLD,
            "bubble_wait": curses.color_pair(8) | curses.A_BOLD,
            "badge": curses.color_pair(8) | curses.A_BOLD,
            "danger_fill": curses.color_pair(12) | curses.A_BOLD,
        }
    )


def center_text(win: curses.window, y: int, text: str, attr: int = 0) -> None:
    _, width = win.getmaxyx()
    x = max(0, (width - len(text)) // 2)
    safe_addstr(win, y, x, text, attr)


def fill_line(win: curses.window, y: int, attr: int = 0, char: str = " ") -> None:
    _, width = win.getmaxyx()
    if y < 0:
        return
    safe_addstr(win, y, 0, char * max(0, width - 1), attr)


def draw_border_line(win: curses.window, y: int, char: str = "-") -> None:
    _, width = win.getmaxyx()
    safe_addstr(win, y, 0, ("─" if char == "-" else char) * max(0, width - 1), PALETTE["dim"])


def popup(stdscr: curses.window, title: str, lines: list[str], footer: str = "Press any key") -> None:
    while True:
        height, width = stdscr.getmaxyx()
        box_w = min(width - 4, max(len(title) + 6, max((len(line) for line in lines), default=10) + 4, len(footer) + 4))
        box_h = min(height - 4, len(lines) + 5)
        top = max(1, (height - box_h) // 2)
        left = max(2, (width - box_w) // 2)
        win = curses.newwin(box_h, box_w, top, left)
        win.keypad(True)
        win.bkgd(" ", PALETTE["panel"])
        win.box()
        fill_line(win, 0, PALETTE["header"])
        fill_line(win, 1, PALETTE["panel"])
        fill_line(win, box_h - 2, PALETTE["footer"])
        safe_addstr(win, 0, 2, f" {title} ", PALETTE["bar_title"])
        for idx, line in enumerate(lines[: max(0, box_h - 3)], start=1):
            safe_addstr(win, idx, 2, line, PALETTE["panel"])
        safe_addstr(win, box_h - 2, 2, footer, PALETTE["footer"])
        win.refresh()
        key = win.getch()
        if key == curses.KEY_RESIZE:
            continue
        return


def draw_loading_panel(stdscr: curses.window, title: str, lines: list[str]) -> None:
    height, width = stdscr.getmaxyx()
    box_w = min(width - 4, max(len(title) + 6, max((len(line) for line in lines), default=12) + 4))
    box_h = min(height - 4, len(lines) + 4)
    top = max(1, (height - box_h) // 2)
    left = max(2, (width - box_w) // 2)
    win = curses.newwin(box_h, box_w, top, left)
    win.bkgd(" ", PALETTE["panel"])
    win.box()
    fill_line(win, 0, PALETTE["header"])
    fill_line(win, 1, PALETTE["panel"])
    fill_line(win, box_h - 2, PALETTE["footer"])
    safe_addstr(win, 0, 2, f" {title} ", PALETTE["bar_title"])
    for idx, line in enumerate(lines[: max(0, box_h - 3)], start=1):
        safe_addstr(win, idx, 2, line, PALETTE["panel"])
    safe_addstr(win, box_h - 2, 2, "⏳ Stand by...", PALETTE["footer"])
    win.refresh()


def choose_menu(stdscr: curses.window, title: str, options: list[str], footer: str = "Enter=select Esc=cancel") -> int | None:
    if not options:
        return None
    selected = 0
    while True:
        height, width = stdscr.getmaxyx()
        content_w = max((len(item) for item in options), default=10)
        box_w = min(width - 4, max(len(title) + 6, len(footer) + 4, content_w + 6))
        box_h = min(height - 4, len(options) + 4)
        top = max(1, (height - box_h) // 2)
        left = max(2, (width - box_w) // 2)
        win = curses.newwin(box_h, box_w, top, left)
        win.keypad(True)
        win.bkgd(" ", PALETTE["panel"])
        win.box()
        fill_line(win, 0, PALETTE["header"])
        fill_line(win, 1, PALETTE["panel"])
        fill_line(win, box_h - 2, PALETTE["footer"])
        safe_addstr(win, 0, 2, f" {title} ", PALETTE["bar_title"])
        visible_slots = max(1, box_h - 3)
        start = int(clamp(selected - visible_slots + 1, 0, max(0, len(options) - visible_slots)))
        end = min(len(options), start + visible_slots)
        for row, idx in enumerate(range(start, end), start=1):
            attr = PALETTE["select"] if idx == selected else PALETTE["panel"]
            fill_line(win, row, attr)
            label = ("▶ " if idx == selected else "  ") + truncate_text(options[idx], box_w - 5)
            safe_addstr(win, row, 2, label, attr)
        safe_addstr(win, box_h - 2, 2, footer, PALETTE["footer"])
        win.refresh()
        key = win.getch()
        if key in (curses.KEY_UP, ord("k")):
            selected = (selected - 1) % len(options)
        elif key in (curses.KEY_DOWN, ord("j")):
            selected = (selected + 1) % len(options)
        elif key in (10, 13, curses.KEY_ENTER):
            return selected
        elif key in (27, ord("q")):
            return None


def prompt_number(stdscr: curses.window, title: str, prompt: str, maximum: int, default: int = 0) -> int | None:
    digits = str(default) if default > 0 else ""
    footer = f"0-{maximum}  Enter=confirm  Esc=cancel"
    while True:
        height, width = stdscr.getmaxyx()
        body = [prompt, "", digits or "_"]
        box_w = min(width - 4, max(len(title) + 6, len(footer) + 4, len(prompt) + 4, len(str(maximum)) + 10))
        box_h = 8
        top = max(1, (height - box_h) // 2)
        left = max(2, (width - box_w) // 2)
        win = curses.newwin(box_h, box_w, top, left)
        win.keypad(True)
        win.bkgd(" ", PALETTE["panel"])
        win.box()
        fill_line(win, 0, PALETTE["header"])
        fill_line(win, box_h - 2, PALETTE["footer"])
        safe_addstr(win, 0, 2, f" {title} ", PALETTE["bar_title"])
        for idx, line in enumerate(body, start=1):
            attr = PALETTE["select"] if idx == 3 else PALETTE["panel"]
            fill_line(win, idx, attr)
            safe_addstr(win, idx, 2, line, attr)
        safe_addstr(win, box_h - 2, 2, footer, PALETTE["footer"])
        win.refresh()
        key = win.getch()
        if key == 27:
            return None
        if key in (10, 13, curses.KEY_ENTER):
            return 0 if not digits else int(digits)
        if key in (curses.KEY_BACKSPACE, 127, 8):
            digits = digits[:-1]
        elif ord("0") <= key <= ord("9"):
            candidate = digits + chr(key)
            if int(candidate) <= maximum:
                digits = candidate.lstrip("0") or "0"


def prompt_text(stdscr: curses.window, title: str, prompt: str, default: str, max_len: int = 18) -> str | None:
    value = default[:max_len]
    while True:
        height, width = stdscr.getmaxyx()
        footer = f"Enter=confirm  Esc=cancel  max {max_len}"
        box_w = min(width - 4, max(len(title) + 6, len(prompt) + 8, len(footer) + 4, max_len + 6))
        box_h = 8
        top = max(1, (height - box_h) // 2)
        left = max(2, (width - box_w) // 2)
        win = curses.newwin(box_h, box_w, top, left)
        win.keypad(True)
        win.bkgd(" ", PALETTE["panel"])
        win.box()
        fill_line(win, 0, PALETTE["header"])
        fill_line(win, 3, PALETTE["select"])
        fill_line(win, box_h - 2, PALETTE["footer"])
        safe_addstr(win, 0, 2, f" {title} ", PALETTE["bar_title"])
        safe_addstr(win, 1, 2, prompt, PALETTE["panel"])
        safe_addstr(win, 3, 2, value or "_", PALETTE["select"])
        safe_addstr(win, box_h - 2, 2, footer, PALETTE["footer"])
        win.refresh()
        key = win.getch()
        if key == 27:
            return None
        if key in (10, 13, curses.KEY_ENTER):
            cleaned = value.strip()
            return cleaned or default
        if key in (curses.KEY_BACKSPACE, 127, 8):
            value = value[:-1]
        elif 32 <= key <= 126 and len(value) < max_len:
            value += chr(key)


def wrap_lines(text: str, width: int) -> list[str]:
    return textwrap.wrap(text, max(10, width), break_long_words=False, break_on_hyphens=False) or [text]


def health_attr(health: int) -> int:
    if health <= 30:
        return PALETTE["bad"]
    if health <= 60:
        return PALETTE["warn"]
    return PALETTE["good"]


def heat_attr(heat: int) -> int:
    if heat >= 70:
        return PALETTE["bad"]
    if heat >= 35:
        return PALETTE["warn"]
    return PALETTE["good"]


def draw_splash(stdscr: curses.window, engine: AuthEngine, dialogue: DialogDirector) -> None:
    init_palette()
    stdscr.bkgd(" ", PALETTE["panel"])
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    fill_line(stdscr, 0, PALETTE["header"])
    fill_line(stdscr, height - 1, PALETTE["footer"])
    start_y = max(1, (height - len(TITLE_ART) - 10) // 2)
    if start_y > 2:
        fill_line(stdscr, start_y - 2, PALETTE["label"])
    for offset, line in enumerate(TITLE_ART):
        center_text(stdscr, start_y + offset, line, PALETTE["title"])
    center_text(stdscr, start_y + len(TITLE_ART), f"🔥 {GAME_TITLE}", PALETTE["accent"])
    center_text(stdscr, start_y + len(TITLE_ART) + 1, GAME_SUBTITLE, PALETTE["dim"])
    for idx, line in enumerate(wrap_lines(GAME_STORYLINE, max(30, width - 10))[:2], start=2):
        center_text(stdscr, start_y + len(TITLE_ART) + idx, line)
    center_text(stdscr, start_y + len(TITLE_ART) + 5, dialogue.text("splash_tagline"), PALETTE["accent"])
    center_text(stdscr, start_y + len(TITLE_ART) + 7, "🔥 Build your runner, pick your look, then work the boroughs.")
    center_text(stdscr, start_y + len(TITLE_ART) + 8, "📱 The burner is the game. Use it hard.", PALETTE["dim"])
    fill_line(stdscr, min(height - 2, start_y + len(TITLE_ART) + 9), PALETTE["label"])
    center_text(stdscr, start_y + len(TITLE_ART) + 10, dialogue.text("press_key"), PALETTE["badge"])
    stdscr.refresh()
    stdscr.getch()


def create_player_profile(stdscr: curses.window, engine: AuthEngine) -> PlayerProfile:
    default = default_player_profile(engine)
    while True:
        name = prompt_text(stdscr, "Alias", "What name do they know you by?", default.name, max_len=18)
        if name is None:
            return default
        home_idx = choose_menu(
            stdscr,
            "Home Turf",
            [district for district in engine.districts],
            footer="Enter=pick",
        )
        if home_idx is None:
            return default
        style_idx = choose_menu(
            stdscr,
            "Specialty",
            [f"{label:<10} {desc}" for label, desc in PLAYER_STYLES.items()],
            footer="Enter=pick",
        )
        if style_idx is None:
            return default
        look_idx = choose_menu(stdscr, "Look", PLAYER_LOOKS, footer="Enter=pick")
        if look_idx is None:
            return default
        profile = PlayerProfile(
            name=name,
            style=list(PLAYER_STYLES)[style_idx],
            home=engine.districts[home_idx],
            look=PLAYER_LOOKS[look_idx],
        )
        confirm = choose_menu(
            stdscr,
            "Runner Card",
            [
                f"Alias: {profile.name}",
                f"Home: {profile.home}",
                f"Style: {profile.style}",
                f"Look: {profile.look}",
                "Lock this in",
                "Start over",
            ],
            footer="Pick Lock this in or Start over",
        )
        if confirm == 4:
            return profile


def draw_main(stdscr: curses.window, state: GameState) -> None:
    stdscr.bkgd(" ", PALETTE["panel"])
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        center_text(stdscr, height // 2 - 1, f"Need at least {MIN_WIDTH}x{MIN_HEIGHT}. Resize the terminal.", PALETTE["warn"])
        center_text(stdscr, height // 2 + 1, f"Current size: {width}x{height}", PALETTE["dim"])
        stdscr.refresh()
        return

    unread = state.unread_count()
    pending_jobs = state.pending_jobs_count()
    compact = width < 108
    fill_line(stdscr, 0, PALETTE["header"])
    fill_line(stdscr, height - 2, PALETTE["footer"])
    fill_line(stdscr, height - 1, PALETTE["header"])

    district = state.engine.districts[state.city_index]
    title_text = truncate_text(f"🔥 {GAME_TITLE}", max(18, width // 2 - 4))
    right_header = truncate_text(
        f"🗓 D{state.day:02d}/{state.max_days} • 📍 {district}" if compact else f"🗓 D{state.day:02d}/{state.max_days}  📍 {district}",
        max(18, width // 3),
    )

    safe_addstr(stdscr, 0, 2, title_text, PALETTE["bar_title"])
    safe_addstr(
        stdscr,
        0,
        max(2, width - len(right_header) - 2),
        right_header,
        PALETTE["bar_title"],
    )
    badge = f"📱 {unread:>2} | ⚡ {pending_jobs}"
    player_line = truncate_text(
        f"{state.player.name} • {state.player.style} • {'👑 ' if not compact else ''}{score_title(state.net_worth())}",
        max(12, width - len(badge) - 8),
    )
    safe_addstr(
        stdscr,
        1,
        2,
        player_line,
        PALETTE["muted"],
    )
    safe_addstr(stdscr, 1, max(2, width - len(badge) - 3), badge, PALETTE["badge"] if unread or pending_jobs else PALETTE["muted"])
    safe_addstr(stdscr, 2, 2, f"🎯 {active_objective_summary(state, width - 6)}", PALETTE["plain"])

    stat_rows: list[list[tuple[str, str, int]]] = []
    if compact:
        stat_rows = [
            [
                ("$ ", money(state.cash), PALETTE["good"] if state.cash >= 0 else PALETTE["bad"]),
                ("Shark ", money(state.debt), PALETTE["bad"]),
                ("♥ ", f"{state.health:3d}", health_attr(state.health)),
                ("⚠ ", f"{state.heat:3d}", heat_attr(state.heat)),
            ],
            [
                ("Stash ", f"{state.used_space():3d}/{state.capacity:<3d}", PALETTE["warn"] if state.free_space() <= 3 else PALETTE["accent"]),
                (f"{transit_glyph(state.current_transit)} ", state.current_transit, PALETTE["accent"]),
                ("Net ", money(state.net_worth()), PALETTE["good"] if state.net_worth() >= 0 else PALETTE["bad"]),
            ],
        ]
    else:
        stat_rows = [[
            ("$ ", money(state.cash), PALETTE["good"] if state.cash >= 0 else PALETTE["bad"]),
            ("Shark ", money(state.debt), PALETTE["bad"]),
            ("♥ ", f"{state.health:3d}", health_attr(state.health)),
            ("⚠ ", f"{state.heat:3d}", heat_attr(state.heat)),
            ("Stash ", f"{state.used_space():3d}/{state.capacity:<3d}", PALETTE["warn"] if state.free_space() <= 3 else PALETTE["accent"]),
            (f"{transit_glyph(state.current_transit)} ", f"{state.current_transit:<9}", PALETTE["accent"]),
            ("♛ ", money(state.net_worth()), PALETTE["good"] if state.net_worth() >= 0 else PALETTE["bad"]),
        ]]
    for row_offset, items in enumerate(stat_rows, start=3):
        x = 2
        for label, value, attr in items:
            if x >= width - 6:
                break
            safe_addstr(stdscr, row_offset, x, label, PALETTE["dim"])
            x += len(label)
            safe_addstr(stdscr, row_offset, x, value, attr)
            x += len(value) + (2 if compact else 3)

    vibe_row = 3 + len(stat_rows)
    safe_addstr(stdscr, vibe_row, 2, city_vibe_summary(state, width - 4), PALETTE["accent"])
    market_head = vibe_row + 1
    market_name_col = 2
    price_col = 18 if compact else 26
    owned_col = 29 if compact else 38
    mood_col = 36 if compact else 48
    flavor_col = 46 if compact else 58
    show_flavor = width >= (94 if compact else 74)

    safe_addstr(stdscr, market_head, 2, " 💊 Market ", PALETTE["label"])
    safe_addstr(stdscr, market_head, price_col, "Price", PALETTE["section"])
    safe_addstr(stdscr, market_head, owned_col, "Own", PALETTE["section"])
    safe_addstr(stdscr, market_head, mood_col, "Read", PALETTE["section"])
    if show_flavor:
        safe_addstr(stdscr, market_head, flavor_col, "Flavor", PALETTE["section"])

    for idx, drug in enumerate(DRUGS, start=1):
        row = market_head + idx
        price = state.prices[drug.name]
        mood, color = price_mood(drug, price)
        safe_addstr(stdscr, row, market_name_col, f"{idx}. {drug.name:<10}" if not compact else f"{idx}. {drug.name:<8}", PALETTE["plain"])
        safe_addstr(stdscr, row, price_col, f"{money(price):>9}" if not compact else f"{money(price):>8}", PALETTE["plain"])
        safe_addstr(stdscr, row, owned_col, f"{state.inventory[drug.name]:>3}", PALETTE["plain"])
        safe_addstr(stdscr, row, mood_col, f"{mood:<7}" if not compact else f"{mood[:5]:<5}", PALETTE[color])
        if show_flavor:
            safe_addstr(stdscr, row, flavor_col, truncate_text(drug.flavor, max(8, width - flavor_col - 2)), PALETTE["muted"])

    wire_divider = market_head + len(DRUGS) + 1
    draw_border_line(stdscr, wire_divider)
    wire_label = wire_divider + 1
    safe_addstr(stdscr, wire_label, 2, " 📡 NYC Wire ", PALETTE["label"])
    safe_addstr(
        stdscr,
        wire_label,
        max(2, width - 24),
        "⚡ SYNCING..." if state.pending_wire_job else "R refresh live",
        PALETTE["badge"] if state.pending_wire_job else PALETTE["label"],
    )
    wire_lines = 1 if compact and height < 30 else 2
    for idx, line in enumerate(state.market_news[:wire_lines], start=wire_label + 1):
        safe_addstr(stdscr, idx, 2, f"- {line}")
    angle_row = wire_label + 1 + wire_lines
    safe_addstr(stdscr, angle_row, 2, truncate_text(f"✦ Angle: {state.market_hint}", width - 4), PALETTE["dim"])

    street_divider = angle_row + 1
    draw_border_line(stdscr, street_divider)
    street_label = street_divider + 1
    safe_addstr(stdscr, street_label, 2, " 🌃 Street Noise ", PALETTE["label"])
    safe_addstr(
        stdscr,
        street_label,
        max(2, width - 42),
        truncate_text(
            f"🏠 {state.player.home}  •  🕸 {rival_spotlight_summary(state, 22)}" if not compact else f"🏠 {state.player.home} • {rival_spotlight_summary(state, 18)}",
            40,
        ),
        PALETTE["muted"],
    )
    log_start = street_label + 1
    log_rows = max(1, height - log_start - 4)
    for idx, line in enumerate(list(state.log)[:log_rows], start=log_start):
        safe_addstr(stdscr, idx, 2, f"- {line}")

    draw_border_line(stdscr, height - 3)
    safe_addstr(
        stdscr,
        height - 2,
        2,
        truncate_text("[T]ravel [B]uy [S]ell [L]oan [U]pgrade [M]essages [I]ntel [?]Help [Q]Quit", width - 4),
        PALETTE["footer"],
    )
    footer_attr = PALETTE.get(state.last_action_attr, PALETTE["header"])
    fill_line(stdscr, height - 1, footer_attr)
    safe_addstr(
        stdscr,
        height - 1,
        2,
        truncate_text(f"▶ {state.last_action_label}: {state.last_action_summary}", width - 4),
        footer_attr,
    )
    stdscr.refresh()


def show_help(stdscr: curses.window, state: GameState) -> None:
    popup(
        stdscr,
        "❔ Help",
        state.dialogue.lines("help_lines")
        + ["Press M for burner-phone texts, jobs, and the live NYC Wire."],
    )


def show_intel(stdscr: curses.window, state: GameState) -> None:
    wire = state.city_wire or build_fallback_city_wire(state, "intel")
    lines = [
        f"🏃 Runner: {state.player.name}   Style: {state.player.style}",
        f"🏠 Home turf: {state.player.home}   Look: {state.player.look}",
        f"📍 Current district: {state.engine.districts[state.city_index]}",
        f"🦈 Debt grows by about {(state.engine.daily_interest - 1) * 100:.0f}% every trip.",
        f"💵 Credit headroom: {money(max(0, state.credit_limit() - state.debt))}",
        f"🎯 Fixer: {contact_name(state, 'fixer')}",
        f"🦈 Shark: {contact_name(state, 'shark')}",
        f"🚨 Police heat: {contact_name(state, 'cop')}",
        "",
    ] + active_objective_lines(state) + [""]
    lines.extend(wrap_lines(f"Wire: {wire.headline}", 60))
    lines.extend(wrap_lines(wire.blurb, 60))
    lines.append(f"Hot now: {', '.join(wire.hot_drugs)}")
    lines.append(f"Cold now: {', '.join(wire.cold_drugs)}")
    lines.append(f"Travel risk +{int(wire.travel_risk * 100)}%   Heat swing {wire.heat_delta:+d}")
    lines.append("")
    lines.extend(wrap_lines(f"Tip: {wire.tutorial_tip}", 60))
    lines.append("")
    lines.append("📱 Contact board:")
    for contact_key in CONTACT_ORDER:
        memory = contact_memory(state, contact_key)
        profile = state.contacts.get(contact_key)
        lines.append(
            truncate_text(
                f"{contact_name(state, contact_key)} / {profile.district if profile else '-'} / {contact_relation_label(memory)}",
                60,
            )
        )
        if profile and profile.voice:
            lines.append(truncate_text(f"  voice: {profile.voice}", 60))
        lines.append(
            truncate_text(
                f"  angle: {memory.agenda}",
                60,
            )
        )
    lines.append("")
    lines.append("🕸 Rival board:")
    for crew in sorted_rivals(state)[:4]:
        lines.append(
            truncate_text(
                f"{crew.name} / {rival_pressure_label(crew)} / {crew.district} / wants {crew.demand_drug}",
                60,
            )
        )
    lines.append("")
    for idx in range(len(state.engine.districts)):
        lines.append(district_hint(state, idx))
    popup(stdscr, "🧠 Intel", lines)


def show_city_wire(stdscr: curses.window, state: GameState) -> None:
    while True:
        process_live_results(state)
        wire = state.city_wire or build_fallback_city_wire(state, "wire")
        height, width = stdscr.getmaxyx()
        body_width = max(28, min(70, width - 10))
        lines = [f"📍 District: {state.engine.districts[state.city_index]}", ""]
        lines.extend(wrap_lines(wire.headline, body_width))
        lines.append("")
        lines.extend(wrap_lines(wire.blurb, body_width))
        lines.append("")
        lines.append(f"💊 Hot: {', '.join(wire.hot_drugs)}   +{int(wire.price_boost * 100)}%")
        lines.append(f"🧊 Cold: {', '.join(wire.cold_drugs)}   -{int(wire.price_drop * 100)}%")
        lines.append(f"🚇 Travel risk: +{int(wire.travel_risk * 100)}%   🚨 Heat swing: {wire.heat_delta:+d}")
        if wire.sources:
            lines.append("")
            lines.append("Sources:")
            lines.extend(f"- {source}" for source in wire.sources[:3])
        lines.append("")
        lines.extend(wrap_lines(f"💡 Tip: {wire.tutorial_tip}", body_width))

        box_w = min(width - 4, max(64, max((len(line) for line in lines), default=10) + 4))
        box_h = min(height - 4, len(lines) + 5)
        top = max(1, (height - box_h) // 2)
        left = max(2, (width - box_w) // 2)
        win = curses.newwin(box_h, box_w, top, left)
        win.keypad(True)
        win.timeout(150)
        win.bkgd(" ", PALETTE["panel"])
        win.box()
        fill_line(win, 0, PALETTE["header"])
        fill_line(win, box_h - 2, PALETTE["footer"])
        safe_addstr(win, 0, 2, " 📡 NYC Wire ", PALETTE["bar_title"])
        for idx, line in enumerate(lines[: max(0, box_h - 3)], start=1):
            safe_addstr(win, idx, 2, line, PALETTE["panel"])
        footer = "⚡ SYNCING... Esc=back" if state.pending_wire_job else "R=live sync  Esc=back"
        safe_addstr(win, box_h - 2, 2, footer, PALETTE["badge"] if state.pending_wire_job else PALETTE["footer"])
        win.refresh()
        key = win.getch()
        if key == -1:
            continue
        if key in (27, ord("q"), ord("Q")):
            return
        if key in (ord("r"), ord("R")):
            if not queue_live_wire_refresh(state, "manual-wire"):
                refresh_city_wire(state, "manual-wire", allow_live=False)
                state.prices, state.market_news, state.market_hint = generate_market(state)


def show_intro_tutorial(stdscr: curses.window, state: GameState) -> None:
    if state.tutorial_done:
        return
    picked = choose_menu(
        stdscr,
        "📱 Burner Tutorial",
        ["Run the intro tutorial", "Skip and hit the street"],
        footer="Enter=select",
    )
    state.tutorial_done = True
    if picked != 0:
        return

    wire = state.city_wire or build_fallback_city_wire(state, "tutorial")
    popup(
        stdscr,
        state.run_story.title,
        wrap_lines(state.run_story.cold_open, 60),
    )
    popup(
        stdscr,
        "📆 The Month",
        state.run_story.month_lines,
    )
    popup(
        stdscr,
        "📱 The Burner",
        state.run_story.burner_lines,
    )
    popup(
        stdscr,
        "🚇 Transit",
        state.run_story.transit_lines,
    )
    lines = ["Right now:", ""]
    lines.extend(wrap_lines(wire.headline, 58))
    lines.append("")
    lines.extend(wrap_lines(wire.blurb, 58))
    lines.append("")
    lines.append(f"Hot: {', '.join(wire.hot_drugs)}")
    lines.append(f"Cold: {', '.join(wire.cold_drugs)}")
    lines.extend(wrap_lines(f"Tip: {wire.tutorial_tip}", 58))
    popup(stdscr, "📡 Tonight's Angle", lines)


def trade_menu(stdscr: curses.window, state: GameState, mode: str) -> None:
    labels = []
    for drug in DRUGS:
        price = state.prices[drug.name]
        owned = state.inventory[drug.name]
        if mode == "buy":
            limit = min(state.free_space(), state.cash // max(1, price))
            labels.append(f"{drug.name:<10} {money(price):>9}  own {owned:>3}  max {limit:>3}")
        else:
            labels.append(f"{drug.name:<10} {money(price):>9}  own {owned:>3}")
    picked = choose_menu(stdscr, "Buy" if mode == "buy" else "Sell", labels)
    if picked is None:
        return

    drug = DRUGS[picked]
    if mode == "buy":
        maximum = min(state.free_space(), state.cash // max(1, state.prices[drug.name]))
        if maximum <= 0:
            popup(stdscr, "No Deal", [state.dialogue.say("buy_fail_space", salt=f"space-popup:{drug.name}")])
            return
        qty = prompt_number(stdscr, "Buy", f"How many {drug.name}? max {maximum}", maximum)
        if qty is None:
            return
        before = capture_action_snapshot(state)
        success, message = buy_drug(state, drug.name, qty)
    else:
        maximum = state.inventory[drug.name]
        if maximum <= 0:
            popup(stdscr, "No Deal", [state.dialogue.say("sell_fail_stock", salt=f"sell-popup:{drug.name}", drug=drug.name)])
            return
        qty = prompt_number(stdscr, "Sell", f"How many {drug.name}? max {maximum}", maximum, default=maximum)
        if qty is None:
            return
        before = capture_action_snapshot(state)
        success, message = sell_drug(state, drug.name, qty)

    state.add_log(message)
    if success:
        label = f"Bought {qty} {drug.name}" if mode == "buy" else f"Sold {qty} {drug.name}"
        record_action_impact(state, before, label)
    else:
        set_action_banner(state, "No Deal", message, "badge")
    if not success:
        popup(stdscr, "No Deal", [message])


def loan_menu(stdscr: curses.window, state: GameState) -> None:
    options = [
        f"Borrow cash   headroom {money(max(0, state.credit_limit() - state.debt))}",
        f"Repay debt    owe {money(state.debt)}",
    ]
    picked = choose_menu(stdscr, "Loan Shark", options)
    if picked is None:
        return
    if picked == 0:
        maximum = max(0, state.credit_limit() - state.debt)
        if maximum <= 0:
            popup(stdscr, "Loan Shark", [state.dialogue.say("loan_fail_limit", salt=f"loan-popup:{maximum}", limit=money(maximum), shark=contact_name(state, "shark"))])
            return
        qty = prompt_number(stdscr, "Borrow", f"How much? max {maximum}", maximum, default=min(1000, maximum))
        if qty is None:
            return
        before = capture_action_snapshot(state)
        success, message = borrow_cash(state, qty)
    else:
        maximum = min(state.cash, state.debt)
        if maximum <= 0:
            popup(stdscr, "Loan Shark", [state.dialogue.say("loan_repay", salt="repay-popup", cash=money(0))])
            return
        qty = prompt_number(stdscr, "Repay", f"How much? max {maximum}", maximum, default=maximum)
        if qty is None:
            return
        before = capture_action_snapshot(state)
        success, message = repay_debt(state, qty)

    state.add_log(message)
    if success:
        label = f"Borrowed {money(qty)}" if picked == 0 else f"Paid {money(min(qty, maximum))}"
        record_action_impact(state, before, label)
    else:
        set_action_banner(state, "Shark Said No", message, "badge")
    if not success:
        popup(stdscr, "Loan Shark", [message])


def stash_menu(stdscr: curses.window, state: GameState) -> None:
    cost = upgrade_cost(state)
    lines = [
        f"Current capacity: {state.capacity}",
        f"Next upgrade cost: {money(cost)}",
        "Adds hidden panels, fake vents, and one more bad idea.",
    ]
    picked = choose_menu(stdscr, "Upgrade Stash", ["Buy the upgrade", "Walk away"], footer="Enter=select")
    if picked != 0:
        return
    before = capture_action_snapshot(state)
    success, message = upgrade_stash(state)
    state.add_log(message)
    if success:
        record_action_impact(state, before, "Expanded Stash")
    else:
        set_action_banner(state, "Upgrade Missed", message, "badge")
    if not success:
        popup(stdscr, "Upgrade", lines + ["", message])


def travel_menu(stdscr: curses.window, state: GameState) -> tuple[Encounter | None, bool]:
    options = []
    destinations = []
    for idx, district in enumerate(state.engine.districts):
        if idx == state.city_index:
            continue
        options.append(district)
        destinations.append(idx)
    picked = choose_menu(stdscr, "Travel", options)
    if picked is None:
        return None, False
    destination = destinations[picked]
    transit_options = [
        f"{mode.label:<10} {money(trip_fare(state, mode)):>6}  {mode.detail}"
        for mode in TRANSIT_MODES
    ]
    mode_pick = choose_menu(stdscr, "Ride", transit_options, footer="Enter=ride Esc=back")
    if mode_pick is None:
        return None, False
    old_day = state.day
    before = capture_action_snapshot(state)
    encounter = roll_trip(state, destination, TRANSIT_MODES[mode_pick])
    if state.day != old_day:
        record_action_impact(
            state,
            before,
            f"{TRANSIT_MODES[mode_pick].label} to {state.engine.districts[destination]}",
            TRANSIT_MODES[mode_pick].detail,
        )
    return encounter, state.day != old_day


def resolve_encounter_ui(stdscr: curses.window, state: GameState, encounter: Encounter) -> None:
    while True:
        actions = [f"Fight {encounter.name}", "Run"]
        if encounter.bribe > 0:
            actions.append(f"Bribe for {money(encounter.bribe)}")
        picked = choose_menu(
            stdscr,
            "Encounter",
            [encounter.intro, f"Strength {encounter.strength}  Stakes {money(encounter.stakes_cash)}"] + actions,
            footer="Use arrows. Enter=select",
        )
        if picked is None:
            return
        if picked == 0:
            before = capture_action_snapshot(state)
            recap = resolve_fight(state, encounter)
            state.add_log(recap[-1])
            record_action_impact(state, before, f"Fought {encounter.name}", recap[-1])
            popup(stdscr, "Fight", recap)
            return
        if picked == 1:
            before = capture_action_snapshot(state)
            recap = resolve_run(state, encounter)
            state.add_log(recap[-1])
            record_action_impact(state, before, f"Ran from {encounter.name}", recap[-1])
            popup(stdscr, "Run", recap)
            return
        before = capture_action_snapshot(state)
        recap = resolve_bribe(state, encounter)
        state.add_log(recap[-1])
        record_action_impact(state, before, f"Bribed {encounter.name}", recap[-1])
        popup(stdscr, "Bribe", recap)
        return


def contact_action_specs(contact_key: str) -> list[tuple[str, str]]:
    if contact_key == "fixer":
        return [
            ("Acknowledge the job", "ack"),
            ("Need a lead", "need_info"),
            ("What's hot right now?", "whats_hot"),
            ("Write your own text", "custom"),
        ]
    if contact_key == "runner":
        return [
            ("Hold a package", "hold_package"),
            ("Find a buyer", "need_buyer"),
            ("Watch the corners", "watch_corners"),
            ("Write your own text", "custom"),
        ]
    if contact_key == "promoter":
        return [
            ("Where's the crowd?", "where_crowd"),
            ("Get me on the list", "get_list"),
            ("Who's flush tonight?", "who_flush"),
            ("Write your own text", "custom"),
        ]
    if contact_key == "driver":
        return [
            ("Need a ride", "need_ride"),
            ("Lose a tail", "lose_tail"),
            ("Street cams?", "street_cam"),
            ("Write your own text", "custom"),
        ]
    if contact_key == "medic":
        return [
            ("Patch me up", "patch_me"),
            ("Need focus", "need_focus"),
            ("Who got hurt?", "who_bled"),
            ("Write your own text", "custom"),
        ]
    if contact_key == "fence":
        return [
            ("Clean cash", "clean_cash"),
            ("Need stash space", "stash_space"),
            ("Rare buyer?", "rare_buyer"),
            ("Write your own text", "custom"),
        ]
    if contact_key == "shark":
        return [
            ("You'll get paid", "ack"),
            ("Need more time", "need_time"),
            ("Front me cash", "front_cash"),
            ("Write your own text", "custom"),
        ]
    return [
        ("Back off", "back_off"),
        ("How hot am I?", "heat_check"),
        ("Catch me first", "taunt"),
        ("Write your own text", "custom"),
    ]


def fallback_custom_reply(state: GameState, contact_key: str, custom_text: str) -> str:
    district = state.engine.districts[state.city_index]
    cheap_drug, hot_drug = district_bias(state.engine, state.city_index)
    contact = contact_name(state, contact_key)
    memory = contact_memory(state, contact_key)
    rng = engine_rng(state, 0xC055 + sum(ord(ch) for ch in f"{contact_key}:{custom_text.lower()}"))
    intents = custom_intents(custom_text)
    terms = text_terms(custom_text)
    spanglish = "spanglish" in intents
    hostile = "hostile" in intents
    pressed = "pressed" in intents
    tail = {
        "LOCKED": "I got you.",
        "SNAPPING": "Do not waste this line.",
        "HUNGRY": "If money is there, say it.",
        "COLD": "Give me a reason.",
        "WATCHFUL": "I am clocking this.",
        "TENSE": "Make it quick.",
        "OPEN": "Say the next move.",
    }[contact_relation_label(memory)]
    if "whereabouts" in intents:
        return f"{contact}: {custom_meet_line(state, contact_key, spanglish, hostile)}"
    if contact_key == "driver" and "travel" in intents:
        return rng.choice(
            [
                f"{contact}: Bridges are soft right now. Keep the car dark.",
                f"{contact}: Tunnel feels dirty. Side streets still breathe.",
                f"{contact}: I can float you clean if you keep the route tight.",
            ]
        )
    if contact_key == "fence" and "stash" in intents:
        return rng.choice(
            [
                f"{contact}: I got a vent and a dead wall in {district}.",
                f"{contact}: Bring wraps, not noise. I can make room.",
                f"{contact}: Quiet hole still open in {district}. Move clean.",
            ]
        )
    if contact_key == "fence" and "buyer" in intents:
        return rng.choice(
            [
                f"{contact}: One quiet buyer is still awake in {district}.",
                f"{contact}: Deep pocket wants calm bags, not loud ones.",
                f"{contact}: I know one weirdo still paying over sense.",
            ]
        )
    if hostile and contact_key == "driver":
        return rng.choice(
            [
                f"{contact}: Easy. I am moving, not hiding. Drop the block.",
                f"{contact}: Relax. Car is up. Tell me where you need me.",
                f"{contact}: I see the tone. Keep it useful and I pull up.",
            ]
        )
    if hostile and contact_key == "cop":
        return rng.choice(
            [
                f"{contact}: Cute tone. I already have your block half-mapped.",
                f"{contact}: Keep barking. It helps the case breathe.",
                f"{contact}: Talk reckless again and I start naming corners.",
            ]
        )
    if contact_key == "promoter" and "nightlife" in intents:
        return rng.choice(
            [
                f"{contact}: Velvet room in {district} still wants bad choices.",
                f"{contact}: Door is breathing. Dress the ask better.",
                f"{contact}: VIP is still soft if your face is calm.",
            ]
        )
    if contact_key == "medic" and "health" in intents:
        return rng.choice(
            [
                f"{contact}: Back room is open. Bring cash and shut up.",
                f"{contact}: I can patch it if you make it here upright.",
                f"{contact}: Come now if the blood is real.",
            ]
        )
    if {"market"} & intents:
        return rng.choice(
            [
                f"{contact}: {district} runs {cheap_drug} cheap and {hot_drug} loud. {tail}",
                f"{contact}: In {district}, {cheap_drug} is sleepy and {hot_drug} bites. {tail}",
                f"{contact}: {district} will gift {cheap_drug}, but {hot_drug} is where the room jumps. {tail}",
            ]
        )
    if "travel" in intents:
        return rng.choice(
            [
                f"{contact}: Move light. {district} cameras feel hungry tonight.",
                f"{contact}: {district} transit is twitchy. Keep the ride clean.",
                f"{contact}: Two bad turns and {district} starts remembering faces.",
            ]
        )
    if "health" in intents:
        return rng.choice(
            [
                f"{contact}: Stay upright first. Cash and time both bleed fast.",
                f"{contact}: You move sloppy when you are leaking. Fix that first.",
                f"{contact}: Patch the body before the borough smells weakness.",
            ]
        )
    if "debt" in intents:
        return rng.choice(
            [
                f"{contact}: Keep money close. The clock is uglier than the text.",
                f"{contact}: Paper buys patience. Excuses buy pressure.",
                f"{contact}: If you want room, bring numbers not poetry.",
            ]
        )
    if "nightlife" in intents:
        return rng.choice(
            [
                f"{contact}: Velvet money is real tonight. Dress the ask better.",
                f"{contact}: Door money moves fast when the room is drunk enough.",
                f"{contact}: I can smell a club play in that text. Keep it clean.",
            ]
        )
    if "heat" in intents:
        return rng.choice(
            [
                f"{contact}: Pressure is real. Start acting like you know it.",
                f"{contact}: Heat listens harder than friends do.",
                f"{contact}: Say less on glass if the case is breathing.",
            ]
        )
    if pressed and contact_key == "driver":
        return f"{contact}: I am up now. Pick the block and keep it moving."
    if "greeting" in intents and contact_key == "driver":
        return f"{contact}: I am up. Car is breathing. What lane you need?"
    if "greeting" in intents and spanglish:
        return f"{contact}: Te leo. Habla claro y muevete."
    return f"{contact}: Heard you. {tail}"


def fallback_custom_effect(state: GameState, contact_key: str, custom_text: str) -> dict[str, Any]:
    district = state.engine.districts[state.city_index]
    cheap_drug, hot_drug = district_bias(state.engine, state.city_index)
    memory = contact_memory(state, contact_key)
    edge = contact_memory_edge(memory)
    intents = custom_intents(custom_text)
    terms = text_terms(custom_text)
    if "whereabouts" in intents and contact_key == "driver":
        return {"kind": "trip_heat_cut", "amount": int(clamp(2 + max(0, edge), 1, 6)), "drug": "", "factor": 1.0, "summary": "Rico lined up a cleaner meet route."}
    if "whereabouts" in intents and contact_key == "runner":
        return {"kind": "trip_discount", "amount": int(clamp(6 + (max(0, edge) * 2), 4, 14)), "drug": "", "factor": 1.0, "summary": "A handoff point opened nearby."}
    if "stash" in intents and contact_key == "fence":
        return {"kind": "capacity", "amount": int(clamp(3 + max(0, edge), 2, 7)), "drug": "", "factor": 1.0, "summary": "You found a little more hiding room."}
    if "buyer" in intents and contact_key == "fence":
        target = max(state.inventory, key=state.inventory.get) if any(state.inventory.values()) else hot_drug
        return {"kind": "market", "amount": 0, "drug": target, "factor": 1.14 + (max(0, edge) * 0.03), "summary": "A quiet buyer started paying harder."}
    if "market" in intents:
        drug = cheap_drug if "cheap" in terms else hot_drug
        factor = (0.84 if drug == cheap_drug else 1.16) + (edge * 0.02)
        return {"kind": "market", "amount": 0, "drug": drug, "factor": factor, "summary": f"{district} tilted around {drug}."}
    if "travel" in intents:
        if contact_key == "driver":
            return {"kind": "trip_discount", "amount": int(clamp(10 + (edge * 3), 6, 20)), "drug": "", "factor": 1.0, "summary": "You got a cleaner route lined up."}
        return {"kind": "trip_heat_cut", "amount": int(clamp(2 + max(0, edge), 1, 6)), "drug": "", "factor": 1.0, "summary": "Some eyes came off your next move."}
    if "hostile" in intents and contact_key == "driver":
        return {"kind": "trip_heat_cut", "amount": int(clamp(1 + max(0, edge), 1, 4)), "drug": "", "factor": 1.0, "summary": "Rico stayed sharp and kept the route tight."}
    if "hostile" in intents and contact_key == "cop":
        return {"kind": "heat", "amount": int(clamp(2 + max(0, -edge), 2, 5)), "drug": "", "factor": 1.0, "summary": "Nolita tightened the case after that text."}
    if "health" in intents:
        if contact_key == "medic":
            return {"kind": "health", "amount": int(clamp(6 + (edge * 2), 4, 14)), "drug": "", "factor": 1.0, "summary": "A quick patch steadied you."}
        return {"kind": "heat", "amount": -int(clamp(2 + max(0, edge), 1, 5)), "drug": "", "factor": 1.0, "summary": "You calmed down before it got worse."}
    if "debt" in intents:
        return {"kind": "debt", "amount": -int(clamp(90 + (max(0, edge) * 40), 80, 220)), "drug": "", "factor": 1.0, "summary": "You bought a sliver of breathing room."}
    if "buyer" in intents:
        return {"kind": "cash", "amount": int(clamp(90 + (max(0, edge) * 45), 70, 220)), "drug": "", "factor": 1.0, "summary": "A side angle opened for quick cash."}
    if "nightlife" in intents:
        target = "Pills" if contact_key == "promoter" else hot_drug
        return {"kind": "market", "amount": 0, "drug": target, "factor": 1.14 + (max(0, edge) * 0.03), "summary": f"The room leaned toward {target}."}
    if "heat" in intents:
        return {"kind": "heat", "amount": -int(clamp(1 + max(0, edge), 1, 4)), "drug": "", "factor": 1.0, "summary": "Some pressure slipped off your name."}
    return {"kind": "none", "amount": 0, "drug": "", "factor": 1.0, "summary": ""}


def fallback_contact_exchange(
    state: GameState,
    contact_key: str,
    action_id: str,
    custom_outgoing: str | None = None,
) -> tuple[str, str]:
    district = state.engine.districts[state.city_index]
    cheap_drug, hot_drug = district_bias(state.engine, state.city_index)
    objective = active_objective_summary(state, 72)
    debt = money(state.debt)
    headroom = money(max(0, state.credit_limit() - state.debt))
    heat = state.heat
    contact = contact_name(state, contact_key)
    memory = contact_memory(state, contact_key)

    if action_id == "custom":
        outgoing = truncate_text((custom_outgoing or "").strip(), 84)
        if not outgoing:
            outgoing = f"{state.player.name}: Talk to me."
        return outgoing, fallback_custom_reply(state, contact_key, outgoing)

    if contact_key == "fixer" and action_id == "ack":
        outgoing = state.dialogue.say("player_ack", salt=f"ack:{contact_key}:{state.day}", contact=contact)
        reply = state.dialogue.say("fixer_ack_response", salt=f"fack:{state.day}", objective=objective)
    elif contact_key == "fixer" and action_id == "need_info":
        outgoing = state.dialogue.say("player_need_info", salt=f"info:{contact_key}:{state.day}", contact=contact)
        reply = state.dialogue.say(
            "fixer_need_info_response",
            salt=f"finfo:{state.day}:{district}",
            objective=objective,
            district=district,
            cheap_drug=cheap_drug,
            hot_drug=hot_drug,
        )
    elif contact_key == "fixer" and action_id == "whats_hot":
        outgoing = state.dialogue.say("player_whats_hot", salt=f"hotask:{state.day}:{district}", district=district)
        reply = state.dialogue.say(
            "fixer_whats_hot_response",
            salt=f"fhot:{state.day}:{district}",
            district=district,
            cheap_drug=cheap_drug,
            hot_drug=hot_drug,
        )
    elif contact_key == "shark" and action_id == "ack":
        outgoing = state.dialogue.say("player_ack", salt=f"ack:{contact_key}:{state.day}", contact=contact)
        reply = state.dialogue.say("shark_ack_response", salt=f"sack:{state.day}:{debt}", debt=debt, headroom=headroom)
    elif contact_key == "shark" and action_id == "need_time":
        outgoing = state.dialogue.say("player_need_time", salt=f"time:{state.day}", contact=contact)
        reply = state.dialogue.say("shark_need_time_response", salt=f"stime:{state.day}:{debt}", debt=debt)
    elif contact_key == "shark" and action_id == "front_cash":
        outgoing = state.dialogue.say("player_front_cash", salt=f"front:{state.day}", contact=contact)
        reply = state.dialogue.say("shark_front_response", salt=f"sfront:{state.day}:{headroom}", headroom=headroom)
    elif contact_key == "cop" and action_id == "back_off":
        outgoing = state.dialogue.say("player_back_off", salt=f"backoff:{state.day}", contact=contact)
        reply = state.dialogue.say("cop_back_off_response", salt=f"cback:{state.day}:{heat}", heat=heat)
    elif contact_key == "cop" and action_id == "heat_check":
        outgoing = state.dialogue.say("player_heat_check", salt=f"heatask:{state.day}")
        reply = state.dialogue.say("cop_heat_check_response", salt=f"cheat:{state.day}:{heat}", heat=heat)
    elif contact_key == "runner":
        outgoing = {
            "hold_package": f"{state.player.name}: You got a pocket handoff for me?",
            "need_buyer": f"{state.player.name}: Find me a buyer in {district}.",
            "watch_corners": f"{state.player.name}: How hot are the corners by {district}?",
        }[action_id]
        reply = {
            "hold_package": f"{contact}: Maybe. Show me stash space and nerve.",
            "need_buyer": f"{contact}: I know one room that still wants {hot_drug}.",
            "watch_corners": f"{contact}: {district} is softer on {cheap_drug} than {hot_drug}.",
        }[action_id]
    elif contact_key == "promoter":
        outgoing = {
            "where_crowd": f"{state.player.name}: Where is the money breathing tonight?",
            "get_list": f"{state.player.name}: Get me past the rope.",
            "who_flush": f"{state.player.name}: Which room is spending without blinking?",
        }[action_id]
        reply = {
            "where_crowd": f"{contact}: {district} wants glitter and bad decisions.",
            "get_list": f"{contact}: Door opens if your cash talks first.",
            "who_flush": f"{contact}: Rich kids in {district} always want more.",
        }[action_id]
    elif contact_key == "driver":
        outgoing = {
            "need_ride": f"{state.player.name}: Need a ride line. Cheap and fast.",
            "lose_tail": f"{state.player.name}: Shake the cameras for me.",
            "street_cam": f"{state.player.name}: Which lanes are blind tonight?",
        }[action_id]
        reply = {
            "need_ride": f"{contact}: I got a route with fewer eyes than usual.",
            "lose_tail": f"{contact}: Cool your face and don't hit the same station twice.",
            "street_cam": f"{contact}: Bridges talk. Side streets whisper.",
        }[action_id]
    elif contact_key == "medic":
        outgoing = {
            "patch_me": f"{state.player.name}: Need stitches, not speeches.",
            "need_focus": f"{state.player.name}: I need my hands steady.",
            "who_bled": f"{state.player.name}: Who got clipped out there?",
        }[action_id]
        reply = {
            "patch_me": f"{contact}: Cash first. Then I'll count your holes.",
            "need_focus": f"{contact}: I can settle your pulse if you can pay.",
            "who_bled": f"{contact}: Enough people to make {district} jumpy.",
        }[action_id]
    elif contact_key == "fence":
        outgoing = {
            "clean_cash": f"{state.player.name}: Clean this money or fake it well.",
            "stash_space": f"{state.player.name}: Need more walls than I got.",
            "rare_buyer": f"{state.player.name}: Find me a weird buyer with deep pockets.",
        }[action_id]
        reply = {
            "clean_cash": f"{contact}: Clean costs extra. Dirty costs more later.",
            "stash_space": f"{contact}: I got panels, vents, and lies that hold weight.",
            "rare_buyer": f"{contact}: Weird money loves weird timing.",
        }[action_id]
    else:
        outgoing = state.dialogue.say("player_taunt_badge", salt=f"taunt:{state.day}", contact=contact)
        reply = state.dialogue.say("cop_taunt_response", salt=f"ctaunt:{state.day}:{heat}", heat=heat)

    reply = truncate_text(f"{reply} {contact_memory_tag(memory).capitalize()}.", 64)
    return outgoing, reply


def thread_context(state: GameState, contact_key: str, limit: int = 3) -> str:
    title = contact_name(state, contact_key)
    lines = []
    for message in state.phone_threads.get(contact_key, [])[-limit:]:
        if message.pending:
            continue
        speaker = "YOU" if message.outgoing else title
        lines.append(f"{speaker}: {message.body}")
    return "\n".join(lines) or "No prior messages."


def build_live_contact_prompt(state: GameState, contact_key: str, action_id: str) -> str:
    return build_live_contact_prompt_with_text(state, contact_key, action_id, custom_outgoing=None)


def build_live_contact_prompt_with_text(
    state: GameState,
    contact_key: str,
    action_id: str,
    custom_outgoing: str | None,
) -> str:
    district = state.engine.districts[state.city_index]
    cheap_drug, hot_drug = district_bias(state.engine, state.city_index)
    wire = state.city_wire or build_fallback_city_wire(state, "contact")
    profile = state.contacts.get(contact_key)
    shape = {
        "player_text": "string",
        "reply_text": "string",
        "effect_kind": "none|cash|heat|health|debt|capacity|trip_discount|trip_heat_cut|market",
        "effect_amount": 0,
        "effect_drug": "drug name or none",
        "effect_factor": 1.0,
        "effect_summary": "string",
    }
    custom_line = ""
    player_rule = "- player_text under 84 chars\n"
    if custom_outgoing:
        custom_line = (
            f"Exact player text already sent: {truncate_text(custom_outgoing, 84)}\n"
            f"Custom read: {custom_intent_summary(custom_outgoing)}\n"
        )
        player_rule = "- player_text must repeat the exact player text above, or be empty\n"
    return (
        "Return one JSON object and nothing else.\n"
        f"Write a burner-phone exchange for {GAME_TITLE}.\n"
        "Keep it current to NYC tonight.\n"
        "The reply must be fast, sharp, and useful: place, risk, pressure, or what is moving.\n"
        "When the player's text is custom, answer the actual ask directly instead of stalling.\n"
        "If the player uses slang, Spanglish, or flirt talk, mirror the register naturally.\n"
        "If the player asks where you are, answer with a real-feeling meet spot or lane, not filler.\n"
        "If the player comes in hot or disrespectful, react in character instead of ignoring the tone.\n"
        "Police contacts should answer hostile texts with pressure, leverage, or surveillance detail.\n"
        "Do not moralize. Do not break character.\n"
        "Constraints:\n"
        f"{player_rule}"
        "- reply_text under 64 chars\n"
        "- reply_text may use at most one emoji if it sharpens the line\n"
        f"- effect_drug must be one of {', '.join(drug.name for drug in DRUGS)} or none\n"
        "- effect_factor between 0.70 and 1.35\n"
        "- effect_summary under 54 chars\n"
        "- only add a gameplay effect when the text naturally earns one\n"
        "- one line each\n"
        "- concise, stylish, NYC\n"
        f"Clock: {datetime.now().astimezone().isoformat()}\n"
        f"Nonce: {runtime_nonce()}\n"
        f"Player alias: {state.player.name}\n"
        f"Player home: {state.player.home}\n"
        f"Player style: {state.player.style}\n"
        f"Player look: {state.player.look}\n"
        f"Run title: {state.run_story.title}\n"
        f"Run setup: {state.run_story.cold_open}\n"
        f"Contact: {contact_name(state, contact_key)} ({contact_key})\n"
        f"Contact base: role {profile.role if profile else 'contact'} / district {profile.district if profile else district} / voice {profile.voice if profile else 'street-smart'} / hook {profile.hook if profile else 'stay dangerous'}\n"
        f"{contact_memory_prompt(state, contact_key)}"
        f"Action intent: {CONTACT_ACTION_INTENTS.get(contact_key, {}).get(action_id, 'Reply to the player and help them move smart.')}\n"
        f"Gameplay effect to match: {contact_effect_hint(state, contact_key, action_id)}\n"
        f"District: {district}\n"
        f"Objective: {active_objective_summary(state, 72)}\n"
        f"Debt: {money(state.debt)}  Heat: {state.heat}  Health: {state.health}\n"
        f"Bias in district: cheap {cheap_drug}, hot {hot_drug}\n"
        f"Rival board:\n{rival_prompt_block(state)}\n"
        f"Current wire headline: {wire.headline}\n"
        f"Current wire blurb: {wire.blurb}\n"
        f"Current wire sources: {', '.join(wire.sources)}\n"
        f"{custom_line}"
        f"Thread so far:\n{thread_context(state, contact_key)}\n"
        "Output shape:\n"
        f"{json.dumps(shape, separators=(',', ':'))}\n"
    )


def reserve_job_id(state: GameState) -> int:
    job_id = state.next_job_id
    state.next_job_id += 1
    return job_id


def queue_live_contact_reply(
    state: GameState,
    contact_key: str,
    action_id: str,
    outgoing_index: int,
    reply_index: int,
    fallback_outgoing: str,
    fallback_reply: str,
    custom_outgoing: str | None = None,
) -> bool:
    if not state.live_ops or state.live_worker is None:
        return False
    job_id = reserve_job_id(state)
    thread = state.phone_threads.get(contact_key, [])
    if 0 <= reply_index < len(thread):
        thread[reply_index].job_id = job_id
    state.pending_contact_jobs[job_id] = PendingContactJob(
        job_id=job_id,
        contact_key=contact_key,
        action_id=action_id,
        outgoing_index=outgoing_index,
        reply_index=reply_index,
        fallback_outgoing=fallback_outgoing,
        fallback_reply=fallback_reply,
        preserve_outgoing=custom_outgoing is not None,
    )
    prompt = build_live_contact_prompt_with_text(state, contact_key, action_id, custom_outgoing)
    submitted = state.live_worker.submit(
        job_id=job_id,
        kind="contact",
        prompt=prompt,
        timeout=10,
        search=False,
        model="gpt-5.4",
        reasoning="low",
    )
    if not submitted:
        state.pending_contact_jobs.pop(job_id, None)
    return submitted


def queue_live_wire_refresh(state: GameState, reason: str) -> bool:
    if not state.live_ops or state.live_worker is None or state.pending_wire_job is not None:
        return False
    job_id = reserve_job_id(state)
    state.pending_wire_job = PendingWireJob(job_id=job_id, reason=reason)
    prompt = build_live_city_wire_prompt(state, reason)
    submitted = state.live_worker.submit(
        job_id=job_id,
        kind="wire",
        prompt=prompt,
        timeout=45,
        search=True,
        model="gpt-5.4",
        reasoning="low",
    )
    if not submitted:
        state.pending_wire_job = None
    return submitted


def normalize_contact_exchange(
    payload: Any,
    fallback_outgoing: str,
    fallback_reply: str,
    preserve_outgoing: bool = False,
) -> tuple[str, str, dict[str, Any]]:
    if not isinstance(payload, dict):
        return fallback_outgoing, fallback_reply, {"kind": "none", "amount": 0, "drug": "", "factor": 1.0, "summary": ""}
    outgoing = fallback_outgoing if preserve_outgoing else truncate_text(str(payload.get("player_text", "")).strip(), 84) or fallback_outgoing
    reply = truncate_text(str(payload.get("reply_text", "")).strip(), 64) or fallback_reply
    effect = normalize_live_contact_effect(payload)
    return outgoing, reply, effect


def process_live_results(state: GameState) -> bool:
    if state.live_worker is None:
        return False
    changed = False
    for item in state.live_worker.poll():
        kind = item.get("kind")
        job_id = int(item.get("job_id", -1))
        if kind == "contact":
            pending = state.pending_contact_jobs.pop(job_id, None)
            if pending is None:
                continue
            thread = state.phone_threads.get(pending.contact_key, [])
            if not thread:
                continue
            outgoing = pending.fallback_outgoing
            reply = pending.fallback_reply
            effect = {"kind": "none", "amount": 0, "drug": "", "factor": 1.0, "summary": ""}
            if item.get("ok"):
                outgoing, reply, effect = normalize_contact_exchange(
                    item.get("payload"),
                    pending.fallback_outgoing,
                    pending.fallback_reply,
                    pending.preserve_outgoing,
                )
            if 0 <= pending.outgoing_index < len(thread):
                thread[pending.outgoing_index].body = strip_speaker_prefix(outgoing, state.player.name)
            if 0 <= pending.reply_index < len(thread):
                message = thread[pending.reply_index]
                message.body = strip_speaker_prefix(reply, contact_name(state, pending.contact_key))
                message.pending = False
                message.job_id = None
                message.unread = True
                notify_incoming_text(state, pending.contact_key)
                changed = True
            else:
                push_text(state, pending.contact_key, reply, incoming=True, notify=True)
                changed = True
            remember_contact(state, pending.contact_key, summary=reply)
            if pending.action_id == "custom" and effect.get("kind") == "none":
                effect = fallback_custom_effect(state, pending.contact_key, pending.fallback_outgoing)
            if effect.get("kind") != "none":
                apply_live_contact_effect(state, pending.contact_key, effect)
                changed = True
            if not item.get("ok"):
                state.add_log(f"{contact_name(state, pending.contact_key)} came back on the fallback line.")
        elif kind == "wire":
            if state.pending_wire_job is None or state.pending_wire_job.job_id != job_id:
                continue
            reason = state.pending_wire_job.reason
            state.pending_wire_job = None
            if item.get("ok"):
                wire = normalize_city_wire(item.get("payload"), state)
                state.city_wire = wire
                state.prices, state.market_news, state.market_hint = generate_market(state)
                state.add_log(f"WIRE: {wire.headline}")
                if wire.incoming_contact in CONTACT_ORDER and wire.incoming_text:
                    remember_contact(state, wire.incoming_contact, pressure=1, summary=wire.incoming_text)
                    push_text(state, wire.incoming_contact, wire.incoming_text, incoming=True, notify=True)
            else:
                refresh_city_wire(state, reason, allow_live=False)
                state.prices, state.market_news, state.market_hint = generate_market(state)
                state.add_log("Live wire timed out. Borough fallback is back on.")
            changed = True
        elif kind == "pulse":
            if state.pending_pulse_job is None or state.pending_pulse_job.job_id != job_id:
                continue
            state.pending_pulse_job = None
            if item.get("ok"):
                apply_live_pulse(state, normalize_live_pulse(item.get("payload")))
            else:
                state.add_log("The block almost said something, then swallowed it.")
            changed = True
    return changed


def perform_contact_action(
    state: GameState,
    contact_key: str,
    action_id: str,
    custom_outgoing: str | None = None,
) -> None:
    contact = contact_name(state, contact_key)
    before = capture_action_snapshot(state)
    custom_effect_note = ""
    outgoing, reply = fallback_contact_exchange(state, contact_key, action_id, custom_outgoing)
    outgoing_index = push_text(state, contact_key, outgoing, incoming=False, notify=False)
    reply_index = push_text(
        state,
        contact_key,
        reply,
        incoming=True,
        notify=False,
        unread=False,
        pending=True,
    )
    queued = queue_live_contact_reply(
        state,
        contact_key,
        action_id,
        outgoing_index,
        reply_index,
        outgoing,
        reply,
        custom_outgoing,
    )
    if not queued:
        thread = state.phone_threads.get(contact_key, [])
        if 0 <= reply_index < len(thread):
            thread[reply_index].body = strip_speaker_prefix(reply, contact)
            thread[reply_index].pending = False
            thread[reply_index].unread = True
            notify_incoming_text(state, contact_key)
        if action_id == "custom":
            effect = fallback_custom_effect(state, contact_key, outgoing)
            if effect.get("kind") != "none":
                apply_live_contact_effect(state, contact_key, effect)
                custom_effect_note = str(effect.get("summary", "")).strip()
    mark_thread_read(state, contact_key)
    effect_line = apply_contact_effect(state, contact_key, action_id)
    if effect_line:
        state.add_log(effect_line)
    tick_story(state)
    advance_rival_board(state, f"phone:{contact_key}:{action_id}")
    state.turns += 1
    maybe_spawn_phone_text(state, "phone")
    queue_live_pulse(state, f"phone:{contact_key}:{action_id}:{state.turns}")
    state.add_log(f"You texted {contact}.")
    apply_contact_memory_turn(
        state,
        contact_key,
        action_id,
        before,
        custom_outgoing=custom_outgoing,
        note=effect_line or custom_effect_note or reply,
    )
    record_action_impact(state, before, f"Texted {contact}", effect_line or custom_effect_note or "The line moved.")


def show_objectives(stdscr: curses.window, state: GameState) -> None:
    popup(stdscr, "🎯 Objectives", active_objective_lines(state) + ["", "Check your burner threads for context and replies."])


def show_thread(stdscr: curses.window, state: GameState, contact_key: str) -> None:
    while True:
        process_live_results(state)
        mark_thread_read(state, contact_key)
        height, width = stdscr.getmaxyx()
        box_h = max(12, height)
        box_w = max(40, width)
        top = 0
        left = 0
        win = curses.newwin(box_h, box_w, top, left)
        win.keypad(True)
        win.timeout(150)
        win.bkgd(" ", PALETTE["panel"])
        win.box()
        fill_line(win, 0, PALETTE["header"])
        fill_line(win, box_h - 2, PALETTE["footer"])
        fill_line(win, 1, PALETTE["panel"])
        title = contact_name(state, contact_key)
        profile = state.contacts.get(contact_key)
        role = profile.role if profile else "Contact"
        memory = contact_memory(state, contact_key)
        compact = box_w < 96
        relation_badge = f" {contact_relation_label(memory)} "
        header_max = max(12, box_w - len(relation_badge) - 8)
        district_tag = f" • {profile.district}" if profile and profile.district and compact else ""
        header_text = truncate_text(f" {title} / {role}{district_tag} ", header_max)
        safe_addstr(win, 0, 2, header_text, PALETTE["bar_title"])
        safe_addstr(
            win,
            0,
            max(2, box_w - len(relation_badge) - 3),
            relation_badge,
            PALETTE[contact_relation_attr(memory)],
        )
        if compact:
            identity_line = truncate_text(
                f"📍 {profile.district if profile and profile.district else state.engine.districts[state.city_index]} • T{memory.trust:02d} R{memory.respect:02d} P{memory.pressure:02d}",
                box_w - 4,
            )
            safe_addstr(win, 1, 2, identity_line, PALETTE["muted"])
            voice_line = truncate_text(profile.voice if profile and profile.voice else memory.agenda, box_w - 4)
            safe_addstr(win, 2, 2, voice_line, PALETTE["plain"])
            safe_addstr(win, 3, 2, truncate_text(f"↳ {memory.last_summary or 'No reads yet.'}", box_w - 4), PALETTE["dim"])
            content_top = 5
            draw_border_line(win, 4)
        else:
            meter_text = truncate_text(
                f"◆ T{memory.trust:02d}  R{memory.respect:02d}  G{memory.greed:02d}  P{memory.pressure:02d}  F{memory.favor:+d}",
                box_w - 6,
            )
            safe_addstr(win, 1, 2, meter_text, PALETTE["muted"])
            safe_addstr(win, 2, 2, "Angle:", PALETTE["accent"])
            safe_addstr(win, 2, 9, truncate_text(profile.hook if profile and profile.hook else memory.agenda, box_w - 11), PALETTE["plain"])
            safe_addstr(win, 3, 2, "Voice:", PALETTE["dim"])
            safe_addstr(
                win,
                3,
                9,
                truncate_text(profile.voice if profile and profile.voice else memory.last_summary or "No reads yet.", box_w - 11),
                PALETTE["muted"],
            )
            safe_addstr(win, 4, 2, "Last:", PALETTE["dim"])
            safe_addstr(
                win,
                4,
                8,
                truncate_text(memory.last_summary or "No reads yet.", box_w - 10),
                PALETTE["muted"],
            )
            content_top = 6
            draw_border_line(win, 5)

        thread = state.phone_threads.get(contact_key, [])
        renderable: list[tuple[PhoneMessage, str, list[str]]] = []
        if compact:
            body_width = max(24, min(box_w - 12, (box_w * 3) // 4))
        elif box_w >= 120:
            body_width = 52
        elif box_w >= 96:
            body_width = max(28, min(46, (box_w // 2) - 6))
        else:
            body_width = max(18, min(box_w - 14, (box_w * 11) // 20))
        for message in thread[-14:]:
            speaker = "YOU" if message.outgoing else title
            meta = truncate_text(f"{speaker} · D{message.day:02d}", max(12, box_w - 6))
            renderable.append((message, meta, wrap_lines(message.body, body_width)))

        visible_blocks: list[tuple[PhoneMessage, str, list[str]]] = []
        used_rows = 0
        content_bottom = box_h - 4
        available_rows = max(1, content_bottom - content_top + 1)
        for block in reversed(renderable):
            needed = 1 + len(block[2]) + 1
            if visible_blocks and used_rows + needed > available_rows:
                break
            visible_blocks.append(block)
            used_rows += needed

        y = max(content_top, content_bottom - used_rows + 1)
        for message, meta, wrapped in reversed(visible_blocks):
            meta_x = 2 if not message.outgoing else max(2, box_w - len(meta) - 3)
            safe_addstr(win, y, meta_x, meta, PALETTE["dim"])
            y += 1
            bubble_attr = PALETTE["bubble_wait"] if message.pending else PALETTE["bubble_you"] if message.outgoing else PALETTE["bubble_them"]
            bubble_width = min(max(20, body_width + 2), max(len(line) for line in wrapped) + 2)
            bubble_x = 4 if not message.outgoing else max(3, box_w - bubble_width - 4)
            for line in wrapped:
                safe_addstr(win, y, bubble_x, f" {line.ljust(bubble_width - 2)} ", bubble_attr)
                y += 1
            y += 1

        if not visible_blocks:
            safe_addstr(win, content_bottom, 2, "📭 No messages yet.", PALETTE["panel"])
        draw_border_line(win, box_h - 3)
        footer = "⚡ LIVE reply incoming  S=send  Esc=back" if any(message.pending for message in thread) else "S=send text  Esc=back"
        safe_addstr(win, box_h - 2, 2, footer, PALETTE["badge"] if any(message.pending for message in thread) else PALETTE["footer"])
        win.refresh()

        key = win.getch()
        if key == -1:
            continue
        if key in (27, ord("q"), ord("Q")):
            return
        if key in (ord("s"), ord("S"), ord("r"), ord("R")):
            specs = contact_action_specs(contact_key)
            picked = choose_menu(stdscr, title, [label for label, _ in specs], footer="Enter=send Esc=back")
            if picked is not None:
                action_id = specs[picked][1]
                custom_outgoing = None
                if action_id == "custom":
                    custom_outgoing = prompt_text(
                        stdscr,
                        title,
                        "Write your text",
                        "",
                        max_len=84,
                    )
                    if custom_outgoing is None or not custom_outgoing.strip():
                        continue
                perform_contact_action(state, contact_key, action_id, custom_outgoing)


def show_phone(stdscr: curses.window, state: GameState) -> None:
    selected = 0
    while True:
        process_live_results(state)
        wire_preview = state.city_wire.headline if state.city_wire else "No live wire yet."
        rows: list[tuple[str, str, str, str, bool, bool]] = [
            (
                "📡 NYC Wire",
                truncate_text(wire_preview, 44),
                "wire",
                "SYNC" if state.pending_wire_job else "WIRE",
                state.pending_wire_job is not None,
                False,
            ),
            (
                "🎯 Current jobs",
                truncate_text(active_objective_summary(state, 44), 44),
                "jobs",
                "OPEN",
                False,
                False,
            ),
        ]
        for contact_key in CONTACT_ORDER:
            thread = state.phone_threads.get(contact_key, [])
            unread = sum(1 for message in thread if message.unread)
            pending = any(message.pending for message in thread)
            memory = contact_memory(state, contact_key)
            flag = "LIVE" if pending else f"{unread} NEW" if unread else contact_relation_label(memory)
            rows.append(
                (
                    f"{contact_glyph(contact_key)} {contact_name(state, contact_key)}",
                    truncate_text(latest_message_preview(state, contact_key, 44), 44),
                    contact_key,
                    flag,
                    pending,
                    unread > 0,
                )
            )

        height, width = stdscr.getmaxyx()
        compact = width < 96
        box_h = max(16, height)
        box_w = max(54, width)
        top = 0
        left = 0
        win = curses.newwin(box_h, box_w, top, left)
        win.keypad(True)
        win.timeout(150)
        win.bkgd(" ", PALETTE["panel"])
        win.box()
        fill_line(win, 0, PALETTE["header"])
        fill_line(win, 1, PALETTE["label"])
        fill_line(win, box_h - 2, PALETTE["footer"])
        safe_addstr(win, 0, 2, " 📱 Burner Phone ", PALETTE["bar_title"])
        stats = f"📨 {state.unread_count()} / ⚡ {state.pending_jobs_count()}"
        safe_addstr(win, 0, max(2, box_w - len(stats) - 3), stats, PALETTE["badge"] if state.unread_count() or state.pending_jobs_count() else PALETTE["bar_title"])
        header_band = truncate_text(
            f"📍 {state.engine.districts[state.city_index]} • {rival_spotlight_summary(state, 24)}"
            if compact
            else f"{pressure_board_summary(state, box_w - 6, limit=2)}  •  {rival_board_summary(state, box_w - 6, limit=2)}",
            box_w - 6,
        )
        safe_addstr(win, 1, 2, header_band, PALETTE["label"])

        visible_slots = max(1, box_h - 5)
        selected = int(clamp(selected, 0, len(rows) - 1))
        start = int(clamp(selected - visible_slots + 1, 0, max(0, len(rows) - visible_slots)))
        end = min(len(rows), start + visible_slots)
        name_width = 16 if compact else 18
        detail_x = 20 if compact else 22
        for row_idx, idx in enumerate(range(start, end), start=2):
            name, detail, target, badge, is_pending, is_hot = rows[idx]
            line_attr = PALETTE["select"] if idx == selected else PALETTE["panel"]
            fill_line(win, row_idx, line_attr)
            safe_addstr(win, row_idx, 2, truncate_text(name, name_width), line_attr)
            safe_addstr(win, row_idx, detail_x, truncate_text(detail, max(10, box_w - detail_x - 12)), line_attr)
            badge_attr = (
                line_attr
                if idx == selected
                else PALETTE["bubble_wait"]
                if is_pending
                else PALETTE["badge"]
                if is_hot
                else PALETTE[contact_relation_attr(contact_memory(state, target))]
                if target in CONTACT_ORDER
                else PALETTE["muted"]
            )
            safe_addstr(win, row_idx, max(2, box_w - len(badge) - 3), badge, badge_attr)
        draw_border_line(win, box_h - 3)
        footer = "Enter=open  Up/Down=scroll  Esc=back"
        if compact and rows[selected][2] in CONTACT_ORDER:
            profile = state.contacts.get(rows[selected][2])
            if profile and profile.district:
                footer = truncate_text(f"{profile.district} • {profile.voice or profile.hook}", box_w - 4)
        safe_addstr(win, box_h - 2, 2, footer, PALETTE["footer"])
        win.refresh()

        key = win.getch()
        if key == -1:
            continue
        if key in (27, ord("q"), ord("Q")):
            return
        if key in (curses.KEY_UP, ord("k")):
            selected = (selected - 1) % len(rows)
            continue
        if key in (curses.KEY_DOWN, ord("j")):
            selected = (selected + 1) % len(rows)
            continue
        if key not in (10, 13, curses.KEY_ENTER):
            continue

        picked = selected
        if rows[picked][2] == "wire":
            show_city_wire(stdscr, state)
        elif rows[picked][2] == "jobs":
            show_objectives(stdscr, state)
        else:
            show_thread(stdscr, state, rows[picked][2])


def final_screen(stdscr: curses.window, state: GameState) -> bool:
    score = state.net_worth()
    is_best = False
    personal_best = score
    save_note = ""
    try:
        is_best, personal_best = save_score(SCORE_PATH, state)
    except Exception as exc:  # noqa: BLE001
        save_note = truncate_text(f"Score save missed: {exc}", 80)
    try:
        opener = state.dialogue.say(
            "final_open",
            salt=f"final:{score}:{state.day}",
            day=min(state.day, state.max_days),
            title=score_title(score),
            score=money(score),
        )
    except Exception:  # noqa: BLE001
        opener = f"{score_title(score)}. Net worth {money(score)}."
    lines = [
        f"🔥 {state.run_story.title}",
        f"🏃 {state.player.name} from {state.player.home}, {state.player.look}.",
        opener,
        f"💵 Cash: {money(state.cash)}",
        f"🎒 Inventory value: {money(state.inventory_value())}",
        f"🦈 Debt: {money(state.debt)}",
        f"👑 Net worth: {money(score)}",
        f"🏆 Victories: {state.victories}",
        f"📱 Unread texts left on the burner: {state.unread_count()}",
        f"⭐ Career best on this device: {money(personal_best)}",
    ]
    if is_best:
        try:
            lines.append(state.dialogue.say("final_best", salt=f"best:{score}"))
        except Exception:  # noqa: BLE001
            lines.append("New personal best.")
    if save_note:
        lines.append(save_note)
    popup(stdscr, "🏁 Final Score", lines, footer="Press any key for options")
    picked = choose_menu(stdscr, "Next Move", ["🔁 Run it back", "🚪 Exit to shell"], footer="Enter=pick")
    return picked == 0


def run_game(stdscr: curses.window, engine: AuthEngine, dialogue: DialogDirector) -> int:
    curses.curs_set(0)
    stdscr.keypad(True)
    stdscr.timeout(150)
    init_palette()
    while True:
        draw_splash(stdscr, engine, dialogue)
        player = create_player_profile(stdscr, engine)
        draw_loading_panel(
            stdscr,
            "🌆 Setting The Month",
            [
                f"Writing a fresh run for {player.name}.",
                "Burner threads, jobs, and street pressure are locking in now.",
            ],
        )
        state = make_state(engine, dialogue, player, live_ops=True)
        state.live_worker = LiveOpsWorker(state.live_ops)
        show_intro_tutorial(stdscr, state)
        needs_draw = True
        try:
            while not state.finished and not state.quit_requested:
                if process_live_results(state):
                    needs_draw = True
                if needs_draw:
                    draw_main(stdscr, state)
                    needs_draw = False
                key = stdscr.getch()
                changed = False
                change_reason = ""

                if key == -1:
                    continue
                if key in (ord("q"), ord("Q")):
                    state.quit_requested = True
                elif key == ord("?"):
                    show_help(stdscr, state)
                    needs_draw = True
                elif key in (ord("i"), ord("I")):
                    show_intel(stdscr, state)
                    needs_draw = True
                elif key in (ord("m"), ord("M")):
                    show_phone(stdscr, state)
                    needs_draw = True
                elif key in (ord("b"), ord("B")):
                    trade_menu(stdscr, state, "buy")
                    changed = True
                    change_reason = "trade"
                elif key in (ord("s"), ord("S")):
                    trade_menu(stdscr, state, "sell")
                    changed = True
                    change_reason = "trade"
                elif key in (ord("l"), ord("L")):
                    loan_menu(stdscr, state)
                    changed = True
                    change_reason = "money"
                elif key in (ord("u"), ord("U")):
                    stash_menu(stdscr, state)
                    changed = True
                    change_reason = "stash"
                elif key in (ord("t"), ord("T")):
                    encounter, moved = travel_menu(stdscr, state)
                    if encounter:
                        resolve_encounter_ui(stdscr, state, encounter)
                    changed = moved
                    change_reason = "travel" if moved else ""
                elif key == curses.KEY_RESIZE:
                    needs_draw = True
                    continue

                if changed:
                    state.turns += 1
                    tick_story(state)
                    if change_reason and change_reason != "travel":
                        maybe_spawn_phone_text(state, change_reason)
                    if change_reason:
                        queue_live_pulse(state, f"{change_reason}:{state.turns}:{state.engine.districts[state.city_index]}")
                needs_draw = True
                if state.health <= 0:
                    state.finished = True
        finally:
            if state.live_worker is not None:
                state.live_worker.close()

        if not final_screen(stdscr, state):
            return 0


def smoke_test(engine: AuthEngine, dialogue: DialogDirector) -> int:
    state = make_state(engine, dialogue, default_player_profile(engine), live_ops=False, run_seed=0, allow_live_story=False)
    for _ in range(6):
        best_buy = min(DRUGS, key=lambda drug: state.prices[drug.name] / max(1, drug.low))
        max_qty = min(state.free_space(), state.cash // max(1, state.prices[best_buy.name]))
        if max_qty > 0:
            buy_drug(state, best_buy.name, min(max_qty, 8))
        tick_story(state)

        best_sell = max(DRUGS, key=lambda drug: state.prices[drug.name] / max(1, drug.high))
        if state.inventory[best_sell.name] > 0:
            sell_drug(state, best_sell.name, state.inventory[best_sell.name])
        tick_story(state)

        next_city = (state.city_index + 1) % len(state.engine.districts)
        encounter = roll_trip(state, next_city, transit_mode_by_key("subway"))
        if encounter:
            resolve_run(state, encounter)
        tick_story(state)
        if state.finished:
            break

    print(
        json.dumps(
            {
                "player": state.player.name,
                "day": state.day,
                "city": state.engine.districts[state.city_index],
                "cash": state.cash,
                "debt": state.debt,
                "health": state.health,
                "heat": state.heat,
                "net": state.net_worth(),
                "unread_texts": state.unread_count(),
                "objective": active_objective_summary(state),
                "city_wire": state.city_wire.headline if state.city_wire else "",
                "fixer_thread_tail": [message.body for message in state.phone_threads["fixer"][-3:]],
            },
            indent=2,
        )
    )
    return 0


def build_online_argv(args: argparse.Namespace) -> list[str]:
    argv = ["--server", args.server, "--poll", str(args.poll)]
    if args.alias:
        argv.extend(["--alias", args.alias])
    if args.room:
        argv.extend(["--room", args.room])
    if args.style:
        argv.extend(["--style", args.style])
    if args.look:
        argv.extend(["--look", args.look])
    if args.home:
        argv.extend(["--home", args.home])
    if args.no_resume:
        argv.append("--no-resume")
    return argv


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=f"{GAME_TITLE}: an NYC burner-phone hustler sim for the terminal.")
    parser.add_argument("--auth", type=Path, default=AUTH_PATH, help="Path to the local seed file.")
    parser.add_argument("--smoke", action="store_true", help="Run a deterministic smoke simulation.")
    parser.add_argument("--refresh-dialog-pack", action="store_true", help="Refresh the cached city chatter.")
    parser.add_argument("--online", "--multiplayer", dest="online", action="store_true", help="Launch the multiplayer terminal mode.")
    parser.add_argument("--server", default="http://127.0.0.1:8000", help="Multiplayer room service URL.")
    parser.add_argument("--room", help="Join an existing multiplayer room code.")
    parser.add_argument("--alias", help="Runner alias for multiplayer.")
    parser.add_argument("--style", help="Runner style for multiplayer.")
    parser.add_argument("--look", help="Runner look for multiplayer.")
    parser.add_argument("--home", help="Runner home turf for multiplayer.")
    parser.add_argument("--poll", type=float, default=1.0, help="Multiplayer refresh interval in seconds.")
    parser.add_argument("--no-resume", action="store_true", help="Do not reuse the last multiplayer runner session.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.online:
        from online_tui import main as online_main

        return online_main(build_online_argv(args))
    try:
        engine = load_auth_engine(args.auth)
    except Exception as exc:  # noqa: BLE001
        print(f"Failed to load city seed: {exc}", file=sys.stderr)
        return 1

    if args.smoke:
        return smoke_test(engine, DialogDirector.fallback(engine))

    cache_path = DialogDirector.cache_path_for(engine)
    refresh_dialog = args.refresh_dialog_pack
    if refresh_dialog or not cache_path.exists():
        print("Listening to the city...", file=sys.stderr)

    try:
        dialogue, _cache_hit = DialogDirector.load(engine, refresh=refresh_dialog)
    except Exception as exc:  # noqa: BLE001
        if refresh_dialog and cache_path.exists():
            print(f"Fresh city chatter failed, falling back to the cache: {exc}", file=sys.stderr)
            try:
                dialogue, _cache_hit = DialogDirector.load(engine, refresh=False)
            except Exception as cached_exc:  # noqa: BLE001
                print(f"Failed to load city chatter: {cached_exc}", file=sys.stderr)
                return 1
        else:
            print(f"Failed to load city chatter: {exc}", file=sys.stderr)
            return 1

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Interactive mode needs a TTY. Run with --smoke for a non-interactive check.", file=sys.stderr)
        return 1

    return curses.wrapper(lambda stdscr: run_game(stdscr, engine, dialogue))


if __name__ == "__main__":
    raise SystemExit(main())
