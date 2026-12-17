import unittest

from server import app, socketio


class ServerTests(unittest.TestCase):
    def test_diagnostics_page(self):
        client = app.test_client()
        self.assertEqual(client.get("/").status_code, 200)
        with client.get("/static/vendor/socket.io.min.js") as response:
            self.assertEqual(response.status_code, 200)

    def test_signal_reaches_both_diagnostic_clients_only(self):
        namespace = "/diagnostics"
        first = socketio.test_client(app, namespace=namespace)
        second = socketio.test_client(app, namespace=namespace)
        other = socketio.test_client(app)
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
