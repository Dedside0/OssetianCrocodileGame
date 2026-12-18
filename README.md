# Осетинский «Крокодил»

Лобби браузерной игры: выберите тему, создайте комнату или войдите по её четырёхбуквенному коду. В комнате может быть до восьми игроков; при выходе хоста роль переходит следующему. Словарь хранится на сервере. Матчи, рисование и угадывание пока не реализованы.

## Локальный запуск

Требуется Python 3 с модулем venv. Проверка выполнялась на Windows с Python 3.15.2. Команды запускайте из корня репозитория.

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe server.py
```

### Linux и macOS

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python server.py
```

- [Игра](http://127.0.0.1:5000/). Для проверки лобби откройте несколько независимых окон или профилей браузера.
- [Диагностика A1](http://127.0.0.1:5000/diagnostics). Откройте её в двух окнах и нажмите «Отправить сигнал»: идентификатор должен обновиться в обоих.
- Для теста с телефона в одной доверенной сети передайте `--host 0.0.0.0` и откройте на телефоне `http://<локальный-IP-компьютера>:5000/`. По умолчанию сервер слушает только 127.0.0.1, отладочный режим отключён. Если сеть блокирует входящие соединения, проверьте настройки сети, не открывая порт в Интернет. Werkzeug не предназначен для публичного хостинга.
- `--port` меняет порт. Остановка сервера: Ctrl+C.

SQLite-файл в `instance/` создаётся автоматически. Начальный набор в `missions/` засеивается повторяемо без удаления существующих записей. Активные комнаты и очереди слов живут в памяти процесса, поэтому исчезают после перезапуска. Используйте один процесс сервера.

## Тесты

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

На Linux/macOS замените путь к Python на `.venv/bin/python`. Для браузерного smoke-теста нужны Node.js и Microsoft Edge (или установленные браузеры Playwright); они не нужны для запуска игры.

```powershell
npm.cmd install --prefix .\output\playwright\runner --no-save --package-lock=false playwright@1.66.1
node tests/browser_smoke.cjs http://127.0.0.1:5000
```

## Модули

- `rooms/`: состояние лобби и членство в комнате; `realtime/rooms.py`: Socket.IO-адаптер.
- `missions/`: SQLite/SQLAlchemy, темы и миссии, независимая выборка по комнатам.
- `templates/game/` и `static/game/`: интерфейс. Клиент Socket.IO 4.8.1 хранится локально в `static/vendor/` вместе с [лицензией MIT](static/vendor/socket.io.LICENSE).
- [События и проверка на хостинге](docs/events.md) · [План](TEAM_PLAN.md).
