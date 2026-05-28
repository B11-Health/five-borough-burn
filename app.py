from __future__ import annotations

import asyncio
import argparse
import contextlib
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

try:
    from main import PLAYER_LOOKS, PLAYER_STYLES
    from online_core import DEFAULT_DISTRICTS, MultiplayerEngine, RoomActionError
except ModuleNotFoundError:  # pragma: no cover - package import path
    from codex_authwars.main import PLAYER_LOOKS, PLAYER_STYLES
    from codex_authwars.online_core import DEFAULT_DISTRICTS, MultiplayerEngine, RoomActionError


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

engine = MultiplayerEngine()
connections: dict[str, dict[WebSocket, str]] = defaultdict(dict)
engine_lock = asyncio.Lock()
room_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def cleanup_rooms_loop() -> None:
    while True:
        await asyncio.sleep(600)
        async with engine_lock:
            engine.cleanup_idle_rooms()


@asynccontextmanager
async def lifespan(_: Starlette):
    task = asyncio.create_task(cleanup_rooms_loop(), name="fbb-room-cleanup")
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = Starlette(debug=False, lifespan=lifespan)
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.route("/healthz")
async def healthz(_request: Request) -> JSONResponse:
    return JSONResponse({"ok": True, "rooms": len(engine.rooms)})


def options_payload() -> dict[str, Any]:
    return {
        "styles": list(PLAYER_STYLES.items()),
        "looks": PLAYER_LOOKS,
        "districts": DEFAULT_DISTRICTS,
    }


def normalize_join_payload(payload: dict[str, Any]) -> dict[str, str | None]:
    return {
        "alias": str(payload.get("alias", "")).strip()[:18] or "Runner",
        "room_code": str(payload.get("roomCode", "")).strip(),
        "style": str(payload.get("style", "")).strip() or next(iter(PLAYER_STYLES)),
        "look": str(payload.get("look", "")).strip() or PLAYER_LOOKS[0],
        "home": str(payload.get("home", "")).strip() or DEFAULT_DISTRICTS[0],
        "resume_player_id": str(payload.get("resumePlayerId", "")).strip() or None,
    }


async def create_or_join_room(payload: dict[str, Any]) -> tuple[str, str, bool]:
    join_data = normalize_join_payload(payload)
    async with engine_lock:
        room, player_id, resumed = engine.create_or_join_room(
            room_code=str(join_data["room_code"]),
            alias=str(join_data["alias"]),
            style=str(join_data["style"]),
            look=str(join_data["look"]),
            home=str(join_data["home"]),
            resume_player_id=join_data["resume_player_id"],
        )
    return room.code, player_id, resumed


async def room_snapshot(room_code: str, player_id: str) -> dict[str, Any]:
    async with room_locks[room_code]:
        return engine.snapshot(room_code, player_id)


async def run_room_mutation(room_code: str, action: Any) -> None:
    async with room_locks[room_code]:
        action()
    await broadcast_room(room_code)


