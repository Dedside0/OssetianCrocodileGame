"""Thread-safe, process-local lobby membership; no network or database code."""

from dataclasses import dataclass, field
import re
import secrets
import string
from threading import RLock
import unicodedata
from uuid import uuid4

MAX_PLAYERS = 8
MIN_PLAYERS = 3
MAX_NAME_LENGTH = 32

MESSAGES = {
    "INVALID_NAME": (
        "Введите имя длиной от 1 до 32 символов без управляющих знаков."
    ),
    "INVALID_CODE": "Код комнаты должен состоять из четырёх латинских букв.",
    "INVALID_TOPIC": "Выберите существующую категорию.",
    "ALREADY_IN_ROOM": "Сначала выйдите из текущей комнаты.",
    "ROOM_NOT_FOUND": "Комната с таким кодом не найдена.",
    "ROOM_FULL": "В комнате нет свободных мест.",
    "NOT_IN_ROOM": "Сначала создайте комнату или войдите в неё.",
    "NOT_HOST": "Начать матч может только хост комнаты.",
    "TOO_FEW_PLAYERS": f"Для матча нужно не менее {MIN_PLAYERS} игроков.",
    "GAME_ALREADY_STARTED": "Игра в этой комнате уже началась.",
    "NO_ROOM_CODES": "Свободных кодов комнат не осталось. Попробуйте позднее.",
}


class RoomError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(MESSAGES[code])


def clean_name(name):
    if not isinstance(name, str) or not name.isprintable():
        raise RoomError("INVALID_NAME")
    name = unicodedata.normalize("NFC", name.strip())
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        raise RoomError("INVALID_NAME")
    return name


def clean_code(code):
    if not isinstance(code, str) or not re.fullmatch(
        r"[A-Za-z]{4}", code.strip()
    ):
        raise RoomError("INVALID_CODE")
    return code.strip().upper()


@dataclass
class Player:
    name: str
    sid: str
    is_host: bool = False
    id: str = field(default_factory=lambda: uuid4().hex)
    score: int = 0

    def public(self):
        return {"id": self.id, "name": self.name, "score": self.score}


@dataclass
class Room:
    code: str
    topic: str
    players: dict[str, Player] = field(default_factory=dict)
    max_players: int = MAX_PLAYERS
    status: str = "lobby"
    round: int = 0
    artist_id: str | None = None
    round_id: str | None = None
    artist_queue: list[str] = field(default_factory=list)

    @property
    def host_id(self):
        return next(p.id for p in self.players.values() if p.is_host)

    def public(self):
        state = {
            "code": self.code,
            "hostId": self.host_id,
            "topic": self.topic,
            "maxPlayers": self.max_players,
            "status": self.status,
            "players": [p.public() for p in self.players.values()],
        }
        if self.status == "playing":
            state["round"] = self.round
            state["artistId"] = self.artist_id
        return state


@dataclass(frozen=True)
class Membership:
    player_id: str
    state: dict
    added: bool = True


@dataclass(frozen=True)
class StartResult:
    code: str
    state: dict
    round_started: dict


@dataclass(frozen=True)
class Departure:
    code: str
    state: dict | None
    # At most one of these transitions is produced by a single departure.
    # The round is finished once even when the artist was also the host.
    round_ended: dict | None = None
    round_started: dict | None = None
    game_over: dict | None = None
    host_transferred: bool = False


