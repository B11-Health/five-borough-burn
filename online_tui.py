#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

try:
    import curses
except ModuleNotFoundError as exc:
    if os.name == "nt":
        raise SystemExit(
            "Five Borough Burn multiplayer needs the Windows curses shim. "
            "Run `pip install --upgrade five-borough-burn` or `pip install windows-curses`."
        ) from exc
    raise


PROJECT_DIR = Path(__file__).resolve().parent
APP_HOME = Path(os.environ.get("FBB_HOME", Path.home() / ".five-borough-burn")).expanduser()
SESSION_PATH = APP_HOME / "online-session.json"
DEFAULT_SERVER = "http://127.0.0.1:8000"
REQUEST_TIMEOUT = 8


class ApiError(RuntimeError):
    pass


class OnlineApi:
    def __init__(self, server: str) -> None:
        self.server = server.rstrip("/")

    def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        query: dict[str, str] | None = None,
    ) -> Any:
        url = f"{self.server}{path}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query)}"

        headers = {"Accept": "application/json"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            message = exc.reason
            try:
                details = json.loads(exc.read().decode("utf-8"))
                message = str(details.get("detail", message))
            except Exception:
                pass
            raise ApiError(message) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise ApiError(f"Could not reach {self.server}: {reason}") from exc

        if not body:
            return {}
        return json.loads(body)

    def options(self) -> dict[str, Any]:
        return self._request("GET", "/api/options")

    def join(
        self,
        *,
        alias: str,
        room_code: str,
        style: str,
        look: str,
        home: str,
        resume_player_id: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/join",
            payload={
                "alias": alias,
                "roomCode": room_code,
                "style": style,
                "look": look,
                "home": home,
                "resumePlayerId": resume_player_id,
            },
        )

    def snapshot(self, *, room_code: str, player_id: str) -> dict[str, Any]:
        return self._request("GET", "/api/snapshot", query={"roomCode": room_code, "playerId": player_id})

    def start(self, *, room_code: str, player_id: str) -> dict[str, Any]:
        return self._request("POST", "/api/start", payload={"roomCode": room_code, "playerId": player_id})

    def action(self, *, room_code: str, player_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        action_payload = {"roomCode": room_code, "playerId": player_id}
        action_payload.update(payload)
        return self._request("POST", "/api/action", payload=action_payload)

    def chat(self, *, room_code: str, player_id: str, body: str) -> dict[str, Any]:
        return self._request("POST", "/api/chat", payload={"roomCode": room_code, "playerId": player_id, "body": body})

    def disconnect(self, *, room_code: str, player_id: str) -> None:
        self._request("POST", "/api/disconnect", payload={"roomCode": room_code, "playerId": player_id})


def money(value: int) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,}"


def load_session() -> dict[str, str]:
    try:
        data = json.loads(SESSION_PATH.read_text())
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items()}


def save_session(session: dict[str, str]) -> None:
    SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
    SESSION_PATH.write_text(json.dumps(session, indent=2, sort_keys=True) + "\n")


def normalize_server(server: str) -> str:
    text = server.strip() or DEFAULT_SERVER
    if "://" not in text:
        text = f"http://{text}"
    return text.rstrip("/")


