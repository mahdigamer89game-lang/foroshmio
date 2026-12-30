import asyncio, os, re, ast, operator, time, io, json, random
from datetime import datetime, timedelta, timezone
import aiohttp
import asyncpg
from aiohttp import web
from cryptography.fernet import Fernet
from telethon import TelegramClient, events, Button
from telethon.sessions import StringSession
from telethon.errors import (
    SessionPasswordNeededError, PhoneCodeInvalidError, PhoneNumberInvalidError,
    UserNotParticipantError, MessageNotModifiedError
)
from telethon.tl.functions.account import UpdateProfileRequest
from telethon.tl.functions.updates import GetStateRequest
from telethon.tl.functions.channels import GetParticipantRequest
from telethon.tl.functions.messages import ExportChatInviteRequest
from telethon.tl.types import InputChannel, InputPeerChannel, Channel
from gtts import gTTS
import imageio_ffmpeg
import tempfile

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))
AI_API_KEY = os.environ.get("AI_API_KEY", "")
AI_MODEL = os.environ.get("AI_MODEL", "gemini-1.5-flash")
fernet = Fernet(os.environ["ENCRYPTION_KEY"].encode())

DEFAULT_MIN = {
    "karkhone": 15,
    "miner": 15,
    "miow": 5,
    "mahi": 15,
    "pishi": 15,
    "roulette": 15,
    "yakhchal": 15,
}
MIN_MINUTES = 1
MAX_MINUTES = 1440
MIN_TABCHI_INTERVAL = 30
AI_HISTORY_SEND = 20
AI_HISTORY_KEEP = 60
SEC_CACHE_LIMIT = 3000
STREET_CLICKS = 7
MENSHI_COOLDOWN = 600
DEFAULT_MENSHI_TEXT = "الان در دسترس نیستم، به زودی جواب می‌دم."
TEHRAN = timezone(timedelta(hours=3, minutes=30))
CANCEL_CHARS = ("❌", "✖", "✗", "×")
ROULETTE_MARK = ("🔄", "🔁")
STAR_POS = -1
COINS = ["USDT", "TON", "BTC", "ETH", "SOL"]
MAHI_OPTIONS = {
    "yakhchal": "بندازش تو یخچال",
    "forosh": "فروش ماهی",
    "pishi": "بده پیشی بخوره",
}

FRIEND_DEFAULT_TEXTS = [
    "قربونت برم ❤️",
    "فدای تو بشم 😍",
    "عشقی تو 🥰",
    "دوستت دارم 💖",
    "تو بهترینی 🌹",
]
ENEMY_DEFAULT_TEXTS = []
REL_FRIEND = "friend"
REL_ENEMY = "enemy"

JOBS = {
    "karkhone": ("کارخونه میویی", [
        ["انبار", "STAR", "فروش"],
        ["تولید", "تولیدی تکنولوژی پیشرفته", "?STAR", "?100%", "شروع"],
    ]),
    "miner": ("ماینر میویی", [
        ["بازار ارز", "COIN", "100%", "CONFIRM"],
        ["تبدیل توکن", "COIN", "100%", "CONFIRM"],
    ]),
    "mahi": ("ماهی", [
        ["MAHI"],
    ]),
    "pishi": ("پیشی", [
        ["برداشت میو پوینت ها"],
    ]),
}

FEATURES = {
    "karkhone": ("karkhone_on", "karkhone_gap"),
    "miner": ("miner_on", "miner_gap"),
    "miow": ("miow_on", "miow_gap"),
    "mahi": ("mahi_on", "mahi_gap"),
    "pishi": ("pishi_on", "pishi_gap"),
    "pishi_street": ("pishi_street_on", "pishi_street_gap"),
    "roulette": ("roulette_on", "roulette_gap"),
    "yakhchal": ("yakhchal_on", "yakhchal_gap"),
    "riazi": ("riazi_on", None),
    "saat": ("saat_on", None),
    "ping": ("ping_on", None),
    "translate": ("translate_on", None),
    "ai": ("ai_on", None),
    "voice": ("voice_on", None),
    "security": ("security_on", None),
}
LABELS = {
    "karkhone": "کارخونه", "miner": "ماینر", "miow": "میو",
    "mahi": "ماهی", "pishi": "پیشی", "pishi_street": "پیشی خیابونی",
    "roulette": "رولت", "yakhchal": "یخچال",
    "riazi": "ریاضی", "saat": "ساعت پروفایل", "ping": "پینگ",
    "translate": "ترجمه", "ai": "هوش", "voice": "متن به ویس",
    "security": "امنیت چت",
}
SET_NAMES = {
    "کارخونه": "karkhone", "ماینر": "miner", "میو": "miow",
    "ماهی": "mahi", "پیشی": "pishi", "پیشی خیابونی": "pishi_street",
    "رولت": "roulette", "یخچال": "yakhchal",
}
DESC = {
    "karkhone": "برای فعال‌سازی: توی گپ مورد نظر بنویس «تنظیم کارخونه» و بعد این دکمه رو روشن کن.",
    "miner": "برای فعال‌سازی: توی گپ مورد نظر بنویس «تنظیم ماینر» و بعد این دکمه رو روشن کن.",
    "miow": "برای فعال‌سازی: توی گپ مورد نظر بنویس «تنظیم میو» و بعد این دکمه رو روشن کن.",
    "mahi": "برای فعال‌سازی: توی گپ مورد نظر بنویس «تنظیم ماهی»، کار مورد نظر رو انتخاب کن و بعد این دکمه رو روشن کن.",
    "pishi": "برای فعال‌سازی: توی گپ مورد نظر بنویس «تنظیم پیشی» و بعد این دکمه رو روشن کن.",
    "pishi_street": "برای فعال‌سازی: توی گپ مورد نظر بنویس «تنظیم پیشی خیابونی» و بعد این دکمه رو روشن کن.",
    "roulette": "برای فعال‌سازی: توی گپ مورد نظر بنویس «تنظیم رولت» و بعد این دکمه رو روشن کن.",
    "yakhchal": "برای فعال‌سازی: توی گپ مورد نظر بنویس «تنظیم یخچال» و بعد این دکمه رو روشن کن.",
    "tabchi": "برای فعال‌سازی: متن جدید بساز، بعد توی گپ مورد نظر دستور «تبچی متن N ثانیه» رو بزن.",
    "riazi": "برای فعال‌سازی: این دکمه رو روشن کن و بعد هر عبارت ریاضی رو توی هر چتی بفرست.",
    "saat": "برای فعال‌سازی: این دکمه رو روشن کن.",
    "ping": "برای فعال‌سازی: این دکمه رو روشن کن و بعد توی هر چتی «پینگ» بفرست.",
    "translate": "برای فعال‌سازی: این دکمه رو روشن کن و بعد روی پیام مورد نظر ریپلای کن و بنویس «ترجمه».",
    "ai": "برای فعال‌سازی: این دکمه رو روشن کن و بعد توی هر چتی بنویس «هوش» و سوالت.",
    "voice": (
        "🔊 متن به ویس\n\n"
        "برای استفاده:\n"
        "۱. این دکمه رو روشن کن.\n"
        "۲. روی پیامی که می‌خوای به ویس تبدیل بشه ریپلای کن.\n"
        "۳. بنویس: «متن به ویس»\n"
        "ربات متن اون پیام رو به پیام صوتی تبدیل می‌کنه و می‌فرسته.\n\n"
        "⚠️ متن‌های خیلی طولانی ممکنه کندتر تبدیل بشن."
    ),
    "security": "برای فعال‌سازی: این دکمه رو روشن کن.",
}

