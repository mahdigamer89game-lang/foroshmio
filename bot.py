import asyncio, os
from aiohttp import web
from telethon import TelegramClient, events, Button
from telethon.sessions import StringSession
from telethon.errors import SessionPasswordNeededError, PhoneCodeInvalidError, PhoneNumberInvalidError

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
SESSION = os.environ["SESSION_STRING"]   # اکانت خودت (سلف)
BOT_TOKEN = os.environ["BOT_TOKEN"]      # از BotFather

user = TelegramClient(StringSession(SESSION), API_ID, API_HASH)
bot = TelegramClient(StringSession(), API_ID, API_HASH)
owner_id = None
gap_id = int(os.environ["GAP_ID"]) if os.environ.get("GAP_ID") else None
waiting_gap_id = False

MENU = [
    [Button.inline("💬 گپ", b"gap")],
    [Button.inline("🏭 کارخونه", b"karkhone")],
    [Button.inline("⛏️ ماینر", b"miner")],
]
INTERVAL = 3600          # هر ۱ ساعت
STAR = ("⭐", "🌟")

JOBS = {
    "karkhone": ("کارخونه میویی", [
        ["انبار", STAR, "فروش محصول"],
        ["تولید", "تولیدی تکنولوژی پیشرفته", STAR, "100%", "شروع تولید"],
    ]),
    "miner": ("ماینر میویی", [
        ["تبدیل توکن", "USDT", "100%", "✅"],
        ["بازار ارز", "USDT", "100%", "✅"],
    ]),
}
running = {}             # کارهای روشن
lock = asyncio.Lock()    # تا کارخونه و ماینر قاطی نشوند

login_state = {}         # هر کاربر: {phase, client, phone, hash}


def clean(text):
    for a, b in (("ي", "ی"), ("ك", "ک"), ("\u200c", ""), ("\ufe0f", ""), ("٪", "%"), (" ", "")):
        text = text.replace(a, b)
    return text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).lower()


async def click_button(chat, sent_id, label):
    wanted = [clean(x) for x in (label if isinstance(label, tuple) else (label,))]
    for _ in range(15):                      # حدود ۳۰ ثانیه صبر
        await asyncio.sleep(2)
        msgs = await user.get_messages(chat, limit=30)
        msgs = [m for m in msgs if m.id > sent_id and m.buttons]
        # فقط پنلی که جواب پیام خودمان است (نه پنل بقیه)
        msgs = [m for m in msgs if m.reply_to_msg_id in (sent_id, None)]
        msgs.sort(key=lambda m: m.reply_to_msg_id != sent_id)
        for exact in (True, False):
            for m in msgs:
                for row in m.buttons:
                    for btn in row:
                        t = clean(btn.text)
                        if any(t == w if exact else w in t for w in wanted):
                            await btn.click()
                            return
    raise RuntimeError(f"دکمه «{label}» پیدا نشد")


async def job_loop(name):
    command, stages = JOBS[name]
    while True:
        async with lock:
            for number, stage in enumerate(stages, 1):
                try:
                    sent = await user.send_message(gap_id, command)
                    for label in stage:
                        await click_button(gap_id, sent.id, label)
                except Exception as e:
                    await bot.send_message(owner_id, f"خطا در {command}، مرحله {number}: {e}")
                await asyncio.sleep(3)
        await asyncio.sleep(INTERVAL)

@bot.on(events.NewMessage(pattern=r"^/start$"))
async def start(event):
    if event.sender_id != owner_id:   # فقط خودت
        return
    await event.respond("یه گزینه انتخاب کن:", buttons=MENU)

@bot.on(events.CallbackQuery)
async def click(event):
    if event.sender_id != owner_id:
        return await event.answer("دسترسی نداری")
    await event.answer()
    global waiting_gap_id
    waiting_gap_id = False
    if event.data == b"gap":
        if gap_id is None:
            waiting_gap_id = True
            return await event.respond("آیدی عددی گپ را وارد کنید:")
        return await event.respond(f"گپ تنظیم‌شده: {gap_id}")
    name = event.data.decode()
    if name not in JOBS:
        return
    if gap_id is None:
        return await event.respond("اول از دکمه «گپ» آیدی را تنظیم کن")
    if name in running:
        running.pop(name).cancel()
        return await event.respond(f"⏹ {JOBS[name][0]} خاموش شد")
    running[name] = asyncio.create_task(job_loop(name))
    await event.respond(f"▶️ {JOBS[name][0]} روشن شد (هر ۱ ساعت). برای خاموش کردن دوباره بزن")

@bot.on(events.NewMessage)
async def receive_gap_id(event):
    global gap_id, waiting_gap_id
    if event.sender_id != owner_id or not waiting_gap_id or event.raw_text.startswith("/"):
        return
    try:
        chat_id = int(event.raw_text.strip())
        await user.get_dialogs()          # تا سلف گپ‌ها را بشناسد
        await user.get_input_entity(chat_id)
    except ValueError:
        return await event.respond("آیدی درست نیست یا اکانتت عضو این گپ نیست. دوباره بفرست:")
    gap_id = chat_id
    waiting_gap_id = False
    await event.respond("✅ آیدی تنظیم شد")


@bot.on(events.NewMessage(pattern=r"^/login$"))
async def login_start(event):
    uid = event.sender_id
    if uid in login_state:
        old = login_state.pop(uid)
        try:
            await old["client"].disconnect()
        except Exception:
            pass
    client = TelegramClient(StringSession(), API_ID, API_HASH)
    await client.connect()
    login_state[uid] = {"phase": "phone", "client": client}
    await event.respond("شماره را با کد کشور بفرست (مثلاً +98912xxxxxxx):")


@bot.on(events.NewMessage)
async def login_flow(event):
    uid = event.sender_id
    if uid not in login_state or event.raw_text.startswith("/"):
        return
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
            return await event.respond(f"خطا: {e}")
        st["phone"] = phone
        st["hash"] = sent.phone_code_hash
        st["phase"] = "code"
        return await event.respond("کدی که توی تلگرام برات اومد را بفرست:")

    if st["phase"] == "code":
        code = event.raw_text.strip()
        try:
            await client.sign_in(st["phone"], code, phone_code_hash=st["hash"])
        except SessionPasswordNeededError:
            login_state.pop(uid, None)
            await client.disconnect()
            return await event.respond("این اکانت رمز دومرحله‌ای (2FA) داره؛ فعلاً پشتیبانی نمی‌شه.")
        except PhoneCodeInvalidError:
            return await event.respond("کد اشتباهه. دوباره بفرست:")
        except Exception as e:
            login_state.pop(uid, None)
            await client.disconnect()
            return await event.respond(f"خطا: {e}")

        session_str = client.session.save()
        await client.disconnect()
        login_state.pop(uid, None)
        await event.respond(
            "✅ وارد شدی. این session همین اکانته (فعلاً فقط تستیه و جایی ذخیره نمی‌شه):\n"
            f"`{session_str}`"
        )


async def web_server():   # برای Web Service رندر
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="ok"))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000))).start()

async def main():
    global owner_id
    await web_server()
    await user.connect()
    if not await user.is_user_authorized():
        raise SystemExit("SESSION_STRING معتبر نیست")
    owner_id = (await user.get_me()).id
    await bot.start(bot_token=BOT_TOKEN)
    await user.get_dialogs()
    await asyncio.gather(user.run_until_disconnected(), bot.run_until_disconnected())

asyncio.run(main())
