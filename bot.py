import asyncio, os
import asyncpg
from aiohttp import web
from cryptography.fernet import Fernet
from telethon import TelegramClient, events, Button
from telethon.sessions import StringSession
from telethon.errors import (
    SessionPasswordNeededError, PhoneCodeInvalidError, PhoneNumberInvalidError
)

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
fernet = Fernet(os.environ["ENCRYPTION_KEY"].encode())

INTERVAL = 15 * 60          # کارخونه و ماینر
MIOW_INTERVAL = 5 * 60      # میو
MIN_TABCHI_INTERVAL = 30    # حداقل فاصله‌ی تبچی (ثانیه)
CANCEL_CHARS = ("❌", "✖", "✗", "×")
STAR_POS = -1

# "?" اول یعنی اختیاری؛ "|" یعنی یکی از این دکمه‌ها؛
# "CONFIRM" یعنی ✅ کنار ❌؛ "STAR" یعنی دکمه‌ی ستاره (ایموجی پرمیوم، بی‌متن)
JOBS = {
    "karkhone": ("کارخونه میویی", [
        ["انبار", "STAR", "فروش"],
        ["تولید", "تولیدی تکنولوژی پیشرفته", "?STAR", "?100%", "شروع"],
    ]),
    "miner": ("ماینر میویی", [
        ["بازار ارز", "USDT", "100%", "CONFIRM"],
        ["تبدیل توکن", "USDT", "100%", "CONFIRM"],
    ]),
}
FIELD = {"karkhone": "karkhone_on", "miner": "miner_on", "miow": "miow_on"}
LABELS = {"karkhone": "کارخونه", "miner": "ماینر", "miow": "میو"}

bot = TelegramClient(StringSession(), API_ID, API_HASH)
db = None
clients = {}                 # uid -> کلاینت سلف فعال
login_state = {}             # uid -> وضعیت ورود
waiting_gap = set()          # کاربرهایی که باید آیدی گپ بفرستن
waiting_tabchi_text = set()  # کاربرهایی که باید متن تبچی بفرستن
running = {}                 # (uid, name) -> task
locks = {}                   # قفل جدا برای هر کاربر


def main_menu():
    return [
        [Button.inline("🔑 فعال‌سازی سلف", b"activate")],
        [Button.inline("💬 گپ", b"gap")],
        [Button.inline("🏭 کارخونه", b"karkhone"), Button.inline("⛏️ ماینر", b"miner")],
        [Button.inline("🐱 میو", b"miow"), Button.inline("📢 تبچی", b"tabchi")],
    ]


# ---------- دیتابیس ----------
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
    await db.execute("ALTER TABLE accounts ADD COLUMN IF NOT EXISTS miow_on BOOLEAN NOT NULL DEFAULT FALSE")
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


async def get_account(uid):
    return await db.fetchrow("SELECT * FROM accounts WHERE tg_id=$1", uid)


async def save_session(uid, session_str):
    enc = fernet.encrypt(session_str.encode()).decode()
    await db.execute("""
        INSERT INTO accounts (tg_id, session_enc) VALUES ($1, $2)
        ON CONFLICT (tg_id) DO UPDATE SET session_enc = EXCLUDED.session_enc
    """, uid, enc)


async def update_field(uid, field, value):
    # field فقط از لیست داخلی کد می‌آید، نه از کاربر
    await db.execute(f"UPDATE accounts SET {field}=$2 WHERE tg_id=$1", uid, value)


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
    # کلیدها فقط از کد داخلی میان، نه از کاربر
    sets = ", ".join(f"{k}=${i}" for i, k in enumerate(fields, start=3))
    await db.execute(f"UPDATE tabchi_texts SET {sets} WHERE tg_id=$1 AND idx=$2",
                     uid, idx, *fields.values())


async def delete_tabchi(uid, idx):
    await db.execute("DELETE FROM tabchi_texts WHERE tg_id=$1 AND idx=$2", uid, idx)


def decrypt(s):
    return fernet.decrypt(s.encode()).decode()


# ---------- کلاینت سلف هر کاربر ----------
def attach_handlers(uid, client):
    async def on_tabchi_command(event):
        n = int(event.pattern_match.group(1))
        sec = int(event.pattern_match.group(2))
        await handle_tabchi_command(uid, event, n, sec)

    client.add_event_handler(
        on_tabchi_command,
        events.NewMessage(outgoing=True, pattern=r"^تبچ[یي] متن (\d+) (\d+)$"),
    )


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
    return client


