// Dynamic interface strings. A new locale may supply the same keys;
// the static menu and rules are rendered by templates/game/index.html.
window.CROC_MESSAGES = Object.freeze({
  connecting: "Подключение…",
  online: "На связи",
  busy: {create_room:"Создаём комнату…", join_room:"Входим в комнату…", leave_room:"Выходим из комнаты…"},
  offline: "Нет связи",
  connectionError: "Не удаётся подключиться к серверу. Проверяем связь…",
  disconnected: "Связь прервалась. После подключения войди в комнату снова.",
  noClient: "Не удалось загрузить клиент связи. Обнови страницу.",
  offlineAction: "Дождись подключения к серверу.",
  invalidName: "Введи имя длиной от 1 до 32 символов.",
  invalidCode: "Введите ровно четыре латинские буквы.",
  loading: "Загружаем темы…",
  empty: "Пока нет доступных тем.",
  topicsError: "Темы не загрузились. Попробуй ещё раз.",
  timeout: "Сервер не подтвердил действие. Переподключаемся; попробуй ещё раз.",
  failure: "Действие не выполнено. Попробуй ещё раз.",
  you: "ты",
  host: "Хост",
  theme: "Тема: ",
  fewer: "Ждём игроков: для матча нужно хотя бы трое.",
  ready: "Компания в сборе. Запуск матчей появится в следующей версии.",
  notReady: "Раунды пока недоступны.",
  copied: "Код скопирован.",
  copyManually: "Не удалось скопировать. Код можно выделить вручную: ",
  errors: {
    ROOM_NOT_FOUND: "Комната с таким кодом не найдена.",
    ROOM_FULL: "Все места в комнате заняты.",
    INVALID_NAME: "Проверь имя игрока.",
    INVALID_CODE: "Проверь четырёхбуквенный код.",
    INVALID_TOPIC: "Эта тема недоступна.",
    ALREADY_IN_ROOM: "Сначала выйди из текущей комнаты.",
    GAME_ALREADY_STARTED: "Игра в этой комнате уже началась."
  }
});
