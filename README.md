# Осетинский «Крокодил»

На этапе [A1](https://github.com/PlievDavid/OssetianCrocodileGame/issues/1) доступна проверка связи между браузерами. Комнаты и игровые раунды описаны в [плане](TEAM_PLAN.md).

## Локальный запуск

Понадобится Python 3 с модулем venv. Проверено на Python 3.15.2. Выполняйте команды из корня репозитория.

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

1. Откройте [локальную страницу](http://127.0.0.1:5000/) в двух окнах на одном компьютере.
2. Дождитесь подключения и нажмите «Отправить сигнал». В обоих окнах должен появиться один и тот же код.
3. Нажмите кнопку во втором окне. Код должен измениться одновременно в обоих окнах.

Остановка сервера — Ctrl+C. Для повторного запуска достаточно последней команды. Сервер Werkzeug предназначен для локальной разработки.

## Тесты

В PowerShell выполните `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. В Linux и macOS используйте `.venv/bin/python -m unittest discover -s tests -v`.

## Подключение модулей

- `server.py` создаёт Flask и SocketIO. Здесь можно зарегистрировать Flask Blueprint с маршрутами игры.
- `realtime.register_events(socketio)` подключает обработчики. Передавайте экземпляр SocketIO в новые модули через функцию регистрации, чтобы избежать циклических импортов.
- [События и проверка на хостинге](docs/events.md). Клиент Socket.IO 4.8.1 включён в `static/vendor/` из пакета `socket.io-client` вместе с [лицензией MIT](static/vendor/socket.io.LICENSE). Node.js для запуска не нужен.