# ---------- تبچی: دستور داخل گروه ----------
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


# ---------- کلیک دکمه‌ها (کارخونه و ماینر) ----------
def clean(text):
    for a, b in (("ي", "ی"), ("ك", "ک"), ("\u200c", ""), ("\ufe0f", ""), ("٪", "%"), (" ", "")):
        text = text.replace(a, b)
    return text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).lower()


def visible(text):
    # کاراکترهای نامرئی (مثل \u200b) رو خالی حساب کن
    return (text or "").replace("\u200b", "").replace("\ufe0f", "").strip()


async def click_button(client, chat, sent_id, label):
    optional = label.startswith("?")
    key = label.lstrip("?")
    names = [clean(x) for x in key.split("|")]
    seen = []
    for _ in range(25):
        await asyncio.sleep(2)
        msgs = await client.get_messages(chat, limit=30)
        msgs = sorted([m for m in msgs if m.id > sent_id and m.buttons],
                      key=lambda m: m.id, reverse=True)
        for m in msgs:
            seen = [[repr(b.text) for b in row] for row in m.buttons]

            if key == "CONFIRM":
                for row in m.buttons:
                    if len(row) == 2 and (not visible(row[1].text) or any(c in row[1].text for c in CANCEL_CHARS)):
                        await row[0].click()
                        return
                continue

            if key == "STAR":
                last = len(m.buttons) - 1
                multi = [r for r in m.buttons
                         if len(r) >= 2 and all(not visible(b.text) for b in r)]
                if multi:
                    await multi[0][STAR_POS].click()
                    return
                single = [r for i, r in enumerate(m.buttons)
                          if i != last and len(r) == 1 and not visible(r[0].text)]
                if single:
                    await single[0][0].click()
                    return
                continue

            for btn_row in m.buttons:
                for btn in btn_row:
                    t = clean(visible(btn.text))
                    if t and any(w in t for w in names):
                        await btn.click()
                        return
    if optional:
        return
    raise RuntimeError(f"دکمه «{key}» پیدا نشد. دکمه‌های آخرین پیام: {seen}")


# ---------- جاب‌ها ----------
async def job_loop(uid, name):
    command, stages = JOBS[name]
    while True:
        client = clients.get(uid)
        acc = await get_account(uid)
        if client is None or not acc or not acc["gap_id"]:
            await asyncio.sleep(INTERVAL)
            continue
        gap = acc["gap_id"]
        async with locks.setdefault(uid, asyncio.Lock()):
            for number, stage in enumerate(stages, 1):
                try:
                    sent = await client.send_message(gap, command)
                    for label in stage:
                        await click_button(client, gap, sent.id, label)
                except Exception as e:
                    await bot.send_message(uid, f"خطا در {command}، مرحله {number}: {e}")
                await asyncio.sleep(3)
        await asyncio.sleep(INTERVAL)


async def miow_loop(uid):
    key = (uid, "miow")
    try:
        while True:
            acc = await get_account(uid)
            if not acc or not acc["miow_on"]:
                return
            client = clients.get(uid)
            if client and acc["gap_id"]:
                try:
                    await client.send_message(acc["gap_id"], "میو")
                except Exception as e:
                    await bot.send_message(uid, f"خطا در میو: {e}")
            await asyncio.sleep(MIOW_INTERVAL)
    finally:
        if running.get(key) is asyncio.current_task():
            running.pop(key, None)


async def tabchi_loop(uid, idx):
    key = (uid, f"t{idx}")
    try:
        while True:
            row = await get_tabchi(uid, idx)
            if not row or not row["active"] or not row["chat_id"]:
                return
            client = clients.get(uid)
            if client:
                try:
                    await client.send_message(row["chat_id"], row["text"])
                except Exception as e:
                    await bot.send_message(uid, f"خطا در تبچی متن {idx}: {e}")
            await asyncio.sleep(row["interval_sec"])
    finally:
        if running.get(key) is asyncio.current_task():
            running.pop(key, None)


def spawn(key, coro):
    if key not in running:
        running[key] = asyncio.create_task(coro)


def kill(key):
    t = running.pop(key, None)
    if t:
        t.cancel()