bot = TelegramClient(StringSession(), API_ID, API_HASH)
db = None
clients = {}
login_state = {}
waiting_tabchi_text = set()
waiting_menshi = set()
support_wait = set()
admin_reply_wait = {}
waiting_admin = {}
waiting_interval = {}
waiting_rel_text = {}
running = {}
locks = {}
SEC_CACHE = {}
MENSHI_LAST = {}


def main_menu(uid=None):
    rows = [
        [Button.inline("🔑 فعال‌سازی سلف", b"activate_menu")],
        [Button.inline("🏭 کارخونه", b"karkhone"), Button.inline("⛏️ ماینر", b"miner")],
        [Button.inline("🐱 میو", b"miow"), Button.inline("📢 تبچی", b"tabchi")],
        [Button.inline("🐟 ماهی", b"mahi"), Button.inline("🐈 پیشی", b"pishi")],
        [Button.inline("🐾 پیشی خیابونی", b"pishi_street"), Button.inline("🎰 رولت میو", b"roulette")],
        [Button.inline("🧊 یخچال", b"yakhchal"), Button.inline("🧮 ریاضی", b"riazi")],
        [Button.inline("⏰ ساعت پروفایل", b"saat"), Button.inline("🏓 پینگ", b"ping")],
        [Button.inline("🌐 ترجمه", b"translate"), Button.inline("🤖 هوش", b"ai")],
        [Button.inline("🔊 متن به ویس", b"voice")],
        [Button.inline("👥 دوست / دشمن", b"rel_menu")],
        [Button.inline("🤖 منشی خودکار", b"menshi"), Button.inline("🛡 امنیت چت", b"security")],
        [Button.inline("🆘 پشتیبانی", b"support")],
    ]
    if uid is not None and uid == ADMIN_ID:
        rows.append([Button.inline("👑 پنل ادمین", b"admin")])
    return rows


def interval_sec(acc, name):
    val = acc[f"{name}_min"] if acc is not None else None
    return int(val or DEFAULT_MIN[name]) * 60