class RoomStore:
    """Replaceable membership store. Results are detached public snapshots."""

    def __init__(self):
        self._lock = RLock()
        self._rooms: dict[str, Room] = {}
        self._by_sid: dict[str, str] = {}

    def _new_code(self):
        # Random starting point, then bounded probing even under collisions.
        alphabet = string.ascii_uppercase
        space = len(alphabet) ** 4
        start = secrets.randbelow(space)
        for offset in range(space):
            n = (start + offset) % space
            letters = []
            for _ in range(4):
                n, digit = divmod(n, len(alphabet))
                letters.append(alphabet[digit])
            code = "".join(reversed(letters))
            if code not in self._rooms:
                return code
        raise RoomError("NO_ROOM_CODES")

    def _add(self, room, sid, name):
        player = Player(name=name, sid=sid, is_host=not room.players)
        room.players[sid] = player
        self._by_sid[sid] = room.code
        return Membership(player.id, room.public())

    def create(self, sid, name, topic):
        """The caller must validate topic against the active catalog."""
        name = clean_name(name)
        with self._lock:
            if sid in self._by_sid:
                raise RoomError("ALREADY_IN_ROOM")
            code = self._new_code()
            room = Room(code=code, topic=topic)
            self._rooms[code] = room
            return self._add(room, sid, name)

    def join(self, sid, name, code):
        name = clean_name(name)
        code = clean_code(code)
        with self._lock:
            current = self._by_sid.get(sid)
            if current is not None and current != code:
                raise RoomError("ALREADY_IN_ROOM")
            room = self._rooms.get(code)
            if room is None:
                raise RoomError("ROOM_NOT_FOUND")
            if current == code:
                return Membership(room.players[sid].id, room.public(), False)
            if room.status != "lobby":
                raise RoomError("GAME_ALREADY_STARTED")
            if len(room.players) >= room.max_players:
                raise RoomError("ROOM_FULL")
            return self._add(room, sid, name)

    def start(self, sid):
        """Start a match from the lobby; only the room host is allowed to."""
        with self._lock:
            code = self._by_sid.get(sid)
            if code is None:
                raise RoomError("NOT_IN_ROOM")
            room = self._rooms[code]
            if room.status != "lobby":
                raise RoomError("GAME_ALREADY_STARTED")
            if not room.players[sid].is_host:
                raise RoomError("NOT_HOST")
            if len(room.players) < MIN_PLAYERS:
                raise RoomError("TOO_FEW_PLAYERS")
            room.status = "playing"
            room.round = 0
            # The queue holds public player IDs, never connection SIDs.
            room.artist_queue = [p.id for p in room.players.values()]
            started = self._begin_round(room)
            return StartResult(room.code, room.public(), started)

    def _begin_round(self, room):
        room.round += 1
        room.round_id = uuid4().hex
        room.artist_id = room.artist_queue.pop(0)
        return {
            "code": room.code,
            "round": room.round,
            "roundId": room.round_id,
            "artistId": room.artist_id,
        }

    def _finish_round(self, room, reason):
        ended = {
            "code": room.code,
            "round": room.round,
            "roundId": room.round_id,
            "artistId": room.artist_id,
            "reason": reason,
        }
        room.artist_id = None
        room.round_id = None
        return ended

    def _finish_match(self, room):
        over = {
            "code": room.code,
            "players": [p.public() for p in room.players.values()],
        }
        self._reset_to_lobby(room)
        return over

    def _reset_to_lobby(self, room):
        room.status = "lobby"
        room.round = 0
        room.artist_id = None
        room.round_id = None
        room.artist_queue.clear()

    def leave(self, sid):
        """Remove a member and settle host/round/match state in one snapshot.

        Membership removal, host transfer and the round transition are one
        locked operation: leaving an artist who is also the host advances the
        round exactly once and never emits two competing transitions.
        """
        with self._lock:
            code = self._by_sid.pop(sid, None)
            if code is None:
                return None
            room = self._rooms[code]
            departed = room.players.pop(sid)
            if not room.players:
                del self._rooms[code]
                return Departure(code, None)
            host_transferred = False
            if departed.is_host:
                next(iter(room.players.values())).is_host = True
                host_transferred = True

            ended = started = over = None
            if room.status == "playing":
                if room.artist_id == departed.id:
                    ended = self._finish_round(room, "artist_left")
                if len(room.players) < MIN_PLAYERS:
                    if ended is None:
                        ended = self._finish_round(room, "not_enough_players")
                    self._reset_to_lobby(room)
                elif ended is not None:
                    if room.artist_queue:
                        started = self._begin_round(room)
                    else:
                        over = self._finish_match(room)
                elif departed.id in room.artist_queue:
                    # A future artist must not leave an empty drawing slot.
                    room.artist_queue.remove(departed.id)

            return Departure(
                code,
                room.public(),
                round_ended=ended,
                round_started=started,
                game_over=over,
                host_transferred=host_transferred,
            )