def start_named(uid, name):
    if name == "miow":
        spawn((uid, "miow"), miow_loop(uid))
    else:
        spawn((uid, name), job_loop(uid, name))


def start_tabchi(uid, idx):
    spawn((uid, f"t{idx}"), tabchi_loop(uid, idx))


async def restore():
    # بعد از ری‌استارت، سلف‌ها و جاب‌های روشن رو دوباره بالا میاره
    for row in await db.fetch("SELECT * FROM accounts"):
        uid = row["tg_id"]
        try:
            client = await start_user_client(uid, decrypt(row["session_enc"]))
        except Exception:
            continue
        if client:
            for name, field in FIELD.items():
                if row[field]:
                    start_named(uid, name)
    for row in await db.fetch("SELECT tg_id, idx FROM tabchi_texts WHERE active AND chat_id IS NOT NULL"):
        start_tabchi(row["tg_id"], row["idx"])


# ---------- فعال‌سازی سلف ----------
async def begin_login(uid, reply):
    old = login_state.pop(uid, None)
    if old:
        try:
            await old["client"].disconnect()
        except Exception:
            pass
    client = TelegramClient(StringSession(), API_ID, API_HASH)
    await client.connect()
    login_state[uid] = {"phase": "phone", "client": client}
    await reply("شمارتو وارد کن (با کد کشور، مثلاً +98912xxxxxxx):")


async def handle_login(event):
    uid = event.sender_id
    st = login_state[uid]
    client = st["client"]

    if st["phase"] == "phone":
        phone = event.raw_text.strip()
        try:
            sent = await client.send_code_request(phone)
        except PhoneNumberInvalidError:
            return await event.respond("شماره نامعتبره. دوباره با کد کشور بفرست:")
        except Exception as e:
            login_state.pop(uid, None)
            await client.disconnect()
            return await event.respond(f"خطا: {e}")
        st.update(phone=phone, hash=sent.phone_code_hash, phase="code")
        return await event.respond("کد ورود رو با فاصله بین اعداد بفرست (مثال: 5 4 3 2 1):")

    code = "".join(ch for ch in event.raw_text if ch.isdigit())
    if not code:
        return await event.respond("فقط عدد بفرست، مثال: 5 4 3 2 1")
    try:
        await client.sign_in(st["phone"], code, phone_code_hash=st["hash"])
    except SessionPasswordNeededError:
        login_state.pop(uid, None)
        await client.disconnect()
        return await event.respond("این اکانت رمز دومرحله‌ای داره؛ فعلاً پشتیبانی نمی‌شه.")
    except PhoneCodeInvalidError:
        return await event.respond("کد اشتباهه. دوباره با فاصله بفرست:")
    except Exception as e:
        login_state.pop(uid, None)
        await client.disconnect()
        return await event.respond(f"خطا: {e}")

    session_str = client.session.save()
    await client.disconnect()
    login_state.pop(uid, None)
    await save_session(uid, session_str)
    await start_user_client(uid, session_str)
    await event.respond("✅ سلف فعال شد. حالا آیدی گپت رو تنظیم کن (دکمه 💬 گپ).")


# ---------- منوی تبچی ----------
async def send_tabchi_menu(uid, reply):
    rows = await list_tabchi(uid)
    buttons = []
    for r in rows:
        status = "🟢" if r["active"] else "⚪"
        info = f" ({r['interval_sec']}s)" if r["interval_sec"] else ""
        buttons.append([
            Button.inline(f"{status} متن {r['idx']}{info}", f"tbt:{r['idx']}".encode()),
            Button.inline("🗑", f"tbd:{r['idx']}".encode()),
        ])
    buttons.append([Button.inline("➕ متن جدید", b"tbadd")])
    buttons.append([Button.inline("🔙 بازگشت", b"back")])
    if rows:
        text = ("📢 تبچی\nبا زدن هر متن روشن یا خاموش می‌شه. "
                "برای روشن شدن، اول توی گپ مورد نظر دستور `تبچی متن N ثانیه` رو بزن.")
    else:
        text = "📢 تبچی\nهنوز متنی نداری. دکمه‌ی ➕ رو بزن."
    await reply(text, buttons=buttons)


# ---------- هندلرها ----------
@bot.on(events.NewMessage(pattern=r"^/start$"))
async def start(event):
    await event.respond("یه گزینه انتخاب کن:", buttons=main_menu())