def resolve_choice(raw: str, options: list[str], default: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        return default
    if cleaned.isdigit():
        index = int(cleaned) - 1
        if 0 <= index < len(options):
            return options[index]
    for option in options:
        if cleaned.lower() == option.lower():
            return option
    raise ValueError("Pick a listed number or exact name.")


def prompt_value(prompt: str, default: str = "") -> str:
    label = f"{prompt} [{default}]: " if default else f"{prompt}: "
    return input(label).strip() or default


def prompt_choice(prompt: str, options: list[str], default: str) -> str:
    print(f"\n{prompt}")
    for idx, option in enumerate(options, start=1):
        marker = " (default)" if option == default else ""
        print(f"  {idx}. {option}{marker}")
    while True:
        raw = input("> ").strip()
        try:
            return resolve_choice(raw, options, default)
        except ValueError as exc:
            print(exc)


def select_profile(args: argparse.Namespace, api: OnlineApi) -> dict[str, str]:
    options = api.options()
    styles = [name for name, _desc in options["styles"]]
    looks = list(options["looks"])
    districts = list(options["districts"])

    session = load_session()
    server = normalize_server(args.server)
    alias = args.alias or prompt_value("Alias", session.get("alias", "Runner"))
    room_code = (args.room or prompt_value("Room code blank to create", session.get("roomCode", ""))).upper()
    style = args.style or prompt_choice("Style", styles, session.get("style", styles[0]))
    look = args.look or prompt_choice("Look", looks, session.get("look", looks[0]))
    home = args.home or prompt_choice("Home turf", districts, session.get("home", districts[0]))

    resume_player_id = ""
    if not args.no_resume and session.get("server") == server and session.get("roomCode", "").upper() == room_code:
        resume_player_id = session.get("playerId", "")

    return {
        "server": server,
        "alias": alias,
        "roomCode": room_code,
        "style": style,
        "look": look,
        "home": home,
        "resumePlayerId": resume_player_id,
    }


def add_line(stdscr: curses.window, row: int, col: int, text: str, width: int, attr: int = 0) -> int:
    rows, _cols = stdscr.getmaxyx()
    if row >= rows - 1 or width <= 0:
        return row
    clipped = text[: max(0, width - 1)]
    stdscr.addnstr(row, col, clipped, width - 1, attr)
    return row + 1


def wrap_block(lines: list[str], width: int) -> list[str]:
    wrapped: list[str] = []
    for line in lines:
        if not line:
            wrapped.append("")
            continue
        wrapped.extend(textwrap.wrap(line, width=max(10, width - 1)) or [""])
    return wrapped


def render_columns(stdscr: curses.window, row: int, left_lines: list[str], right_lines: list[str]) -> None:
    rows, cols = stdscr.getmaxyx()
    gutter = 3
    left_width = max(24, (cols - gutter - 2) // 2)
    right_width = max(24, cols - left_width - gutter - 2)
    left = wrap_block(left_lines, left_width)
    right = wrap_block(right_lines, right_width)
    height = rows - row - 2
    for idx in range(height):
        if idx < len(left):
            stdscr.addnstr(row + idx, 0, left[idx], left_width)
        if idx < len(right):
            stdscr.addnstr(row + idx, left_width + gutter, right[idx], right_width)


def render_lobby(snapshot: dict[str, Any]) -> tuple[list[str], list[str]]:
    you = snapshot["you"]
    left = [
        "Players",
        *[
            f"{'*' if player['id'] == you['id'] else ' '} {player['alias']} | {player['style']} | {player['home']} | "
            f"{'host' if player['host'] else 'crew'} | {'online' if player['online'] else 'offline'}"
            for player in snapshot["players"]
        ],
    ]
    right = [
        "Street Feed",
        *[f"- {line}" for line in snapshot["feed"][:8]],
        "",
        "Crew Burner",
        *[f"{message['stamp']} {message['speaker']}: {message['body']}" for message in snapshot["burner"][:8]],
    ]
    return left, right


def offer_label(offer: dict[str, Any]) -> str:
    owner = "You" if offer["mine"] else offer["sellerAlias"]
    district = offer["sellerDistrict"]
    online = "online" if offer["sellerOnline"] else "offline"
    return f"#{offer['id']} {offer['drug']} x{offer['qty']} @ {money(offer['unitPrice'])} | {owner} | {district} | {online}"


def render_live(snapshot: dict[str, Any]) -> tuple[list[str], list[str]]:
    you = snapshot["you"]
    left = [
        "Market",
        *[
            f"{item['name']:<8} {money(item['price']):>8}  {item['mood']:<5}  free {item['available']}/{item['owned']}"
            for item in snapshot["market"]
        ],
        "",
        "Crew Board",
        *[
            f"{'*' if player['id'] == you['id'] else ' '} {player['alias'][:12]:<12} "
            f"{money(player['netWorth']):>9} {player['district'][:14]:<14} "
            f"{'ready' if not player['endedDay'] and player['actionsLeft'] > 0 else 'locked'}"
            for player in snapshot["players"][:6]
        ],
    ]
    inventory = ", ".join(
        (
            f"{entry['name']} x{entry['qty']}"
            if entry["reservedQty"] <= 0
            else f"{entry['name']} x{entry['qty']} ({entry['availableQty']} free, {entry['reservedQty']} listed)"
        )
        for entry in you["inventory"]
        if entry["qty"] > 0
    ) or "Empty stash"
    offers = snapshot.get("offers", [])
    offer_lines = [offer_label(offer) for offer in offers[:6]] or ["No open offers."]
    right = [
        "Street Feed",
        *[f"- {line}" for line in snapshot["feed"][:6]],
        "",
        "Crew Burner",
        *[f"{message['stamp']} {message['speaker']}: {message['body']}" for message in snapshot["burner"][:6]],
        "",
        "Stash",
        inventory,
        "",
        "Exchange",
        *offer_lines,
    ]
    return left, right


def prompt_curses(stdscr: curses.window, label: str, default: str = "") -> str:
    rows, cols = stdscr.getmaxyx()
    prompt = f"{label} [{default}]: " if default else f"{label}: "
    stdscr.move(rows - 1, 0)
    stdscr.clrtoeol()
    stdscr.addnstr(rows - 1, 0, prompt, max(1, cols - 1), curses.A_REVERSE)
    curses.echo()
    curses.curs_set(1)
    try:
        raw = stdscr.getstr(rows - 1, min(len(prompt), cols - 1), max(1, cols - len(prompt) - 1))
    finally:
        curses.noecho()
        curses.curs_set(0)
    text = raw.decode("utf-8", errors="ignore").strip()
    return text or default


def prompt_choice_curses(stdscr: curses.window, title: str, options: list[str], default: str) -> str:
    _rows, cols = stdscr.getmaxyx()
    while True:
        stdscr.clear()
        row = 0
        row = add_line(stdscr, row, 0, title, cols, curses.A_BOLD)
        row = add_line(stdscr, row, 0, "Type a number or exact value. Enter uses the default.", cols)
        row += 1
        for idx, option in enumerate(options, start=1):
            marker = " (default)" if option == default else ""
            row = add_line(stdscr, row, 0, f"{idx}. {option}{marker}", cols)
        stdscr.refresh()
        raw = prompt_curses(stdscr, title, default)
        try:
            return resolve_choice(raw, options, default)
        except ValueError:
            continue


def prompt_int_curses(stdscr: curses.window, label: str, default: int = 1) -> int:
    while True:
        raw = prompt_curses(stdscr, label, str(default))
        try:
            value = int(raw)
        except ValueError:
            continue
        if value > 0:
            return value


def live_help(snapshot: dict[str, Any]) -> str:
    if snapshot["phase"] == "lobby":
        return "Keys: s start | c chat | r refresh | q quit"
    if snapshot["phase"] == "finished":
        return "Keys: c chat | r refresh | q quit"
    return "Keys: b buy | e sell | t travel | o burner ops | x exchange | c chat | d end day | r refresh | q quit"


def run_action_prompt(
    stdscr: curses.window,
    api: OnlineApi,
    room_code: str,
    player_id: str,
    snapshot: dict[str, Any],
    action: str,
) -> dict[str, Any]:
    you = snapshot["you"]

    if action == "b":
        drugs = [item["name"] for item in snapshot["market"]]
        drug = prompt_choice_curses(stdscr, "Buy which drug", drugs, drugs[0])
        qty = prompt_int_curses(stdscr, "Quantity", 1)
        return api.action(room_code=room_code, player_id=player_id, payload={"action": "buy", "drug": drug, "qty": qty})

    if action == "e":
        owned = [entry["name"] for entry in you["inventory"] if entry["qty"] > 0]
        if not owned:
            raise ApiError("Your stash is empty.")
        drug = prompt_choice_curses(stdscr, "Sell which drug", owned, owned[0])
        qty = prompt_int_curses(stdscr, "Quantity", 1)
        return api.action(room_code=room_code, player_id=player_id, payload={"action": "sell", "drug": drug, "qty": qty})

    if action == "t":
        rides = snapshot["options"]["rides"]
        ride_labels = [f"{ride['label']} ({money(ride['fare'])})" for ride in rides]
        ride_label = prompt_choice_curses(stdscr, "Pick a ride", ride_labels, ride_labels[0])
        ride_index = ride_labels.index(ride_label)
        districts = [name for name in snapshot["options"]["districts"] if name != you["district"]]
        district = prompt_choice_curses(stdscr, "Destination", districts, districts[0])
        return api.action(
            room_code=room_code,
            player_id=player_id,
            payload={"action": "travel", "district": district, "ride": rides[ride_index]["key"]},
        )

    if action == "o":
        choice = prompt_choice_curses(
            stdscr,
            "Burner op",
            [
                "Push Hot Rumor",
                "Push Cold Rumor",
                "Spike Rival Heat",
                "Send Cash",
                "Pass Product",
            ],
            "Push Hot Rumor",
        )
        if choice in {"Push Hot Rumor", "Push Cold Rumor"}:
            drugs = [item["name"] for item in snapshot["market"]]
            drug = prompt_choice_curses(stdscr, "Which drug", drugs, drugs[0])
            mode = "hot" if choice == "Push Hot Rumor" else "cold"
            return api.action(room_code=room_code, player_id=player_id, payload={"action": "rumor", "drug": drug, "mode": mode})

        others = [player for player in snapshot["players"] if player["id"] != player_id]
        if not others:
            raise ApiError("Nobody else is in the room.")
        target_labels = [player["alias"] for player in others]
        target_alias = prompt_choice_curses(stdscr, "Target", target_labels, target_labels[0])
        target = next(player for player in others if player["alias"] == target_alias)

        if choice == "Spike Rival Heat":
            return api.action(room_code=room_code, player_id=player_id, payload={"action": "heat", "target": target["id"]})

        if choice == "Send Cash":
            amount = prompt_int_curses(stdscr, "Cash amount", 100)
            return api.action(
                room_code=room_code,
                player_id=player_id,
                payload={"action": "gift_cash", "target": target["id"], "amount": amount},
            )

        owned = [entry["name"] for entry in you["inventory"] if entry["qty"] > 0]
        if not owned:
            raise ApiError("Your stash is empty.")
        drug = prompt_choice_curses(stdscr, "Which drug", owned, owned[0])
        qty = prompt_int_curses(stdscr, "Quantity", 1)
        return api.action(
            room_code=room_code,
            player_id=player_id,
            payload={"action": "gift_drug", "target": target["id"], "drug": drug, "qty": qty},
        )

    if action == "d":
        return api.action(room_code=room_code, player_id=player_id, payload={"action": "end_day"})

    if action == "x":
        choice = prompt_choice_curses(
            stdscr,
            "Exchange move",
            ["Post Sale Offer", "Buy From Offer", "Pull My Offer"],
            "Post Sale Offer",
        )
        offers = snapshot.get("offers", [])

        if choice == "Post Sale Offer":
            owned = [entry for entry in you["inventory"] if entry["availableQty"] > 0]
            if not owned:
                raise ApiError("You do not have any free product to list.")
            drug_labels = [
                f"{entry['name']} ({entry['availableQty']} free / {entry['qty']} total)"
                for entry in owned
            ]
            drug_label = prompt_choice_curses(stdscr, "List which drug", drug_labels, drug_labels[0])
            entry = owned[drug_labels.index(drug_label)]
            qty = prompt_int_curses(stdscr, "Offer quantity", min(3, max(1, entry["availableQty"])))
            unit_price = prompt_int_curses(stdscr, "Unit price", 100)
            return api.action(
                room_code=room_code,
                player_id=player_id,
                payload={"action": "offer_sale", "drug": entry["name"], "qty": qty, "unitPrice": unit_price},
            )

        if choice == "Buy From Offer":
            open_offers = [offer for offer in offers if not offer["mine"]]
            if not open_offers:
                raise ApiError("There are no open crew offers.")
            labels = [offer_label(offer) for offer in open_offers]
            label = prompt_choice_curses(stdscr, "Buy which offer", labels, labels[0])
            offer = open_offers[labels.index(label)]
            qty = prompt_int_curses(stdscr, "Buy quantity", 1)
            return api.action(
                room_code=room_code,
                player_id=player_id,
                payload={"action": "accept_offer", "offerId": offer["id"], "qty": qty},
            )

        my_offers = [offer for offer in offers if offer["mine"]]
        if not my_offers:
            raise ApiError("You do not have any offers to pull.")
        labels = [offer_label(offer) for offer in my_offers]
        label = prompt_choice_curses(stdscr, "Pull which offer", labels, labels[0])
        offer = my_offers[labels.index(label)]
        return api.action(
            room_code=room_code,
            player_id=player_id,
            payload={"action": "cancel_offer", "offerId": offer["id"]},
        )

    if action == "c":
        body = prompt_curses(stdscr, "Burner message")
        if not body.strip():
            raise ApiError("Message is empty.")
        return api.chat(room_code=room_code, player_id=player_id, body=body)

    raise ApiError("Unknown action.")


def draw_screen(
    stdscr: curses.window,
    server: str,
    room_code: str,
    snapshot: dict[str, Any],
    status_line: str,
) -> None:
    stdscr.erase()
    rows, cols = stdscr.getmaxyx()
    if rows < 24 or cols < 90:
        add_line(stdscr, 0, 0, "Resize the terminal to at least 90x24.", cols, curses.A_BOLD)
        stdscr.refresh()
        return

    row = 0
    row = add_line(stdscr, row, 0, "Five Borough Burn | Crew Link", cols, curses.A_BOLD)
    row = add_line(stdscr, row, 0, f"Server: {server} | Room: {room_code or '------'} | Phase: {snapshot['phase']}", cols)

    if snapshot["phase"] == "lobby":
        row = add_line(stdscr, row, 0, f"You: {snapshot['you']['alias']} | Style: {snapshot['you']['style']} | Home: {snapshot['you']['home']}", cols)
        row = add_line(stdscr, row, 0, live_help(snapshot), cols, curses.A_DIM)
        row += 1
        left, right = render_lobby(snapshot)
    else:
        you = snapshot["you"]
        wire = snapshot["wire"]
        row = add_line(
            stdscr,
            row,
            0,
            f"You: {you['alias']} in {you['district']} | Cash {money(you['cash'])} | Debt {money(you['debt'])} | "
            f"HP {you['health']} | Heat {you['heat']} | Actions {you['actionsLeft']}",
            cols,
        )
        row = add_line(
            stdscr,
            row,
            0,
            f"Net {money(you['netWorth'])} | Stash {you['usedSpace']}/{you['capacity']} | "
            f"Hot {wire['hotDrug']} | Cold {wire['coldDrug']}",
            cols,
        )
        row = add_line(stdscr, row, 0, f"Wire: {wire['headline']} | Tip: {wire['tip']}", cols)
        row = add_line(stdscr, row, 0, live_help(snapshot), cols, curses.A_DIM)
        row += 1
        left, right = render_live(snapshot)

    render_columns(stdscr, row, left, right)
    stdscr.move(rows - 1, 0)
    stdscr.clrtoeol()
    stdscr.addnstr(rows - 1, 0, status_line[: max(1, cols - 1)], max(1, cols - 1), curses.A_REVERSE)
    stdscr.refresh()


def game_loop(
    stdscr: curses.window,
    api: OnlineApi,
    server: str,
    room_code: str,
    player_id: str,
    snapshot: dict[str, Any],
    poll_interval: float,
) -> None:
    status_line = "Connected."
    last_poll = 0.0
    curses.curs_set(0)
    stdscr.timeout(250)

    while True:
        now = time.monotonic()
        if now - last_poll >= poll_interval:
            try:
                snapshot = api.snapshot(room_code=room_code, player_id=player_id)
            except ApiError as exc:
                status_line = str(exc)
            else:
                status_line = f"Connected. Last refresh {time.strftime('%H:%M:%S')}."
            last_poll = now

        draw_screen(stdscr, server, room_code, snapshot, status_line)
        key = stdscr.getch()
        if key == -1:
            continue

        lower = chr(key).lower() if 0 <= key < 256 else ""
        if lower == "q":
            try:
                api.disconnect(room_code=room_code, player_id=player_id)
            except ApiError:
                pass
            return

        if lower == "r":
            last_poll = 0.0
            continue

        try:
            if snapshot["phase"] == "lobby":
                if lower == "s":
                    snapshot = api.start(room_code=room_code, player_id=player_id)
                    status_line = "Room started."
                elif lower == "c":
                    body = prompt_curses(stdscr, "Burner message")
                    if body.strip():
                        snapshot = api.chat(room_code=room_code, player_id=player_id, body=body)
                        status_line = "Message sent."
                continue

            if snapshot["phase"] == "finished" and lower != "c":
                continue

            if lower in {"b", "e", "t", "o", "x", "c", "d"}:
                snapshot = run_action_prompt(stdscr, api, room_code, player_id, snapshot, lower)
                status_line = "Move sent."
        except ApiError as exc:
            status_line = str(exc)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Five Borough Burn multiplayer terminal client.")
    parser.add_argument("--server", default=DEFAULT_SERVER, help="Server base URL.")
    parser.add_argument("--alias", help="Runner alias.")
    parser.add_argument("--room", help="Existing room code. Leave empty to create a room.")
    parser.add_argument("--style", help="Player style.")
    parser.add_argument("--look", help="Player look.")
    parser.add_argument("--home", help="Home turf.")
    parser.add_argument("--poll", type=float, default=1.0, help="Snapshot polling interval in seconds.")
    parser.add_argument("--no-resume", action="store_true", help="Do not reuse a saved player id for reconnect.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server = normalize_server(args.server)
    api = OnlineApi(server)

    try:
        profile = select_profile(args, api)
        joined = api.join(
            alias=profile["alias"],
            room_code=profile["roomCode"],
            style=profile["style"],
            look=profile["look"],
            home=profile["home"],
            resume_player_id=profile["resumePlayerId"],
        )
    except (ApiError, KeyboardInterrupt) as exc:
        print(exc)
        return 1

    room_code = str(joined["roomCode"])
    player_id = str(joined["playerId"])
    save_session(
        {
            "server": server,
            "roomCode": room_code,
            "playerId": player_id,
            "alias": profile["alias"],
            "style": profile["style"],
            "look": profile["look"],
            "home": profile["home"],
        }
    )

    snapshot = joined["state"]
    curses.wrapper(game_loop, api, server, room_code, player_id, snapshot, max(0.4, args.poll))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