async def init_db():
    global db
    db = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            tg_id BIGINT PRIMARY KEY,
            session_enc TEXT NOT NULL,
            gap_id BIGINT,
            karkhone_on BOOLEAN NOT NULL DEFAULT FALSE,
            miner_on BOOLEAN NOT NULL DEFAULT FALSE
        )
    """)
    for col in ("miow_on BOOLEAN NOT NULL DEFAULT FALSE",
                "karkhone_gap BIGINT", "miner_gap BIGINT", "miow_gap BIGINT",
                "mahi_on BOOLEAN NOT NULL DEFAULT FALSE", "mahi_gap BIGINT",
                "mahi_mode TEXT NOT NULL DEFAULT 'pishi'",
                "pishi_on BOOLEAN NOT NULL DEFAULT FALSE", "pishi_gap BIGINT",
                "pishi_street_on BOOLEAN NOT NULL DEFAULT FALSE", "pishi_street_gap BIGINT",
                "security_on BOOLEAN NOT NULL DEFAULT FALSE",
                "roulette_on BOOLEAN NOT NULL DEFAULT FALSE", "roulette_gap BIGINT",
                "yakhchal_on BOOLEAN NOT NULL DEFAULT FALSE", "yakhchal_gap BIGINT",
                "riazi_on BOOLEAN NOT NULL DEFAULT FALSE",
                "saat_on BOOLEAN NOT NULL DEFAULT FALSE", "saat_base TEXT",
                "ping_on BOOLEAN NOT NULL DEFAULT FALSE",
                "translate_on BOOLEAN NOT NULL DEFAULT FALSE",
                "ai_on BOOLEAN NOT NULL DEFAULT FALSE",
                "voice_on BOOLEAN NOT NULL DEFAULT FALSE",
                "menshi_on BOOLEAN NOT NULL DEFAULT FALSE",
                "menshi_text TEXT",
                "seen_on BOOLEAN NOT NULL DEFAULT FALSE",
                "miner_coin TEXT NOT NULL DEFAULT 'USDT'",
                "phone TEXT",
                "username TEXT",
                "karkhone_min INT", "miner_min INT", "miow_min INT",
                "mahi_min INT", "pishi_min INT", "roulette_min INT", "yakhchal_min INT"):
        await db.execute(f"ALTER TABLE accounts ADD COLUMN IF NOT EXISTS {col}")
    await db.execute("""
        CREATE TABLE IF NOT EXISTS tabchi_texts (
            tg_id BIGINT NOT NULL,
            idx INT NOT NULL,
            text TEXT NOT NULL,
            chat_id BIGINT,
            interval_sec INT,
            active BOOLEAN NOT NULL DEFAULT FALSE,
            PRIMARY KEY (tg_id, idx)
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS ai_history (
            id SERIAL PRIMARY KEY,
            tg_id BIGINT NOT NULL,
            role TEXT NOT NULL,
            text TEXT NOT NULL,
            created TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS support_tickets (
            id SERIAL PRIMARY KEY,
            tg_id BIGINT NOT NULL,
            username TEXT,
            text TEXT NOT NULL,
            answered BOOLEAN NOT NULL DEFAULT FALSE,
            created TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS forced_channels (
            ch_id BIGINT PRIMARY KEY,
            access_hash BIGINT NOT NULL,
            title TEXT,
            username TEXT,
            invite TEXT
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            tg_id BIGINT PRIMARY KEY,
            username TEXT,
            first_seen TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS blocked_users (
            tg_id BIGINT PRIMARY KEY
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS relation_texts (
            id SERIAL PRIMARY KEY,
            rel TEXT NOT NULL,
            owner_id BIGINT,
            text TEXT NOT NULL,
            created TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS relations (
            owner_id BIGINT NOT NULL,
            target_id BIGINT NOT NULL,
            rel TEXT NOT NULL,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            PRIMARY KEY (owner_id, target_id)
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS relation_pack_state (
            owner_id BIGINT NOT NULL,
            rel TEXT NOT NULL,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            PRIMARY KEY (owner_id, rel)
        )
    """)
    row = await db.fetchval("SELECT COUNT(*) FROM relation_texts WHERE rel=$1 AND owner_id IS NULL", REL_FRIEND)
    if not row:
        for t in FRIEND_DEFAULT_TEXTS:
            await db.execute("INSERT INTO relation_texts (rel, owner_id, text) VALUES ($1, NULL, $2)", REL_FRIEND, t)


async def get_account(uid):
    return await db.fetchrow("SELECT * FROM accounts WHERE tg_id=$1", uid)


async def save_session(uid, session_str, phone=None):
    enc = fernet.encrypt(session_str.encode()).decode()
    await db.execute("""
        INSERT INTO accounts (tg_id, session_enc, phone) VALUES ($1, $2, $3)
        ON CONFLICT (tg_id) DO UPDATE
        SET session_enc = EXCLUDED.session_enc,
            phone = COALESCE(EXCLUDED.phone, accounts.phone)
    """, uid, enc, phone)


async def save_profile(uid, phone, username):
    await db.execute("""
        UPDATE accounts
        SET phone = COALESCE($2, phone), username = $3
        WHERE tg_id = $1
    """, uid, phone, username)


async def refresh_profile(uid, client):
    try:
        me = await client.get_me()
        phone = ("+" + me.phone) if me and me.phone else None
        username = me.username if me else None
        await save_profile(uid, phone, username)
        return phone, username
    except Exception:
        return None, None


async def fetch_profile_from_session(uid, session_enc):
    client = TelegramClient(StringSession(decrypt(session_enc)), API_ID, API_HASH)
    try:
        await asyncio.wait_for(client.connect(), timeout=15)
        if not await client.is_user_authorized():
            return None, None, "سشن منقضی شده، اکانت باید دوباره فعال بشه"
        me = await client.get_me()
        phone = ("+" + me.phone) if me and me.phone else None
        username = me.username if me else None
        await save_profile(uid, phone, username)
        if not phone:
            return None, username, "تلگرام شماره‌ی این اکانت رو برنگردوند"
        return phone, username, None
    except Exception as e:
        return None, None, f"اتصال ناموفق: {str(e)[:80]}"
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def update_field(uid, field, value):
    await db.execute(f"UPDATE accounts SET {field}=$2 WHERE tg_id=$1", uid, value)


async def delete_account(uid):
    await db.execute("DELETE FROM accounts WHERE tg_id=$1", uid)
    await db.execute("DELETE FROM tabchi_texts WHERE tg_id=$1", uid)
    await db.execute("DELETE FROM ai_history WHERE tg_id=$1", uid)
    await db.execute("DELETE FROM relations WHERE owner_id=$1", uid)
    await db.execute("DELETE FROM relation_texts WHERE owner_id=$1", uid)
    await db.execute("DELETE FROM relation_pack_state WHERE owner_id=$1", uid)


async def get_tabchi(uid, idx):
    return await db.fetchrow("SELECT * FROM tabchi_texts WHERE tg_id=$1 AND idx=$2", uid, idx)


async def list_tabchi(uid):
    return await db.fetch("SELECT * FROM tabchi_texts WHERE tg_id=$1 ORDER BY idx", uid)


async def add_tabchi(uid, text):
    row = await db.fetchrow(
        "SELECT COALESCE(MAX(idx), 0) + 1 AS n FROM tabchi_texts WHERE tg_id=$1", uid)
    idx = row["n"]
    await db.execute("INSERT INTO tabchi_texts (tg_id, idx, text) VALUES ($1, $2, $3)", uid, idx, text)
    return idx


async def set_tabchi(uid, idx, **fields):
    sets = ", ".join(f"{k}=${i}" for i, k in enumerate(fields, start=3))
    await db.execute(f"UPDATE tabchi_texts SET {sets} WHERE tg_id=$1 AND idx=$2",
                     uid, idx, *fields.values())


async def delete_tabchi(uid, idx):
    await db.execute("DELETE FROM tabchi_texts WHERE tg_id=$1 AND idx=$2", uid, idx)


async def rel_pack_enabled(uid, rel):
    val = await db.fetchval("SELECT enabled FROM relation_pack_state WHERE owner_id=$1 AND rel=$2", uid, rel)
    return True if val is None else bool(val)


async def set_rel_pack_enabled(uid, rel, on):
    await db.execute("""
        INSERT INTO relation_pack_state (owner_id, rel, enabled) VALUES ($1, $2, $3)
        ON CONFLICT (owner_id, rel) DO UPDATE SET enabled = EXCLUDED.enabled
    """, uid, rel, on)


async def add_rel_text(uid, rel, text):
    owner = None if uid == ADMIN_ID else uid
    await db.execute("INSERT INTO relation_texts (rel, owner_id, text) VALUES ($1, $2, $3)", rel, owner, text)


async def list_rel_texts(uid, rel):
    return await db.fetch(
        "SELECT * FROM relation_texts WHERE rel=$1 AND (owner_id IS NULL OR owner_id=$2) ORDER BY id",
        rel, uid)


async def delete_rel_text(uid, rel, text_id):
    row = await db.fetchrow("SELECT * FROM relation_texts WHERE id=$1 AND rel=$2", text_id, rel)
    if not row:
        return False
    if row["owner_id"] is None:
        return uid == ADMIN_ID
    return row["owner_id"] == uid


async def pick_rel_text(uid, rel):
    rows = await list_rel_texts(uid, rel)
    if not rows:
        return None
    return random.choice(rows)["text"]


async def set_relation(owner_id, target_id, rel):
    await db.execute("""
        INSERT INTO relations (owner_id, target_id, rel, enabled) VALUES ($1, $2, $3, TRUE)
        ON CONFLICT (owner_id, target_id) DO UPDATE SET rel = EXCLUDED.rel, enabled = TRUE
    """, owner_id, target_id, rel)


async def get_relation(owner_id, target_id):
    return await db.fetchrow("SELECT * FROM relations WHERE owner_id=$1 AND target_id=$2", owner_id, target_id)


async def list_relations(owner_id, rel):
    return await db.fetch("SELECT * FROM relations WHERE owner_id=$1 AND rel=$2 ORDER BY target_id", owner_id, rel)


async def touch_user(uid, username):
    await db.execute("""
        INSERT INTO users (tg_id, username) VALUES ($1, $2)
        ON CONFLICT (tg_id) DO UPDATE SET username = EXCLUDED.username
    """, uid, username)


async def is_blocked(uid):
    return bool(await db.fetchval("SELECT 1 FROM blocked_users WHERE tg_id=$1", uid))


async def block_user(uid):
    await db.execute("INSERT INTO blocked_users (tg_id) VALUES ($1) ON CONFLICT DO NOTHING", uid)
    for key in [k for k in running if k[0] == uid]:
        kill(key)
    client = clients.pop(uid, None)
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass


async def unblock_user(uid):
    await db.execute("DELETE FROM blocked_users WHERE tg_id=$1", uid)


async def get_forced_channels():
    return await db.fetch("SELECT * FROM forced_channels ORDER BY ch_id")


async def get_missing_channels(uid, sender):
    if uid == ADMIN_ID:
        return []
    rows = await get_forced_channels()
    if not rows:
        return []
    try:
        inp = await bot.get_input_entity(sender)
    except Exception:
        inp = None
    missing = []
    for r in rows:
        try:
            if inp is None:
                raise RuntimeError("no entity")
            await bot(GetParticipantRequest(
                channel=InputChannel(r["ch_id"], r["access_hash"]),
                participant=inp,
            ))
        except UserNotParticipantError:
            missing.append(r)
        except Exception:
            missing.append(r)
    return missing


def channel_label(r):
    return f"@{r['username']}" if r["username"] else f"-100{r['ch_id']}"


def join_text(missing):
    names = "\n".join(f"• {channel_label(r)}" for r in missing)
    return (f"هنوز در این کانال عضو نیستی:\n{names}\n\n"
            "بعد از عضو شدن، روی «🔄 تلاش مجدد» بزن.")


def join_buttons(missing):
    rows = []
    for r in missing:
        url = f"https://t.me/{r['username']}" if r["username"] else r["invite"]
        label = f"📢 {channel_label(r)}"
        rows.append([Button.url(label, url)] if url else [Button.inline(label, b"noop")])
    rows.append([Button.inline("🔄 تلاش مجدد", b"recheck")])
    return rows


async def fsub_menu(reply):
    rows = await get_forced_channels()
    buttons = []
    for r in rows:
        buttons.append([Button.inline(f"🗑 {channel_label(r)}", f"fsub_del:{r['ch_id']}".encode())])
    buttons.append([Button.inline("➕ افزودن کانال", b"fsub_add")])
    buttons.append([Button.inline("🔙 بازگشت", b"admin")])
    if rows:
        text = ("🔒 عضویت اجباری\nکسانی که ربات رو استارت می‌کنن باید توی این کانال‌ها عضو باشن.\n"
                "برای حذف، روی کانال مورد نظر بزن.\n"
                "یادت باشه ربات باید توی هر کانال ادمین باشه.")
    else:
        text = "🔒 عضویت اجباری\nهنوز کانالی اضافه نشده."
    await reply(text, buttons=buttons)


async def make_stats():
    on_cols = [v[0] for v in FEATURES.values()]
    sums = ", ".join(f"SUM(CASE WHEN {c} THEN 1 ELSE 0 END) AS {c}" for c in on_cols)
    row = await db.fetchrow(f"SELECT COUNT(*) AS total, {sums} FROM accounts")
    users = await db.fetchval("SELECT COUNT(*) FROM users")
    blocked = await db.fetchval("SELECT COUNT(*) FROM blocked_users")
    t_all = await db.fetchval("SELECT COUNT(*) FROM support_tickets")
    t_open = await db.fetchval("SELECT COUNT(*) FROM support_tickets WHERE NOT answered")
    chans = await db.fetchval("SELECT COUNT(*) FROM forced_channels")
    lines = [
        "📊 آمار ربات",
        f"👤 کاربران ربات: {users}",
        f"🔑 سلف‌های فعال: {row['total']}",
        f"🚫 مسدود: {blocked}",
        f"📩 تیکت پشتیبانی: {t_all} (بی‌پاسخ: {t_open})",
        f"🔒 کانال‌های اجباری: {chans}",
        "",
        "تعداد سلف‌هایی که هر بخش رو روشن دارن:",
    ]
    for name, (on, _) in FEATURES.items():
        lines.append(f"• {LABELS[name]}: {row[on] or 0}")
    return "\n".join(lines)


async def make_backup():
    tables = ["accounts", "tabchi_texts", "ai_history", "support_tickets",
              "forced_channels", "users", "blocked_users",
              "relation_texts", "relations", "relation_pack_state"]
    data = {}
    for t in tables:
        rows = await db.fetch(f"SELECT * FROM {t}")
        data[t] = [dict(r) for r in rows]
    raw = json.dumps(data, ensure_ascii=False, default=str, indent=1).encode()
    bio = io.BytesIO(raw)
    bio.name = f"backup_{datetime.now(TEHRAN):%Y%m%d_%H%M}.json"
    return bio


async def do_broadcast(text, reply):
    rows = await db.fetch("SELECT tg_id FROM users")
    ok = fail = 0
    for r in rows:
        if await is_blocked(r["tg_id"]):
            continue
        try:
            await bot.send_message(r["tg_id"], text, parse_mode=None)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await reply(f"✅ ارسال شد: {ok}\n❌ ناموفق: {fail}")


async def get_ai_history(uid):
    rows = await db.fetch(
        "SELECT role, text FROM ai_history WHERE tg_id=$1 ORDER BY id DESC LIMIT $2",
        uid, AI_HISTORY_SEND)
    return [{"role": r["role"], "parts": [{"text": r["text"]}]} for r in reversed(rows)]


async def add_ai_history(uid, role, text):
    await db.execute("INSERT INTO ai_history (tg_id, role, text) VALUES ($1, $2, $3)", uid, role, text)
    await db.execute("""
        DELETE FROM ai_history WHERE tg_id=$1 AND id NOT IN (
            SELECT id FROM ai_history WHERE tg_id=$1 ORDER BY id DESC LIMIT $2
        )
    """, uid, AI_HISTORY_KEEP)


async def add_ticket(uid, username, text):
    row = await db.fetchrow(
        "INSERT INTO support_tickets (tg_id, username, text) VALUES ($1, $2, $3) RETURNING id",
        uid, username, text)
    return row["id"]


async def get_ticket(tid):
    return await db.fetchrow("SELECT * FROM support_tickets WHERE id=$1", tid)


async def mark_ticket_answered(tid):
    await db.execute("UPDATE support_tickets SET answered=TRUE WHERE id=$1", tid)


def decrypt(s):
    return fernet.decrypt(s.encode()).decode()


ALLOWED_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
}
ALLOWED_UN = {ast.USub: operator.neg, ast.UAdd: operator.pos}
MATH_RE = re.compile(r"^[\d\s\.\+\-\*/×÷\^%\(\)]+$")


def _eval_node(node):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
            and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in ALLOWED_BIN:
        a = _eval_node(node.left)
        b = _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 1000:
            raise ValueError("توان خیلی بزرگه")
        return ALLOWED_BIN[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in ALLOWED_UN:
        return ALLOWED_UN[type(node.op)](_eval_node(node.operand))
    raise ValueError("عبارت نامعتبر")


def _fmt(x):
    if isinstance(x, float):
        if x.is_integer():
            return str(int(x))
        return f"{x:.10f}".rstrip("0").rstrip(".")
    return str(x)


def safe_math(text):
    t = text.strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    if len(t) > 80 or not MATH_RE.match(t):
        return None
    expr = t.replace("×", "*").replace("÷", "/").replace("^", "**")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None
    if not any(isinstance(n, ast.BinOp) for n in ast.walk(tree)):
        return None
    try:
        val = _eval_node(tree.body)
    except Exception:
        return None
    if isinstance(val, complex):
        return None
    return _fmt(val)


async def measure_ping(client):
    t0 = time.perf_counter()
    await client(GetStateRequest())
    return int((time.perf_counter() - t0) * 1000)


async def translate_to_fa(text):
    errors = []
    timeout = aiohttp.ClientTimeout(total=20)

    if AI_API_KEY:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{AI_MODEL}:generateContent"
            body = {
                "systemInstruction": {
                    "parts": [{"text": "فقط ترجمه‌ی متن به فارسی رو برگردون. هیچ توضیح اضافه‌ای ننویس."}]
                },
                "contents": [{"role": "user", "parts": [{"text": text[:3000]}]}],
            }
            headers = {"x-goog-api-key": AI_API_KEY, "Content-Type": "application/json"}
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.post(url, headers=headers, json=body) as r:
                    status = r.status
                    data = await r.json(content_type=None)
            if status != 200:
                raise RuntimeError(f"status {status}")
            cand = ((data or {}).get("candidates") or [{}])[0]
            out = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", [])).strip()
            if out:
                return out[:4000]
            raise RuntimeError("جواب خالی")
        except Exception as e:
            errors.append(f"gemini: {str(e)[:80]}")
    else:
        errors.append("gemini: کلید تنظیم نشده")

    try:
        params = {"client": "gtx", "sl": "auto", "tl": "fa", "dt": "t", "q": text}
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.get("https://translate.googleapis.com/translate_a/single", params=params) as r:
                if r.status != 200:
                    raise RuntimeError(f"status {r.status}")
                data = await r.json(content_type=None)
        out = "".join(part[0] for part in data[0] if part and part[0])
        if out.strip():
            return out[:4000]
        raise RuntimeError("جواب خالی")
    except Exception as e:
        errors.append(f"google: {str(e)[:80]}")

    try:
        params = {"q": text[:450], "langpair": "en|fa"}
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.get("https://api.mymemory.translated.net/get", params=params) as r:
                data = await r.json(content_type=None)
        out = (data.get("responseData") or {}).get("translatedText", "")
        if "MYMEMORY WARNING" in out.upper():
            raise RuntimeError("سهمیه‌ی این سرویس پر شده")
        if out.strip():
            return out[:4000]
        raise RuntimeError("جواب خالی")
    except Exception as e:
        errors.append(f"mymemory: {str(e)[:80]}")

    raise RuntimeError("ترجمه انجام نشد (" + " | ".join(errors) + ")")


async def text_to_voice(text, lang="fa"):
    def _sync():
        tts = gTTS(text=text, lang=lang, slow=False)
        mp3_path = tempfile.mktemp(suffix=".mp3")
        ogg_path = tempfile.mktemp(suffix=".ogg")
        tts.save(mp3_path)
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        os.system(
            f'"{ffmpeg_exe}" -y -i "{mp3_path}" -c:a libopus -b:a 32k -ar 48000 -ac 1 "{ogg_path}" 2>/dev/null'
        )
        try:
            os.remove(mp3_path)
        except Exception:
            pass
        if not os.path.exists(ogg_path) or os.path.getsize(ogg_path) == 0:
            raise RuntimeError("تبدیل با FFmpeg انجام نشد")
        return ogg_path

    return await asyncio.to_thread(_sync)


async def ask_ai(uid, question):
    if not AI_API_KEY:
        raise RuntimeError("متغیر AI_API_KEY توی Render تنظیم نشده")
    history = await get_ai_history(uid)
    contents = history + [{"role": "user", "parts": [{"text": question}]}]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{AI_MODEL}:generateContent"
    body = {
        "systemInstruction": {
            "parts": [{"text": "به فارسی جواب بده. اگر کاربر به گفته‌های قبلی اشاره کرد، از تاریخچه‌ی گفتگو استفاده کن."}]
        },
        "contents": contents,
    }
    headers = {"x-goog-api-key": AI_API_KEY, "Content-Type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.post(url, headers=headers, json=body) as r:
            status = r.status
            data = await r.json(content_type=None)

    if status != 200:
        err = (data or {}).get("error", {}).get("message", str(data))
        raise RuntimeError(f"Gemini خطا داد ({status}): {err}")

    candidates = (data or {}).get("candidates") or []
    if not candidates:
        block = (data or {}).get("promptFeedback", {}).get("blockReason", "نامشخص")
        raise RuntimeError(f"Gemini جوابی نداد (دلیل: {block})")

    cand = candidates[0]
    parts = cand.get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise RuntimeError(f"جواب خالی بود (دلیل: {cand.get('finishReason', 'نامشخص')})")

    await add_ai_history(uid, "user", question)
    await add_ai_history(uid, "model", text)
    return text


async def safe_edit(client, event, text):
    text = text[:4000]
    try:
        await event.edit(text, parse_mode=None, link_preview=False)
    except Exception:
        try:
            await client.send_message("me", text, parse_mode=None, link_preview=False)
        except Exception:
            pass


def sec_put(key, value):
    SEC_CACHE[key] = value
    if len(SEC_CACHE) > SEC_CACHE_LIMIT:
        SEC_CACHE.pop(next(iter(SEC_CACHE)))


def attach_handlers(uid, client):
    async def on_tabchi_command(event):
        n = int(event.pattern_match.group(1))
        sec = int(event.pattern_match.group(2))
        await handle_tabchi_command(uid, event, n, sec)

    async def on_set_gap(event):
        name = SET_NAMES[event.pattern_match.group(1)]
        await update_field(uid, FEATURES[name][1], event.chat_id)
        try:
            await event.delete()
        except Exception:
            pass
        await bot.send_message(uid, f"✅ گپ {LABELS[name]} همین گپ تنظیم شد")

    async def on_set_relation(event):
        rel = REL_FRIEND if event.pattern_match.group(1) == "دوست" else REL_ENEMY
        if not event.is_reply:
            return
        replied = await event.get_reply_message()
        if not replied or not replied.sender_id:
            return
        target = replied.sender_id
        if target == uid:
            return
        await set_relation(uid, target, rel)
        try:
            await event.delete()
        except Exception:
            pass
        label = "دوست" if rel == REL_FRIEND else "دشمن"
        await bot.send_message(uid, f"✅ {label} تنظیم شد")

    async def on_relation_reply(event):
        sender_id = event.sender_id
        if not sender_id or sender_id == uid:
            return
        row = await get_relation(uid, sender_id)
        if not row or not row["enabled"]:
            return
        if not await rel_pack_enabled(uid, row["rel"]):
            return
        text = await pick_rel_text(uid, row["rel"])
        if not text:
            return
        try:
            await event.reply(text)
        except Exception:
            pass

    async def on_outgoing_message(event):
        text = event.raw_text.strip()
        result = safe_math(text)
        if result is None:
            return
        acc = await get_account(uid)
        if not acc or not acc["riazi_on"]:
            return
        try:
            await event.edit(f"{text} = {result}")
        except Exception:
            pass

    async def on_ping(event):
        if clean(event.raw_text.strip()) != clean("پینگ"):
            return
        acc = await get_account(uid)
        if not acc or not acc["ping_on"]:
            return
        try:
            ms = await measure_ping(client)
            await event.edit(f"پینگ شما: {ms} ms")
        except Exception:
            pass

    async def on_translate(event):
        if clean(event.raw_text.strip()) != clean("ترجمه") or not event.is_reply:
            return
        acc = await get_account(uid)
        if not acc or not acc["translate_on"]:
            return
        replied = await event.get_reply_message()
        src = (replied.raw_text if replied else "") or ""
        if not src.strip():
            return await safe_edit(client, event, "⚠️ روی یه پیامی که متن داره ریپلای کن")
        try:
            fa = await translate_to_fa(src)
        except Exception as e:
            return await safe_edit(client, event, f"⚠️ {e}")
        await safe_edit(client, event, fa)

    async def on_voice(event):
        if clean(event.raw_text.strip()) != clean("متن به ویس") or not event.is_reply:
            return
        acc = await get_account(uid)
        if not acc or not acc["voice_on"]:
            return
        replied = await event.get_reply_message()
        src = (replied.raw_text if replied else "") or ""
        if not src.strip():
            return await safe_edit(client, event, "⚠️ روی یه پیامی که متن داره ریپلای کن")
        src = src.strip()[:1000]
        try:
            await event.edit("⏳ در حال ساخت ویس...", parse_mode=None)
        except Exception:
            pass
        try:
            ogg_path = await text_to_voice(src)
        except Exception as e:
            return await safe_edit(client, event, f"⚠️ خطا در ساخت ویس: {str(e)[:120]}")
        try:
            await client.send_file(
                event.chat_id,
                ogg_path,
                voice_note=True,
                reply_to=replied.id if replied else None,
            )
            await event.delete()
        except Exception as e:
            await safe_edit(client, event, f"⚠️ خطا در ارسال ویس: {str(e)[:120]}")
        finally:
            try:
                os.remove(ogg_path)
            except Exception:
                pass

    async def on_ai(event):
        acc = await get_account(uid)
        if not acc or not acc["ai_on"]:
            return
        question = event.pattern_match.group(1).strip()
        try:
            await event.edit("⏳ در حال فکر کردن...", parse_mode=None)
        except Exception:
            pass
        try:
            answer = await ask_ai(uid, question)
        except Exception as e:
            await safe_edit(client, event, f"⚠️ {e}")
            return
        await safe_edit(client, event, answer)

    async def on_street(event):
        acc = await get_account(uid)
        if not acc or not acc["pishi_street_on"] or not acc["pishi_street_gap"]:
            return
        if event.chat_id != acc["pishi_street_gap"]:
            return
        if "پیشی خیابونی" not in (event.raw_text or ""):
            return
        if not event.buttons:
            return
        chat = event.chat_id
        msg_id = event.id
        await asyncio.sleep(1)
        for _ in range(STREET_CLICKS):
            try:
                fresh = await client.get_messages(chat, ids=msg_id)
            except Exception:
                return
            if not fresh or not fresh.buttons:
                return
            target = None
            for row in fresh.buttons:
                for b in row:
                    if "نجات" in clean(visible(b.text)):
                        target = b
                        break
                if target:
                    break
            if target is None:
                return
            try:
                await target.click()
            except Exception:
                return
            await asyncio.sleep(2)

    async def on_private_in(event):
        acc = await get_account(uid)
        if not acc:
            return
        if acc["seen_on"]:
            try:
                await client.send_read_acknowledge(event.chat_id)
            except Exception:
                pass
        if not acc["menshi_on"]:
            return
        key = (uid, event.chat_id)
        now = time.time()
        if now - MENSHI_LAST.get(key, 0) < MENSHI_COOLDOWN:
            return
        MENSHI_LAST[key] = now
        text = acc["menshi_text"] or DEFAULT_MENSHI_TEXT
        try:
            await client.send_message(event.chat_id, text, parse_mode=None)
        except Exception:
            pass

    async def sec_new(event):
        acc = await get_account(uid)
        if not acc or not acc["security_on"]:
            return
        try:
            sender = await event.get_sender()
            who = " ".join(x for x in [getattr(sender, "first_name", None),
                                       getattr(sender, "last_name", None)] if x) or "ناشناس"
        except Exception:
            who = "ناشناس"
        sec_put((uid, event.id), {
            "who": who, "sid": event.sender_id,
            "text": event.raw_text or "[بدون متن]",
        })

    async def sec_edit(event):
        acc = await get_account(uid)
        if not acc or not acc["security_on"]:
            return
        old = SEC_CACHE.get((uid, event.id))
        if old is None:
            return
        new_text = event.raw_text or "[بدون متن]"
        if old["text"] == new_text:
            return
        try:
            await client.send_message(
                "me",
                f"✏️ پیام ادیت شد\n"
                f"کاربر: {old['who']} | آیدی عددی: {old['sid']}\n\n"
                f"قبل از ادیت:\n{old['text']}\n\n"
                f"بعد از ادیت:\n{new_text}",
                parse_mode=None,
            )
        except Exception:
            pass
        old["text"] = new_text

    async def sec_delete(event):
        acc = await get_account(uid)
        if not acc or not acc["security_on"]:
            return
        for mid in (event.deleted_ids or []):
            old = SEC_CACHE.pop((uid, mid), None)
            if old is None:
                continue
            try:
                await client.send_message(
                    "me",
                    f"🗑 پیام حذف شد\n"
                    f"کاربر: {old['who']} | آیدی عددی: {old['sid']}\n\n"
                    f"متن پیام:\n{old['text']}",
                    parse_mode=None,
                )
            except Exception:
                pass

    client.add_event_handler(
        on_tabchi_command,
        events.NewMessage(outgoing=True, pattern=r"^تبچ[یي] متن (\d+) (\d+)$"),
    )
    client.add_event_handler(
        on_set_gap,
        events.NewMessage(outgoing=True,
                          pattern=r"^تنظیم (کارخونه|ماینر|میو|ماهی|پیشی خیابونی|پیشی|رولت|یخچال)$"),
    )
    client.add_event_handler(
        on_set_relation,
        events.NewMessage(outgoing=True, pattern=r"^تنظیم (دوست|دشمن)$"),
    )
    client.add_event_handler(on_relation_reply, events.NewMessage(incoming=True))
    client.add_event_handler(on_ping, events.NewMessage(outgoing=True))
    client.add_event_handler(on_translate, events.NewMessage(outgoing=True))
    client.add_event_handler(on_voice, events.NewMessage(outgoing=True))
    client.add_event_handler(on_ai, events.NewMessage(outgoing=True, pattern=r"^هوش (.+)$"))
    client.add_event_handler(on_outgoing_message, events.NewMessage(outgoing=True))
    client.add_event_handler(on_street, events.NewMessage(incoming=True))
    client.add_event_handler(on_private_in, events.NewMessage(incoming=True, func=lambda e: e.is_private))
    client.add_event_handler(sec_new, events.NewMessage(incoming=True, func=lambda e: e.is_private))
    client.add_event_handler(sec_edit, events.MessageEdited(incoming=True, func=lambda e: e.is_private))
    client.add_event_handler(sec_delete, events.MessageDeleted())


async def start_user_client(uid, session_str):
    old = clients.pop(uid, None)
    if old:
        await old.disconnect()
    client = TelegramClient(StringSession(session_str), API_ID, API_HASH)
    await client.connect()
    if not await client.is_user_authorized():
        await client.disconnect()
        return None
    attach_handlers(uid, client)
    await client.get_dialogs()
    clients[uid] = client
    await refresh_profile(uid, client)
    return client


async def handle_tabchi_command(uid, event, n, sec):
    if sec < MIN_TABCHI_INTERVAL:
        return await bot.send_message(uid, f"حداقل فاصله {MIN_TABCHI_INTERVAL} ثانیه‌ست")
    row = await get_tabchi(uid, n)
    if not row:
        return await bot.send_message(uid, f"متن {n} وجود نداره. اول از منوی تبچی بسازش")
    await set_tabchi(uid, n, chat_id=event.chat_id, interval_sec=sec, active=True)
    kill((uid, f"t{n}"))
    start_tabchi(uid, n)
    try:
        await event.delete()
    except Exception:
        pass
    await bot.send_message(uid, f"✅ متن {n} هر {sec} ثانیه توی این گروه فرستاده می‌شه")


def clean(text):
    for a, b in (("ي", "ی"), ("ك", "ک"), ("\u200c", ""), ("\ufe0f", ""), ("٪", "%"), (" ", "")):
        text = text.replace(a, b)
    return text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).lower()


def visible(text):
    return (text or "").replace("\u200b", "").replace("\ufe0f", "").strip()


async def click_button(client, chat, sent_id, label):
    key = label.lstrip("?")
    names = [clean(x) for x in key.split("|")]
    for _ in range(25):
        await asyncio.sleep(2)
        msgs = await client.get_messages(chat, limit=30)
        msgs = sorted([m for m in msgs if m.id > sent_id and m.buttons],
                      key=lambda m: m.id, reverse=True)
        for m in msgs:
            if key == "CONFIRM":
                for row in m.buttons:
                    if len(row) == 2 and (not visible(row[1].text) or any(c in row[1].text for c in CANCEL_CHARS)):
                        await row[0].click()
                        return True
                continue

            if key == "STAR":
                last = len(m.buttons) - 1
                multi = [r for r in m.buttons
                         if len(r) >= 2 and all(not visible(b.text) for b in r)]
                if multi:
                    await multi[0][STAR_POS].click()
                    return True
                single = [r for i, r in enumerate(m.buttons)
                          if i != last and len(r) == 1 and not visible(r[0].text)]
                if single:
                    await single[0][0].click()
                    return True
                continue

            for btn_row in m.buttons:
                for btn in btn_row:
                    t = clean(visible(btn.text))
                    if t and any(w in t for w in names):
                        await btn.click()
                        return True
    return False


async def roulette_round(client, chat):
    sent = await client.send_message(chat, "رولت میویی")
    await click_button(client, chat, sent.id, "بازی جهانی")
    me = await client.get_me()
    my_names = [clean(n) for n in (me.first_name, me.username) if n]
    for _ in range(36):
        await asyncio.sleep(10)
        msgs = await client.get_messages(chat, limit=30)
        msgs = sorted([m for m in msgs if m.id > sent.id and m.buttons],
                      key=lambda m: m.id, reverse=True)
        for m in msgs:
            mine = None
            others = []
            for row in m.buttons:
                for b in row:
                    t = visible(b.text)
                    if not t:
                        continue
                    ct = clean(t)
                    if "بازیجهانی" in ct:
                        continue
                    if any(n and n in ct for n in my_names):
                        mine = mine or t
                    else:
                        others.append(b)
            if mine and any(mk in mine for mk in ROULETTE_MARK) and others:
                await others[0].click()
                return


async def roulette_loop(uid):
    key = (uid, "roulette")
    try:
        while True:
            acc = await get_account(uid)
            if not acc or not acc["roulette_on"]:
                return
            client = clients.get(uid)
            if client and acc["roulette_gap"]:
                try:
                    await roulette_round(client, acc["roulette_gap"])
                except Exception:
                    pass
            await asyncio.sleep(interval_sec(acc, "roulette"))
    finally:
        if running.get(key) is asyncio.current_task():
            running.pop(key, None)


async def fridge_round(client, chat):
    sent = await client.send_message(chat, "یخچال میویی")
    clicked = set()
    for _ in range(80):
        await asyncio.sleep(3)
        msgs = await client.get_messages(chat, limit=30)
        msgs = sorted([m for m in msgs if m.id > sent.id and m.buttons],
                      key=lambda m: m.id, reverse=True)
        if not msgs:
            continue
        m = msgs[0]
        last = len(m.buttons) - 1
        pick = None
        for i, row in enumerate(m.buttons):
            if i == last:
                continue
            for j, b in enumerate(row):
                if visible(b.text):
                    continue
                if (i, j) in clicked:
                    continue
                pick = (i, j, b)
                break
            if pick:
                break
        if pick is None:
            break
        i, j, b = pick
        await b.click()
        clicked.add((i, j))
        await asyncio.sleep(2)
    await click_button(client, chat, sent.id, "بپوخش")
    await click_button(client, chat, sent.id, "CONFIRM")


async def yakhchal_loop(uid):
    key = (uid, "yakhchal")
    try:
        while True:
            acc = await get_account(uid)
            if not acc or not acc["yakhchal_on"]:
                return
            client = clients.get(uid)
            if client and acc["yakhchal_gap"]:
                try:
                    await fridge_round(client, acc["yakhchal_gap"])
                except Exception:
                    pass
            await asyncio.sleep(interval_sec(acc, "yakhchal"))
    finally:
        if running.get(key) is asyncio.current_task():
            running.pop(key, None)


async def saat_loop(uid):
    key = (uid, "saat")
    try:
        while True:
            acc = await get_account(uid)
            if not acc or not acc["saat_on"] or acc["saat_base"] is None:
                return
            client = clients.get(uid)
            if client:
                now = datetime.now(TEHRAN)
                name = f"{acc['saat_base']} {now:%H:%M}".strip()[:64]
                try:
                    await client(UpdateProfileRequest(first_name=name))
                except Exception as e:
                    await bot.send_message(uid, f"خطا در ساعت پروفایل: {e}")
            now = datetime.now(TEHRAN)
            await asyncio.sleep(60 - now.second - now.microsecond / 1e6 + 0.5)
    finally:
        if running.get(key) is asyncio.current_task():
            running.pop(key, None)


async def enable_saat(uid):
    client = clients.get(uid)
    me = await client.get_me()
    await update_field(uid, "saat_base", me.first_name or "")
    await update_field(uid, "saat_on", True)
    start_named(uid, "saat")


async def disable_saat(uid):
    kill((uid, "saat"))
    acc = await get_account(uid)
    client = clients.get(uid)
    if acc and acc["saat_base"] and client:
        try:
            await client(UpdateProfileRequest(first_name=acc["saat_base"]))
        except Exception:
            pass
    await update_field(uid, "saat_on", False)


async def job_loop(uid, name):
    command, stages = JOBS[name]
    gap_col = FEATURES[name][1]
    while True:
        client = clients.get(uid)
        acc = await get_account(uid)
        wait = interval_sec(acc, name)
        if client is None or not acc or not acc[gap_col]:
            await asyncio.sleep(wait)
            continue
        gap = acc[gap_col]
        coin = (acc["miner_coin"] if name == "miner" and acc["miner_coin"] else "USDT")
        mahi_label = MAHI_OPTIONS.get(acc["mahi_mode"] or "pishi", MAHI_OPTIONS["pishi"])
        async with locks.setdefault(uid, asyncio.Lock()):
            for stage in stages:
                try:
                    sent = await client.send_message(gap, command)
                    for label in stage:
                        if label == "COIN":
                            label = coin
                        elif label == "MAHI":
                            label = mahi_label
                        await click_button(client, gap, sent.id, label)
                except Exception:
                    pass
                await asyncio.sleep(3)
        await asyncio.sleep(wait)


async def miow_loop(uid):
    key = (uid, "miow")
    try:
        while True:
            acc = await get_account(uid)
            if not acc or not acc["miow_on"]:
                return
            client = clients.get(uid)
            if client and acc["miow_gap"]:
                try:
                    await client.send_message(acc["miow_gap"], "میو")
                except Exception as e:
                    await bot.send_message(uid, f"خطا در میو: {e}")
            await asyncio.sleep(interval_sec(acc, "miow"))
    finally:
        if running.get(key) is asyncio.current_task():
            running.pop(key, None)


async def tabchi_loop(uid, idx):
    key = (uid, f"t{idx}")
    try:
        while True:
            row = await
