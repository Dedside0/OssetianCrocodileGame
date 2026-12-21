"""Socket.IO adapter for the public lobby contract in the default namespace."""

from threading import RLock

from flask import request

from rooms import RoomError, RoomStore

NAMESPACE = "/"


def _channel(code):
    return f"game-room:{code}"


def register_room_events(
    socketio, *, topic_exists, store=None, on_empty=None, draw_options=None
):
    """Install room handlers linked to the server-side topic catalog."""
    store = (
        RoomStore(draw_options=draw_options) if store is None else store
    )
    # Keep enter/leave and the associated broadcast in snapshot order even
    # when requests from two players are handled on different threads.
    dispatch_lock = RLock()

    def emit(event, payload, target):
        socketio.emit(event, payload, to=target, namespace=NAMESPACE)

    def reject(sid, error):
        payload = {"code": error.code, "message": str(error)}
        emit("room_error", payload, sid)
        return {"ok": False, **payload}

    def send_options(options, artist_sid):
        if options is not None and artist_sid is not None:
            emit("word_options", options, artist_sid)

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
                    if removed and removed.state is None and on_empty:
                        on_empty(removed.code)
                    return {"ok": False}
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
        sid = request.sid
        with dispatch_lock:
            if not socketio.server.manager.is_connected(sid, NAMESPACE):
                # A queued event can run after its disconnect handler.
                return {"ok": False}
            try:
                result = store.start(sid)
            except RoomError as exc:
                return reject(sid, exc)
            channel = _channel(result.code)
            emit("room_state", result.state, channel)
            emit("round_started", result.round_started, channel)
            send_options(result.word_options, result.artist_sid)
            return {"ok": True}

    @socketio.on("guess", namespace=NAMESPACE)
    def guess(data=None, *extra):
        sid = request.sid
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
            if result.round_ended is not None:
                emit("round_ended", result.round_ended, channel)
            send_options(result.word_options, result.artist_sid)
            if result.round_started is not None:
                emit("round_started", result.round_started, channel)
            if result.game_over is not None:
                emit("game_over", result.game_over, channel)
            if result.state is not None:
                emit("room_state", result.state, channel)
            return {"ok": True}

    def depart():
        sid = request.sid
        with dispatch_lock:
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
                    emit("room_state", result.state, channel)
                elif on_empty:
                    on_empty(result.code)
            return {"ok": True}

    @socketio.on("leave_room", namespace=NAMESPACE)
    def leave_room(*_ignored):
        return depart()

    @socketio.on("disconnect", namespace=NAMESPACE)
    def disconnect(_reason=None):
        depart()

    return store
