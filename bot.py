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

INTERVAL = 15 * 60
CANCEL_CHARS = ("❌", "✖", "✗", "×")
STAR_POS = -1   # موقعیت ستاره توی ردیف محصول: -1 = آخرین دکمه، 0 = اولین

# "?" اول یعنی اختیاری؛ "|" یعنی یکی از این دکمه‌ها؛
# "CONFIRM" یعنی ✅ کنار ❌؛ "STAR" یعنی دکمه‌ی ستاره (ایموجی پرمیوم، بی‌متن)
# کلمه‌ی کوتاه‌تر = پیدا کردن مطمئن‌تر (با تطبیق جزئی)
JOBS = {
    "karkhone": ("کارخونه میویی", [
        ["انبار", "STAR", "100%", "فروش"],
        ["تولید", "تولیدی تکنولوژی پیشرفته", "?STAR", "?100%", "شروع"],
    ]),
    "miner": ("ماینر میویی", [
        ["بازار ارز", "USDT", "100%", "CONFIRM"],
        ["تبدیل توکن", "USDT", "100%", "CONFIRM"],
    ]),
}
FIELD = {"karkhone": "karkhone_on", "miner": "miner_on"}

bot = TelegramClient(StringSession(), API_ID, API_HASH)
db = None
clients = {}         # uid -> کلاینت سلف فعال
login_state = {}     # uid -> وضعیت ورود
waiting_gap = set()  # کاربرهایی که باید آیدی گپ بفرستن
running = {}         # (uid, job) -> task
locks = {}           # قفل جدا برای هر کاربر

MENU = [
    [Button.inline("🔑 فعال‌سازی سلف", b"activate")],
    [Button.inline("💬 گپ", b"gap")],
    [Button.inline("🏭 کارخونه", b"karkhone")],
    [Button.inline("⛏️ ماینر", b"miner")],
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


def decrypt(s):
    return fernet.decrypt(s.encode()).decode()


# ---------- کلاینت سلف هر کاربر ----------
async def start_user_client(uid, session_str):
    old = clients.pop(uid, None)
    if old:
        await old.disconnect()
    client = TelegramClient(StringSession(session_str), API_ID, API_HASH)
    await client.connect()
    if not await client.is_user_authorized():
        await client.disconnect()
        return None
    await client.get_dialogs()
    clients[uid] = client
    return client


# ---------- کلیک دکمه‌ها ----------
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
                # تأیید = دکمه‌ی اول ردیفی که دو دکمه داره و دومیش خالی یا ❌ است
                for row in m.buttons:
                    if len(row) == 2 and (not visible(row[1].text) or any(c in row[1].text for c in CANCEL_CHARS)):
                        await row[0].click()
                        return
                continue

            if key == "STAR":
                last = len(m.buttons) - 1
                # اول: ردیف‌های چندتایی بی‌متن (لیست محصولات)
                multi = [r for r in m.buttons
                         if len(r) >= 2 and all(not visible(b.text) for b in r)]
                if multi:
                    await multi[0][STAR_POS].click()
                    return
                # بعد: ردیف تکی بی‌متن (مثل ستاره‌ی پنل انبار)، به جز آخرین ردیف که دکمه‌ی بستنه
                single = [r for i, r in enumerate(m.buttons)
                          if i != last and len(r) == 1 and not visible(r[0].text)]
                if single:
                    await single[0][0].click()
                    return
                continue

            # تطبیق جزئی: اگه هر کدوم از کلمات داخل متن دکمه باشه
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


def start_job(uid, name):
    if (uid, name) not in running:
        running[(uid, name)] = asyncio.create_task(job_loop(uid, name))


def stop_job(uid, name):
    t = running.pop((uid, name), None)
    if t:
        t.cancel()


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
                    start_job(uid, name)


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


# ---------- هندلرها ----------
@bot.on(events.NewMessage(pattern=r"^/start$"))
async def start(event):
    await event.respond("یه گزینه انتخاب کن:", buttons=MENU)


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

    if uid not in clients:
        return await event.respond("اول «🔑 فعال‌سازی سلف» رو بزن")

    if name == "gap":
        waiting_gap.add(uid)
        return await event.respond("آیدی عددی گپ را وارد کن:")

    if name in JOBS:
        acc = await get_account(uid)
        if not acc["gap_id"]:
            return await event.respond("اول آیدی گپ رو تنظیم کن")
        field = FIELD[name]
        turn_on = not acc[field]
        await update_field(uid, field, turn_on)
        if turn_on:
            start_job(uid, name)
            await event.respond(f"▶️ {JOBS[name][0]} روشن شد (هر ۱۵ دقیقه)")
        else:
            stop_job(uid, name)
            await event.respond(f"⏹ {JOBS[name][0]} خاموش شد")


@bot.on(events.NewMessage)
async def on_message(event):
    uid = event.sender_id
    text = event.raw_text.strip()
    if text.startswith("/"):
        return

    if uid in login_state:
        return await handle_login(event)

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
