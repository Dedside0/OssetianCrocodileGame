from flask import Flask, render_template
from flask_socketio import SocketIO

from realtime import register_events

app = Flask(__name__)
socketio = SocketIO(app, async_mode="threading")
register_events(socketio)


@app.get("/")
def index():
    return render_template("diagnostics.html")


if __name__ == "__main__":
    # Local development only. Keep the diagnostic server on loopback.
    socketio.run(app, host="127.0.0.1", port=5000, allow_unsafe_werkzeug=True)
