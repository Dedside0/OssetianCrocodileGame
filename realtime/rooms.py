"""Socket.IO adapter for the lobby and match events in the default namespace."""

from itertools import count
from threading import RLock, Timer

from flask import request

from portal import Launch
from portal.client import PortalError, PortalLoginError
from rooms import RoomError, RoomStore

NAMESPACE = "/"


def _channel(code):
    return f"game-room:{code}"


def _default_timer(delay, callback):
    timer = Timer(max(0.0, delay), callback)
    timer.daemon = True
    timer.start()
    return timer


def register_room_events(
    socketio,
    *,
    topic_exists,
    store=None,
    on_empty=None,
    draw_options=None,
    timer_factory=None,
    resolve_launch=None,
    portal_results=None,
):
    """Install room handlers linked to the server-side topic catalog."""
    store = (
        RoomStore(draw_options=draw_options) if store is None else store
    )
    timer_factory = timer_factory or _default_timer
    # Keep enter/leave and the associated broadcast in snapshot order even
    # when requests from two players are handled on different threads.
    dispatch_lock = RLock()
    timers = {}
    timer_versions = {}
    versions = count(1)
    identities = {}
    announced_matches = {}

    def emit(event, payload, target):
        socketio.emit(event, payload, to=target, namespace=NAMESPACE)

    def reject(sid, error):
        payload = {"code": error.code, "message": str(error)}
        emit("room_error", payload, sid)
        return {"ok": False, **payload}

    def portal_fail(sid, code, message):
        payload = {"code": code, "message": message}
        emit("room_error", payload, sid)
        return {"ok": False, **payload}

    def emit_player_result(sid, player, match_id):
        """Emit private result state and submit only authorized profiles."""
        if portal_results is None:
            return None
        results = player["results"]
        total = sum(item["points"] for item in results)
        base = {
            "matchId": match_id,
            "totalPoints": total,
            "resultsCount": len(results),
        }
        launch = identities.get(sid)
        session_id = getattr(launch, "session_id", None) if launch else None
        profile = getattr(launch, "profile", None) if launch else None
        if not session_id:
            emit("portal_result", {
                "state": "login_required", "canLogin": False, **base,
            }, sid)
            return False
        if profile is None:
            emit("portal_result", {
                "state": "login_required", "canLogin": True, **base,
            }, sid)
            return False
        if not results:
            emit("portal_result", {
                "state": "saved", "submitted": 0, "alreadySaved": 0, **base,
            }, sid)
            return True
        try:
            summary = portal_results.submit(
                session_id, match_id, player["id"], results
            )
        except PortalError:
            emit("portal_result", {
                "state": "error",
                "message": "Не удалось сохранить результат на портале. Попробуй ещё раз.",
                **base,
            }, sid)
            return False
        emit("portal_result", {"state": "saved", **base, **summary}, sid)
        return True

    def after_match(code):
        if portal_results is None:
            return
        records = store.match_records(code)
        if records is None:
            return
        match_id = records["matchId"]
        if announced_matches.get(code) == match_id:
            return
        announced_matches[code] = match_id
        for player in records["players"]:
            emit_player_result(player["sid"], player, match_id)

    def send_options(options, artist_sid):
        if options is not None and artist_sid is not None:
            emit("word_options", options, artist_sid)

    def cancel_timer(code):
        timer_versions[code] = next(versions)
        handle = timers.pop(code, None)
        if handle is not None:
            handle.cancel()

    def arm_timer(code, timer):
        cancel_timer(code)
        if timer is None:
            return
        version = timer_versions[code]
        round_id = timer["roundId"]
        kind = timer["kind"]

        def fire():
            if timer_versions.get(code) != version:
                return
            game_over_code = None
            with dispatch_lock:
                if timer_versions.get(code) != version:
                    return
                if kind == "choice":
                    result = store.expire_choice(code, round_id)
                    if result is None:
                        return
                    emit("chosen_word", result.chosen_word, result.artist_sid)
                    emit("room_state", result.state, _channel(code))
                    arm_timer(code, result.timer)
                else:
                    result = store.expire_round(code, round_id)
                    if result is None:
                        return
                    emit_round_change(result)
                    arm_timer(code, result.timer)
                    if result.game_over is not None:
                        game_over_code = code
            if game_over_code is not None:
                after_match(game_over_code)

        handle = timer_factory(timer["delay"], fire)
        if timer_versions.get(code) == version:
            timers[code] = handle
        else:
            handle.cancel()

    def emit_round_change(result):
        channel = _channel(result.code)
        if result.round_ended is not None:
            emit("round_ended", result.round_ended, channel)
        if result.round_started is not None:
            emit("round_started", result.round_started, channel)
        send_options(result.word_options, result.artist_sid)
        if result.game_over is not None:
            emit("game_over", result.game_over, channel)
        if result.state is not None:
            emit("room_state", result.state, channel)

    def start_handler(event):
        sid = request.sid
        with dispatch_lock:
            if not socketio.server.manager.is_connected(sid, NAMESPACE):
                return {"ok": False}
            try:
                if event == "rematch":
                    result = store.rematch(sid)
                else:
                    result = store.start(sid)
            except RoomError as exc:
                return reject(sid, exc)
            channel = _channel(result.code)
            announced_matches.pop(result.code, None)
            emit("room_state", result.state, channel)
            emit("round_started", result.round_started, channel)
            send_options(result.word_options, result.artist_sid)
            arm_timer(result.code, result.timer)
            return {"ok": True}

    def change(event, data):
        sid = request.sid
        data = data if isinstance(data, dict) else {}
        with dispatch_lock:
            if not socketio.server.manager.is_connected(sid, NAMESPACE):
                # A queued event can run after its disconnect handler.
                return {"ok": False}
            try:
                if event == "create_room":
                    topic = data.get("topic")
                    if not isinstance(topic, str) or not topic_exists(topic):
                        raise RoomError("INVALID_TOPIC")
                    result = store.create(sid, data.get("name"), topic)
                else:
                    result = store.join(
                        sid, data.get("name"), data.get("code")
                    )
            except RoomError as exc:
                return reject(sid, exc)

            channel = _channel(result.state["code"])
            if result.added:
                try:
                    socketio.server.enter_room(
                        sid, channel, namespace=NAMESPACE
                    )
                except (ValueError, KeyError):
                    # Connection gone before the transport membership was set.
                    removed = store.leave(sid)
                    identities.pop(sid, None)
                    if removed and removed.state is None and on_empty:
                        on_empty(removed.code)
                    return {"ok": False}
            launch = resolve_launch() if resolve_launch is not None else None
            identities[sid] = launch
            emit("room_state", result.state, channel if result.added else sid)
            return {"ok": True, "playerId": result.player_id}

    @socketio.on("create_room", namespace=NAMESPACE)
    def create_room(data=None, *extra):
        return change("create_room", None if extra else data)

    @socketio.on("join_room", namespace=NAMESPACE)
    def join_room(data=None, *extra):
        return change("join_room", None if extra else data)

    @socketio.on("start_game", namespace=NAMESPACE)
    def start_game(*_ignored):
        return start_handler("start_game")

    @socketio.on("rematch", namespace=NAMESPACE)
    def rematch(*_ignored):
        return start_handler("rematch")

    @socketio.on("choose_word", namespace=NAMESPACE)
    def choose_word(data=None, *extra):
        sid = request.sid
        with dispatch_lock:
            if not socketio.server.manager.is_connected(sid, NAMESPACE):
                return {"ok": False}
            try:
                result = store.choose_word(sid, None if extra else data)
            except RoomError as exc:
                return reject(sid, exc)
            channel = _channel(result.code)
            emit("chosen_word", result.chosen_word, result.artist_sid)
            emit("room_state", result.state, channel)
            arm_timer(result.code, result.timer)
            return {"ok": True}

    @socketio.on("request_hint", namespace=NAMESPACE)
    def request_hint(data=None, *extra):
        sid = request.sid
        with dispatch_lock:
            if not socketio.server.manager.is_connected(sid, NAMESPACE):
                return {"ok": False}
            try:
                result = store.request_hint(sid, None if extra else data)
            except RoomError as exc:
                return reject(sid, exc)
            emit("hint", result.hint, sid)
            return {"ok": True, "remaining": result.hint["remaining"]}

    @socketio.on("guess", namespace=NAMESPACE)
    def guess(data=None, *extra):
        sid = request.sid
        game_over_code = None
        with dispatch_lock:
            if not socketio.server.manager.is_connected(sid, NAMESPACE):
                return {"ok": False}
            try:
                result = store.guess(sid, None if extra else data)
            except RoomError as exc:
                return reject(sid, exc)
            channel = _channel(result.code)
            # The answer and other players' guesses stay private.
            emit("guess_result", result.result, sid)
            if result.guess_made is not None:
                emit("guess_made", result.guess_made, channel)
            if result.state is not None:
                emit_round_change(result)
                arm_timer(result.code, result.timer)
                if result.game_over is not None:
                    game_over_code = result.code
        if game_over_code is not None:
            after_match(game_over_code)
        return {"ok": True}

    def depart():
        sid = request.sid
        game_over_code = None
        with dispatch_lock:
            identities.pop(sid, None)
            result = store.leave(sid)
            if result is not None:
                channel = _channel(result.code)
                socketio.server.leave_room(sid, channel, namespace=NAMESPACE)
                if result.state is not None:
                    # One departure produces at most one round transition.
                    if result.round_ended is not None:
                        emit("round_ended", result.round_ended, channel)
                    if result.round_started is not None:
                        emit("round_started", result.round_started, channel)
                    send_options(result.word_options, result.artist_sid)
                    if result.game_over is not None:
                        emit("game_over", result.game_over, channel)
                        game_over_code = result.code
                    emit("room_state", result.state, channel)
                    arm_timer(result.code, result.timer)
                else:
                    cancel_timer(result.code)
                    announced_matches.pop(result.code, None)
                    if on_empty:
                        on_empty(result.code)
        if game_over_code is not None:
            after_match(game_over_code)
        return {"ok": True}

    @socketio.on("portal_login", namespace=NAMESPACE)
    def portal_login(data=None, *extra):
        sid = request.sid
        if portal_results is None:
            return portal_fail(sid, "PORTAL_UNAVAILABLE", "Портал недоступен.")
        if not socketio.server.manager.is_connected(sid, NAMESPACE):
            return {"ok": False}
        data = data if isinstance(data, dict) and not extra else {}
        with dispatch_lock:
            launch = identities.get(sid)
            session_id = getattr(launch, "session_id", None) if launch else None
            ref = store.player_location(sid)
        if ref is None:
            return reject(sid, RoomError("NOT_IN_ROOM"))
        if not session_id:
            return portal_fail(
                sid, "PORTAL_SESSION_MISSING",
                "Вход в рейтинг доступен только при запуске игры из портала.",
            )
        try:
            profile = portal_results.login(
                session_id, data.get("login"), data.get("password")
            )
        except PortalLoginError:
            return portal_fail(
                sid, "PORTAL_LOGIN_FAILED", "Неверный логин или пароль."
            )
        except PortalError:
            return portal_fail(
                sid, "PORTAL_UNAVAILABLE", "Портал недоступен. Попробуй позже."
            )
        updated = Launch(session_id, profile, "player")
        identities[sid] = updated
        emit("portal_state", updated.public(), sid)
        records = store.match_records(ref["code"])
        player = next(
            (p for p in records["players"] if p["id"] == ref["id"]),
            None,
        ) if records else None
        if player is None or records is None:
            emit("portal_result", {
                "state": "saved", "totalPoints": 0, "resultsCount": 0,
                "submitted": 0, "alreadySaved": 0,
            }, sid)
            return {"ok": True, "saved": True}
        saved = emit_player_result(sid, player, records["matchId"])
        return {"ok": True, "saved": bool(saved)}

    @socketio.on("retry_result", namespace=NAMESPACE)
    def retry_result(*_ignored):
        sid = request.sid
        if portal_results is None:
            return portal_fail(sid, "PORTAL_UNAVAILABLE", "Портал недоступен.")
        if not socketio.server.manager.is_connected(sid, NAMESPACE):
            return {"ok": False}
        ref = store.player_location(sid)
        if ref is None:
            return reject(sid, RoomError("NOT_IN_ROOM"))
        records = store.match_records(ref["code"])
        player = next(
            (p for p in records["players"] if p["id"] == ref["id"]),
            None,
        ) if records else None
        if player is None or records is None:
            return reject(sid, RoomError("ROOM_NOT_FOUND"))
        saved = emit_player_result(sid, player, records["matchId"])
        return {"ok": True, "saved": bool(saved)}

    @socketio.on("leave_room", namespace=NAMESPACE)
    def leave_room(*_ignored):
        return depart()

    @socketio.on("disconnect", namespace=NAMESPACE)
    def disconnect(_reason=None):
        depart()

    return store
