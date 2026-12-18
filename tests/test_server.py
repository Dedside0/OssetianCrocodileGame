import unittest

from server import create_app


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app("sqlite+pysqlite:///:memory:")
        self.socketio = self.app.extensions["socketio"]
        self.addCleanup(self.app.extensions["missions"].close)

    def test_game_page(self):
        response = self.app.test_client().get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Крокодил", response.get_data(as_text=True))

    def test_diagnostics_page(self):
        client = self.app.test_client()
        self.assertEqual(client.get("/diagnostics").status_code, 200)
        with client.get("/static/vendor/socket.io.min.js") as response:
            self.assertEqual(response.status_code, 200)

    def test_topics_api_only_exposes_category_ids_and_labels(self):
        response = self.app.test_client().get("/api/topics")
        self.assertEqual(response.status_code, 200)
        topics = response.get_json()
        self.assertCountEqual(
            topics,
            [
                {"id": "animals", "name": "Животные"},
                {"id": "objects", "name": "Предметы"},
            ],
        )

    def test_room_routes_use_the_dictionary(self):
        player = self.socketio.test_client(self.app)
        self.addCleanup(player.disconnect)
        invalid = player.emit(
            "create_room", {"name": "Давид", "topic": "unknown"}, callback=True
        )
        self.assertEqual(invalid["code"], "INVALID_TOPIC")
        player.get_received()
        created = player.emit(
            "create_room", {"name": "Давид", "topic": "animals"}, callback=True
        )
        self.assertTrue(created["ok"])
        state = next(
            event["args"][0]
            for event in player.get_received()
            if event["name"] == "room_state"
        )
        self.assertEqual(state["topic"], "animals")
        self.assertEqual(state["hostId"], created["playerId"])

    def test_signal_reaches_both_diagnostic_clients_only(self):
        namespace = "/diagnostics"
        first = self.socketio.test_client(self.app, namespace=namespace)
        second = self.socketio.test_client(self.app, namespace=namespace)
        other = self.socketio.test_client(self.app)
        self.addCleanup(other.disconnect)
        for client in (first, second):
            self.addCleanup(client.disconnect, namespace)

        previous = None
        for sender in (first, second):
            sender.emit("probe", namespace=namespace)
            events = first.get_received(namespace)
            self.assertEqual(events, second.get_received(namespace))
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["name"], "probe_result")
            signal = events[0]["args"][0]["id"]
            self.assertRegex(signal, r"^[0-9a-f]{32}$")
            self.assertNotEqual(signal, previous)
            previous = signal
            self.assertEqual(other.get_received(), [])