async def request_payload(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def room_error_response(exc: RoomActionError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.route("/api/options")
async def api_options(_request: Request) -> JSONResponse:
    return JSONResponse(options_payload())


@app.route("/api/join", methods=["POST"])
async def api_join(request: Request) -> JSONResponse:
    payload = await request_payload(request)
    try:
        room_code, player_id, resumed = await create_or_join_room(payload)
    except RoomActionError as exc:
        return room_error_response(exc)
    return JSONResponse(
        {
            "roomCode": room_code,
            "playerId": player_id,
            "resumed": resumed,
            "state": await room_snapshot(room_code, player_id),
        }
    )


@app.route("/api/snapshot")
async def api_snapshot(request: Request) -> JSONResponse:
    room_code = str(request.query_params.get("roomCode", "")).strip()
    player_id = str(request.query_params.get("playerId", "")).strip()
    try:
        state = await room_snapshot(room_code, player_id)
    except RoomActionError as exc:
        return room_error_response(exc)
    return JSONResponse(state)


@app.route("/api/start", methods=["POST"])
async def api_start(request: Request) -> JSONResponse:
    payload = await request_payload(request)
    room_code = str(payload.get("roomCode", "")).strip()
    player_id = str(payload.get("playerId", "")).strip()
    try:
        await run_room_mutation(room_code, lambda: engine.start_game(room_code, player_id))
        state = await room_snapshot(room_code, player_id)
    except RoomActionError as exc:
        return room_error_response(exc)
    return JSONResponse(state)


@app.route("/api/action", methods=["POST"])
async def api_action(request: Request) -> JSONResponse:
    payload = await request_payload(request)
    room_code = str(payload.get("roomCode", "")).strip()
    player_id = str(payload.get("playerId", "")).strip()
    try:
        await run_room_mutation(room_code, lambda: engine.apply_action(room_code, player_id, payload))
        state = await room_snapshot(room_code, player_id)
    except RoomActionError as exc:
        return room_error_response(exc)
    return JSONResponse(state)


@app.route("/api/chat", methods=["POST"])
async def api_chat(request: Request) -> JSONResponse:
    payload = await request_payload(request)
    room_code = str(payload.get("roomCode", "")).strip()
    player_id = str(payload.get("playerId", "")).strip()
    body = str(payload.get("body", ""))
    try:
        await run_room_mutation(room_code, lambda: engine.chat(room_code, player_id, body))
        state = await room_snapshot(room_code, player_id)
    except RoomActionError as exc:
        return room_error_response(exc)
    return JSONResponse(state)


@app.route("/api/disconnect", methods=["POST"])
async def api_disconnect(request: Request) -> JSONResponse:
    payload = await request_payload(request)
    room_code = str(payload.get("roomCode", "")).strip()
    player_id = str(payload.get("playerId", "")).strip()
    async with room_locks[room_code]:
        engine.disconnect(room_code, player_id)
    await broadcast_room(room_code)
    return JSONResponse({"ok": True})


@app.route("/")
async def index(_request: Request) -> FileResponse | PlainTextResponse:
    if STATIC_DIR.exists():
        return FileResponse(STATIC_DIR / "index.html")
    return PlainTextResponse("Five Borough Burn room server is live.\n")


async def send_snapshot(room_code: str, websocket: WebSocket, player_id: str) -> None:
    async with room_locks[room_code]:
        state = engine.snapshot(room_code, player_id)
    await websocket.send_json({"type": "snapshot", "state": state})


async def broadcast_room(room_code: str) -> None:
    room_clients = connections.get(room_code, {})
    if not room_clients:
        return
    stale: list[tuple[WebSocket, str]] = []
    for websocket, player_id in list(room_clients.items()):
        try:
            await send_snapshot(room_code, websocket, player_id)
        except Exception:  # noqa: BLE001
            stale.append((websocket, player_id))
    for websocket, player_id in stale:
        room_clients.pop(websocket, None)
        engine.disconnect(room_code, player_id)


async def send_error(websocket: WebSocket, message: str) -> None:
    await websocket.send_json({"type": "error", "message": message})


@app.websocket_route("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    room_code = ""
    player_id = ""
    try:
        while True:
            payload = await websocket.receive_json()
            msg_type = str(payload.get("type", "")).strip().lower()

            if msg_type == "join":
                try:
                    room_code, player_id, resumed = await create_or_join_room(payload)
                except RoomActionError as exc:
                    await send_error(websocket, str(exc))
                    continue
                connections[room_code][websocket] = player_id
                await websocket.send_json({"type": "joined", "roomCode": room_code, "playerId": player_id, "resumed": resumed})
                await broadcast_room(room_code)
                continue

            if not room_code or not player_id:
                await send_error(websocket, "Join a room first.")
                continue

            if msg_type == "start":
                try:
                    await run_room_mutation(room_code, lambda: engine.start_game(room_code, player_id))
                except RoomActionError as exc:
                    await send_error(websocket, str(exc))
                    continue
                continue

            if msg_type == "action":
                try:
                    await run_room_mutation(room_code, lambda: engine.apply_action(room_code, player_id, payload))
                except RoomActionError as exc:
                    await send_error(websocket, str(exc))
                    continue
                continue

            if msg_type == "chat":
                body = str(payload.get("body", ""))
                try:
                    await run_room_mutation(room_code, lambda: engine.chat(room_code, player_id, body))
                except RoomActionError as exc:
                    await send_error(websocket, str(exc))
                    continue
                continue

            if msg_type == "ping":
                await websocket.send_json({"type": "pong"})
                continue

            await send_error(websocket, "Unknown message.")
    except WebSocketDisconnect:
        pass
    finally:
        if room_code and websocket in connections.get(room_code, {}):
            connections[room_code].pop(websocket, None)
            engine.disconnect(room_code, player_id)
            await broadcast_room(room_code)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Five Borough Burn room server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host.")
    parser.add_argument("--port", default=8000, type=int, help="Bind port.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        import uvicorn
    except ModuleNotFoundError as exc:  # pragma: no cover - runtime dependency
        raise SystemExit(
            "uvicorn is required for the room server. Install with: pip install 'five-borough-burn[online]'"
        ) from exc
    uvicorn.run("app:app", host=args.host, port=args.port, reload=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
