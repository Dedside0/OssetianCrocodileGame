"""Idempotent portal result submission after a match."""

from threading import RLock

from . import client


class PortalResults:
    """Send each player's mission results once, even if the action is repeated."""

    def __init__(self, config):
        self._config = config
        self._lock = RLock()
        self._sent = set()

    def _target(self):
        return (
            self._config.get("PORTAL_BASE_URL", ""),
            self._config.get("PORTAL_API_KEY", ""),
        )

    def login(self, session_id, login_name, password):
        base, key = self._target()
        return client.login(base, key, session_id, login_name, password)

    def submit(self, session_id, match_id, player_id, results):
        total_points = sum(item["points"] for item in results)
        submitted = skipped = 0
        with self._lock:
            base, key = self._target()
            for item in results:
                marker = (
                    match_id,
                    player_id,
                    item["round"],
                    item["missionId"],
                )
                if marker in self._sent:
                    skipped += 1
                    continue
                client.send_points(
                    base,
                    key,
                    session_id,
                    item["missionId"],
                    item["points"],
                    item["deltaTime"],
                )
                self._sent.add(marker)
                submitted += 1
        return {
            "submitted": submitted,
            "alreadySaved": skipped,
            "totalPoints": total_points,
            "resultsCount": len(results),
        }

    @property
    def sent_count(self):
        with self._lock:
            return len(self._sent)
