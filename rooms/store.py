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
    "NO_ACTIVE_ROUND": "Сейчас нет активного раунда.",
    "NO_WORD": "Для раунда ещё не выбрано слово.",
    "STALE_ROUND": "Ответ относится к завершённому раунду.",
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


def normalize_answer(text):
    """Fold case and whitespace without changing Ossetian letters.

    NFC keeps distinct Cyrillic characters distinct; NFKC or transliteration
    would turn ӕ into ае or into the Latin æ, which must not match.
    """
    if not isinstance(text, str):
        return ""
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


@dataclass(frozen=True)
class WordOption:
    """Server-side mission data; only id and word go to the artist."""

    id: int | str
    word: str
    accepted_answers: tuple[str, ...]

    def public(self):
        return {"id": self.id, "word": self.word}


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
    options: list[WordOption] = field(default_factory=list)
    chosen: WordOption | None = None
    guessed: set[str] = field(default_factory=set)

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
    word_options: dict | None = None
    artist_sid: str | None = None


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
    word_options: dict | None = None
    artist_sid: str | None = None


@dataclass(frozen=True)
class GuessResult:
    code: str
    result: dict
    state: dict | None = None
    round_ended: dict | None = None
    round_started: dict | None = None
    game_over: dict | None = None
    word_options: dict | None = None
    artist_sid: str | None = None


class RoomStore:
    """Replaceable membership store. Results are detached public snapshots."""

    def __init__(self, draw_options=None):
        self._lock = RLock()
        self._rooms: dict[str, Room] = {}
        self._by_sid: dict[str, str] = {}
        # Server callback returning missions for a room/topic. Optional so
        # membership tests can run without the vocabulary module.
        self._draw_options = draw_options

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
            for player in room.players.values():
                player.score = 0
            room.status = "playing"
            room.round = 0
            # The queue holds public player IDs, never connection SIDs.
            room.artist_queue = [p.id for p in room.players.values()]
            started = self._begin_round(room)
            options, artist_sid = self._options(room)
            return StartResult(
                room.code, room.public(), started, options, artist_sid
            )

    @staticmethod
    def _artist(room):
        return next(p for p in room.players.values() if p.id == room.artist_id)

    def _options(self, room):
        """Artist-only options; never put them in a room-wide snapshot."""
        artist = next(
            (p for p in room.players.values() if p.id == room.artist_id), None
        )
        if artist is None or not room.options:
            return None, None
        payload = {
            "code": room.code,
            "round": room.round,
            "roundId": room.round_id,
            "options": [option.public() for option in room.options],
            "chosenId": room.chosen.id if room.chosen else None,
        }
        return payload, artist.sid

    def _begin_round(self, room):
        room.round += 1
        room.round_id = uuid4().hex
        room.artist_id = room.artist_queue.pop(0)
        room.guessed.clear()
        room.options = []
        room.chosen = None
        if self._draw_options is not None:
            try:
                offered = list(self._draw_options(room.code, room.topic))
            except (KeyError, ValueError):
                offered = []
            room.options = [
                WordOption(item.id, item.word, tuple(item.accepted_answers))
                for item in offered
            ]
            room.chosen = room.options[0] if room.options else None
        return {
            "code": room.code,
            "round": room.round,
            "roundId": room.round_id,
            "artistId": room.artist_id,
        }

    def _finish_round(self, room, reason):
        answers = ()
        if room.chosen is not None:
            answers = tuple(dict.fromkeys(
                [room.chosen.word, *room.chosen.accepted_answers]
            ))
        ended = {
            "code": room.code,
            "round": room.round,
            "roundId": room.round_id,
            "artistId": room.artist_id,
            "reason": reason,
            # The answer is revealed only now, after the round is over.
            "word": room.chosen.word if room.chosen else None,
            "answers": list(answers),
        }
        room.artist_id = None
        room.round_id = None
        room.chosen = None
        room.options = []
        room.guessed.clear()
        return ended

    def _finish_match(self, room):
        players = [p.public() for p in room.players.values()]
        best = max((p.score for p in room.players.values()), default=0)
        over = {
            "code": room.code,
            "players": players,
            # Equal top scores mean several winners (a draw).
            "winners": [p for p in players if p["score"] == best],
        }
        self._reset_to_lobby(room)
        return over

    def _reset_to_lobby(self, room):
        room.status = "lobby"
        room.round = 0
        room.artist_id = None
        room.round_id = None
        room.artist_queue.clear()
        room.options = []
        room.chosen = None
        room.guessed.clear()

    def _advance_after_round(self, room, reason):
        """Settle a finished round once and decide what comes next."""
        ended = self._finish_round(room, reason)
        if len(room.players) < MIN_PLAYERS:
            self._reset_to_lobby(room)
            return ended, None, None
        if room.artist_queue:
            return ended, self._begin_round(room), None
        return ended, None, self._finish_match(room)

    @staticmethod
    def _all_guessed(room):
        return all(
            p.id in room.guessed
            for p in room.players.values()
            if p.id != room.artist_id
        )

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
            options = artist_sid = None
            if room.status == "playing":
                # Prune first: finishing this round may immediately pop the next artist.
                if departed.id in room.artist_queue:
                    room.artist_queue.remove(departed.id)
                if room.artist_id == departed.id:
                    ended, started, over = self._advance_after_round(
                        room, "artist_left"
                    )
                elif len(room.players) < MIN_PLAYERS:
                    ended, started, over = self._advance_after_round(
                        room, "not_enough_players"
                    )
                elif room.chosen is not None and self._all_guessed(room):
                    ended, started, over = self._advance_after_round(
                        room, "all_guessed"
                    )
                if started is not None:
                    options, artist_sid = self._options(room)

            return Departure(
                code,
                room.public(),
                round_ended=ended,
                round_started=started,
                game_over=over,
                host_transferred=host_transferred,
                word_options=options,
                artist_sid=artist_sid,
            )

    def guess(self, sid, data):
        """Validate one answer and award at most one point to guesser+artist."""
        data = data if isinstance(data, dict) else {}
        with self._lock:
            code = self._by_sid.get(sid)
            if code is None:
                raise RoomError("NOT_IN_ROOM")
            room = self._rooms[code]
            if room.status != "playing":
                raise RoomError("NO_ACTIVE_ROUND")
            if room.chosen is None:
                raise RoomError("NO_WORD")
            provided_round = data.get("roundId")
            if provided_round is not None and provided_round != room.round_id:
                raise RoomError("STALE_ROUND")

            result = {"ok": True, "correct": False, "points": 0}
            player = room.players[sid]
            if player.id == room.artist_id:
                result["reason"] = "artist"
                return GuessResult(code, result)
            if player.id in room.guessed:
                result["reason"] = "already_guessed"
                return GuessResult(code, result)

            expected = {
                normalize_answer(value)
                for value in (room.chosen.word, *room.chosen.accepted_answers)
            }
            given = normalize_answer(data.get("answer", data.get("text")))
            if not given or given not in expected:
                result["reason"] = "wrong"
                return GuessResult(code, result)

            player.score += 1
            self._artist(room).score += 1
            room.guessed.add(player.id)
            result.update({"correct": True, "points": 1})

            ended = started = over = None
            options = artist_sid = None
            if self._all_guessed(room):
                ended, started, over = self._advance_after_round(
                    room, "all_guessed"
                )
                if started is not None:
                    options, artist_sid = self._options(room)
            return GuessResult(
                code,
                result,
                room.public(),
                round_ended=ended,
                round_started=started,
                game_over=over,
                word_options=options,
                artist_sid=artist_sid,
            )