@bot.on(events.NewMessage(pattern=r"^/buttons$"))
async def show_buttons(event):
    uid = event.sender_id
    client = clients.get(uid)
    acc = await get_account(uid)
    if not client or not acc or not acc["gap_id"]:
        return await event.respond("اول سلف و آیدی گپ رو تنظیم کن")
    msgs = await client.get_messages(acc["gap_id"], limit=10)
    for m in msgs:
        if m.buttons:
            lines = [repr(b.text) for row in m.buttons for b in row]
            return await event.respond("\n".join(lines)[:4000])
    await event.respond("پیام با دکمه پیدا نشد")


@bot.on(events.CallbackQuery)
async def on_button(event):
    uid = event.sender_id
    name = event.data.decode()
    await event.answer()

    if name == "activate":
        return await begin_login(uid, event.respond)

    if name == "back":
        return await event.respond("یه گزینه انتخاب کن:", buttons=main_menu())

    if uid not in clients:
        return await event.respond("اول «🔑 فعال‌سازی سلف» رو بزن")

    if name == "gap":
        waiting_gap.add(uid)
        return await event.respond("آیدی عددی گپ را وارد کن:")

    if name == "tabchi":
        return await send_tabchi_menu(uid, event.respond)

    if name == "tbadd":
        waiting_tabchi_text.add(uid)
        return await event.respond("متنی که می‌خوای تبچی بشه رو بفرست:")

    if name.startswith("tbt:"):
        idx = int(name[4:])
        row = await get_tabchi(uid, idx)
        if not row:
            return await event.respond("این متن پیدا نشد")
        if row["active"]:
            await set_tabchi(uid, idx, active=False)
            kill((uid, f"t{idx}"))
            await event.respond(f"⏹ متن {idx} خاموش شد")
        else:
            if not row["chat_id"]:
                return await event.respond(f"اول توی گپ مورد نظر بزن:\nتبچی متن {idx} 60")
            await set_tabchi(uid, idx, active=True)
            start_tabchi(uid, idx)
            await event.respond(f"▶️ متن {idx} روشن شد")
        return await send_tabchi_menu(uid, event.respond)

    if name.startswith("tbd:"):
        idx = int(name[4:])
        kill((uid, f"t{idx}"))
        await delete_tabchi(uid, idx)
        await event.respond(f"🗑 متن {idx} حذف شد")
        return await send_tabchi_menu(uid, event.respond)

    if name in FIELD:
        acc = await get_account(uid)
        if not acc or not acc["gap_id"]:
            return await event.respond("اول آیدی گپ رو تنظیم کن")
        field = FIELD[name]
        turn_on = not acc[field]
        await update_field(uid, field, turn_on)
        label = LABELS[name]
        if turn_on:
            start_named(uid, name)
            await event.respond(f"▶️ {label} روشن شد")
        else:
            kill((uid, name))
            await event.respond(f"⏹ {label} خاموش شد")


@bot.on(events.NewMessage)
async def on_message(event):
    if not event.is_private:
        return
    uid = event.sender_id
    text = event.raw_text.strip()
    if text.startswith("/"):
        return

    if uid in login_state:
        return await handle_login(event)

    if uid in waiting_tabchi_text:
        waiting_tabchi_text.discard(uid)
        idx = await add_tabchi(uid, event.raw_text)
        await event.respond(
            f"✅ متن {idx} ذخیره شد.\n"
            f"توی گپ مورد نظرت این دستور رو بزن:\n"
            f"تبچی متن {idx} 60\n"
            f"(عدد آخر = فاصله به ثانیه)"
        )
        return await send_tabchi_menu(uid, event.respond)

    if uid in waiting_gap:
        client = clients.get(uid)
        try:
            chat_id = int(text)
            await client.get_dialogs()
            await client.get_input_entity(chat_id)
        except Exception:
            return await event.respond("آیدی درست نیست یا اکانتت عضو این گپ نیست. دوباره بفرست:")
        await update_field(uid, "gap_id", chat_id)
        waiting_gap.discard(uid)
        await event.respond("✅ آیدی گپ تنظیم شد")


# ---------- اجرا ----------
async def web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="ok"))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000))).start()


async def main():
    await web_server()
    await init_db()
    await bot.start(bot_token=BOT_TOKEN)
    await restore()
    await bot.run_until_disconnected()


asyncio.run(main())
