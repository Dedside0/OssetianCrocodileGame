from uuid import uuid4

from flask_socketio import SocketIO


def register_events(socketio: SocketIO) -> None:
    @socketio.on("probe", namespace="/diagnostics")
    def handle_probe():
        socketio.emit("probe_result", {"id": uuid4().hex}, namespace="/diagnostics")
