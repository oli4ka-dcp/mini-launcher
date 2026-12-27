"""Единая спецификация Discord-сервера MiniLauncher Support.

Используется скриптом сборки сервера `apply_server_layout.py` и ботом `bot.py`,
чтобы названия каналов, ролей и оформление не расходились.
"""
from __future__ import annotations

GUILD_ID = 1586168386671607952
BOT_USER_ID = 1586166343143784623
ADMIN_USER_ID = 758016762355646726
STAFF_ROLE_ID = 1586171425574883533

BOT_ROLE_ID = 1586168535254700144
STAFF_ROLE_NAME = "Поддержка"

COLOR = 0x9BE564
COLOR_OK = 0x57C785
COLOR_ERR = 0xD24B3F
COLOR_MUTED = 0x4B5563

CAT_WELCOME = "Информация"
CAT_COMMUNITY = "Сообщество"
CAT_SUPPORT = "Поддержка"
CAT_STAFF = "Для команды"
CAT_TICKETS = "Обращения"
CAT_ARCHIVE = "Архив"

CH_RULES = "правила"
CH_NEWS = "новости"
CH_GUIDE = "установка"
CH_GENERAL = "чат"
CH_IDEAS = "идеи"
CH_SCREENSHOTS = "скриншоты"
CH_PANEL = "панель-поддержки"
CH_LOGS = "логи"
VOICE_MAIN = "Общий голос"
VOICE_GATEWAY = "Создать комнату"
VOICE_TEMP_PREFIX = "Комната"
VOICE_TEMP_LIMIT = 10
VOICE_TEMP_MAX_NAME = 100

TITLE_NEWS = "MiniLauncher Support"
TITLE_RULES = "Правила"
TITLE_GUIDE = "Установка"
TITLE_GENERAL = "Общий чат"
TITLE_IDEAS = "Идеи"
TITLE_SCREENSHOTS = "Скриншоты"
TITLE_PANEL = "Поддержка"
TITLE_LOGS = "Журнал поддержки"

SITE_URL = "https://oli4ka-dcp.github.io/mini-launcher/"
INSTALLER_URL = "https://oli4ka-dcp.github.io/mini-launcher/downloads/MiniLauncher-Setup.exe"
LAUNCHER_VERSION = "3.13.10"

# Базовые биты прав Discord
P_ADD_REACTIONS = 1 << 6
P_MANAGE_CHANNELS = 1 << 4
P_MANAGE_GUILD = 1 << 5
P_STREAM = 1 << 9
P_VIEW_CHANNEL = 1 << 10
P_SEND_MESSAGES = 1 << 11
P_MANAGE_MESSAGES = 1 << 13
P_EMBED_LINKS = 1 << 14
P_ATTACH_FILES = 1 << 15
P_READ_HISTORY = 1 << 16
P_CONNECT = 1 << 20
P_SPEAK = 1 << 21
P_MOVE_MEMBERS = 1 << 24
P_MANAGE_ROLES = 1 << 28
P_CREATE_PUBLIC_THREADS = 1 << 35
P_CREATE_PRIVATE_THREADS = 1 << 36
P_SEND_MESSAGES_IN_THREADS = 1 << 38
P_PIN_MESSAGES = 1 << 51

THREAD_PERMS = P_CREATE_PUBLIC_THREADS | P_CREATE_PRIVATE_THREADS | P_SEND_MESSAGES_IN_THREADS
READ_ONLY_PERMS = P_VIEW_CHANNEL | P_READ_HISTORY | P_ADD_REACTIONS
COMMUNITY_PERMS = READ_ONLY_PERMS | P_SEND_MESSAGES | P_EMBED_LINKS | P_ATTACH_FILES | THREAD_PERMS
VOICE_PERMS = P_VIEW_CHANNEL | P_CONNECT | P_SPEAK | P_STREAM
STAFF_PERMS = (
    P_VIEW_CHANNEL | P_SEND_MESSAGES | P_MANAGE_MESSAGES | P_EMBED_LINKS
    | P_ATTACH_FILES | P_READ_HISTORY | P_ADD_REACTIONS | P_MANAGE_CHANNELS
)
STAFF_VOICE_PERMS = P_VIEW_CHANNEL | P_CONNECT | P_SPEAK | P_STREAM | P_MOVE_MEMBERS | P_MANAGE_CHANNELS
PRIVATE_DENY = P_VIEW_CHANNEL | P_SEND_MESSAGES | P_READ_HISTORY

REQUIRED_BOT_PERMS = (
    "manage_guild",
    "manage_channels",
    "manage_roles",
    "manage_messages",
    "pin_messages",
    "move_members",
    "view_channel",
    "send_messages",
    "embed_links",
    "attach_files",
    "read_message_history",
)

TICKET_CATEGORIES = [
    ("setup", "Установка и запуск"),
    ("mods", "Моды и каталог"),
    ("custom", "Скины и оформление"),
    ("server", "Серверы и сеть"),
    ("account", "Аккаунт и профиль"),
    ("other", "Другое"),
]
TICKET_CATEGORY_LABELS = {key: label for key, label in TICKET_CATEGORIES}
