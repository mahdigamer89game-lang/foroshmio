import os
import math
import html
import sqlite3
import asyncio
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from telegram import (
    Update,
    InlineKeyboardButton as Btn,
    InlineKeyboardMarkup as Markup,
    ReplyKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ============================ تنظیمات ============================
BOT_TOKEN ="8985946672:AAF0hT_J1ZfeojFCHT1tU02tZsP4zrDVd8k"
ADMIN_ID = 1713081033
DB_PATH = os.environ.get("DB_PATH", "bot.db")

CARD_NUMBER = "5047061673513814"
CARD_OWNER = "صادقی"

TOPUP_MIN = 20_000
TOPUP_MAX = 5_000_000

# قیمت = مقدار (میلیون) × نرخ × PRICE_MULTIPLIER
# اگر نرخ‌ها را مثلاً 0.5 وارد می‌کنی و می‌خواهی 500 تومان حساب شود، این را 1000 بگذار.
PRICE_MULTIPLIER = 1

PER_PAGE = 10

# (عنوان، حداقل شامل، حداکثر غیرشامل)
GROUPS = [
    ("کمتر از ۱۰۰ میلیون", 0, 100),
    ("بیشتر از ۱۰۰ میلیون", 100, 500),
    ("بیشتر از ۵۰۰ میلیون", 500, 1000),
    ("بیشتر از ۱ میلیارد", 1000, None),
]

BTN_BUY = "خرید میوپوینت"
BTN_WALLET = "کیف پول"
BTN_SUPPORT = "پشتیبانی"
BTN_ADMIN = "پنل ادمین"
MENU_BUTTONS = {BTN_BUY, BTN_WALLET, BTN_SUPPORT, BTN_ADMIN}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")

# ============================ دیتابیس ============================
conn = sqlite3.connect(DB_PATH, check_same_thread=False)
conn.row_factory = sqlite3.Row


def run(sql, args=()):
    cur = conn.execute(sql, args)
    conn.commit()
    return cur


run(
    """CREATE TABLE IF NOT EXISTS users(
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        full_name TEXT,
        balance INTEGER NOT NULL DEFAULT 0,
        joined INTEGER NOT NULL
    )"""
)
run("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")
run(
    """CREATE TABLE IF NOT EXISTS orders(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, amount REAL, price INTEGER, card TEXT,
        status TEXT NOT NULL DEFAULT 'pending', created INTEGER
    )"""
)
run(
    """CREATE TABLE IF NOT EXISTS topups(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, amount INTEGER,
        status TEXT NOT NULL DEFAULT 'pending', created INTEGER
    )"""
)


def upsert_user(u):
    row = run("SELECT user_id FROM users WHERE user_id=?", (u.id,)).fetchone()
    if row:
        run(
            "UPDATE users SET username=?, full_name=? WHERE user_id=?",
            (u.username, u.full_name, u.id),
        )
    else:
        run(
            "INSERT INTO users(user_id, username, full_name, balance, joined) VALUES(?,?,?,?,?)",
            (u.id, u.username, u.full_name, 0, int(time.time())),
        )


def get_balance(uid):
    row = run("SELECT balance FROM users WHERE user_id=?", (uid,)).fetchone()
    return row["balance"] if row else 0


def add_balance(uid, amount):
    run("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, uid))


def deduct_balance(uid, amount):
    cur = run(
        "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
        (amount, uid, amount),
    )
    return cur.rowcount == 1


def get_rate(idx):
    row = run("SELECT value FROM settings WHERE key=?", (f"rate_{idx}",)).fetchone()
    return float(row["value"]) if row else None


def set_rate(idx, value):
    run(
        "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (f"rate_{idx}", str(value)),
    )


# ============================ ابزارها ============================
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def norm(text):
    return text.translate(_DIGITS).replace(",", "").replace("٬", "").replace("٫", ".").strip()


def parse_number(text):
    try:
        v = float(norm(text))
        if math.isfinite(v):
            return v
    except ValueError:
        pass
    return None


def fmt(n):
    if isinstance(n, float) and not n.is_integer():
        return f"{n:,.2f}"
    return f"{int(n):,}"


def esc(s):
    return html.escape(str(s or ""))


def who(row_or_user):
    """نام نمایشی کاربر برای پیام ادمین."""
    username = getattr(row_or_user, "username", None)
    if username:
        return "@" + username
    name = getattr(row_or_user, "full_name", None) or "بدون نام"
    return name


def is_admin(uid):
    return uid == ADMIN_ID


def main_menu(uid):
    rows = [[BTN_BUY, BTN_WALLET], [BTN_SUPPORT]]
    if is_admin(uid):
        rows.append([BTN_ADMIN])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def clear_state(context):
    context.user_data.pop("state", None)


def range_error(idx):
    _, lo, hi = GROUPS[idx]
    if idx == 0:
        return "عدد باید کمتر از ۱۰۰ باشد. دوباره وارد کنید:"
    if hi is None:
        return f"عدد باید بیشتر از {lo} (یا مساوی آن) باشد. دوباره وارد کنید:"
    return f"عدد باید بین {lo} تا {hi} باشد. دوباره وارد کنید:"


def in_range(idx, x):
    _, lo, hi = GROUPS[idx]
    if x <= 0:
        return False
    if idx == 0:
        return x < hi
    if hi is None:
        return x >= lo
    return lo <= x < hi


async def safe_send(bot, chat_id, text, **kw):
    try:
        await bot.send_message(chat_id, text, **kw)
        return True
    except Exception as e:  # کاربر ربات را بلاک کرده یا ...
        log.warning("send to %s failed: %s", chat_id, e)
        return False


# ============================ /start و منو ============================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    upsert_user(update.effective_user)
    clear_state(context)
    await update.message.reply_text(
        "سلام! به ربات خوش آمدید 👋\nیکی از گزینه‌های زیر را انتخاب کنید:",
        reply_markup=main_menu(update.effective_user.id),
    )


async def admin_panel_markup():
    return Markup(
        [
            [Btn("📢 پیام همگانی", callback_data="adm:bc")],
            [Btn("👥 لیست کاربران", callback_data="adm:users:0")],
            [Btn("💰 قیمت میو", callback_data="adm:prices")],
        ]
    )


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    user = update.effective_user
    uid = user.id
    text = (msg.text or "").strip()
    upsert_user(user)

    # ---- دکمه‌های منو (هر کدام وضعیت قبلی را لغو می‌کنند) ----
    if text in MENU_BUTTONS:
        clear_state(context)
        context.user_data.pop("buy", None)

        if text == BTN_BUY:
            rows = [
                [Btn(GROUPS[i][0], callback_data=f"buy:{i}")] for i in range(len(GROUPS))
            ]
            await msg.reply_text("مقدار خرید را انتخاب کنید:", reply_markup=Markup(rows))
        elif text == BTN_WALLET:
            await msg.reply_text(
                f"موجودی کیف پول شما: {fmt(get_balance(uid))} تومان",
                reply_markup=Markup([[Btn("شارژ کیف پول", callback_data="charge")]]),
            )
        elif text == BTN_SUPPORT:
            context.user_data["state"] = ("support",)
            await msg.reply_text(
                "شما در حال ارسال پیام به پشتیبانی هستید.\n"
                "لطفاً متن خود را ارسال کنید (پیام شما به ادمین ارسال خواهد شد)."
            )
        elif text == BTN_ADMIN:
            if not is_admin(uid):
                return
            await msg.reply_text("پنل ادمین:", reply_markup=await admin_panel_markup())
        return

    state = context.user_data.get("state")
    if not state:
        await msg.reply_text("لطفاً از منو استفاده کنید.", reply_markup=main_menu(uid))
        return
    kind = state[0]

    # ---------------- خرید: دریافت مقدار ----------------
    if kind == "buy_amount":
        idx = state[1]
        x = parse_number(text)
        if x is None or not in_range(idx, x):
            await msg.reply_text(range_error(idx))
            return
        rate = get_rate(idx)
        if rate is None:
            clear_state(context)
            await msg.reply_text("قیمت این بخش هنوز تنظیم نشده است. بعداً امتحان کنید.")
            return
        price = max(1, math.ceil(x * rate * PRICE_MULTIPLIER))
        context.user_data["buy"] = {"amount": x, "price": price}
        context.user_data["state"] = ("buy_card",)
        await msg.reply_text(
            f"مقدار: {fmt(x)} میلیون\nقیمت: {fmt(price)} تومان\n\n"
            "شماره کارت بانک میوی خود را وارد کنید:"
        )
        return

    # ---------------- خرید: دریافت شماره کارت ----------------
    if kind == "buy_card":
        card = norm(text).replace(" ", "").replace("-", "")
        if not (card.isdigit() and len(card) == 12):
            await msg.reply_text("شماره کارت میوی باید ۱۲ رقم باشد. دوباره وارد کنید:")
            return
        buy = context.user_data.get("buy")
        if not buy:
            clear_state(context)
            await msg.reply_text("سفارش منقضی شد. دوباره از «خرید میوپوینت» شروع کنید.")
            return
        buy["card"] = card
        clear_state(context)
        await msg.reply_text(
            f"مقدار: {fmt(buy['amount'])} میلیون\n"
            f"قیمت: {fmt(buy['price'])} تومان\n"
            f"شماره کارت میوی: {card}",
            reply_markup=Markup([[Btn("پرداخت با کیف پول", callback_data="paywallet")]]),
        )
        return

    # ---------------- شارژ: دریافت مبلغ ----------------
    if kind == "topup_amount":
        x = parse_number(text)
        if x is None or not x.is_integer() or not (TOPUP_MIN <= x <= TOPUP_MAX):
            await msg.reply_text("لطفاً یک عدد بین ۲۰ هزار تا ۵ میلیون وارد کنید.")
            return
        amount = int(x)
        context.user_data["topup_amount"] = amount
        clear_state(context)
        await msg.reply_text(
            f"شماره کارت: <code>{CARD_NUMBER}</code>\n"
            f"نام صاحب کارت: {CARD_OWNER}\n"
            f"مبلغ به تومان: <code>{amount}</code>\n"
            f"مبلغ به ریال: <code>{amount * 10}</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=Markup([[Btn("پرداخت کردم، ارسال رسید", callback_data="paid")]]),
        )
        return

    # ---------------- پشتیبانی: پیام کاربر ----------------
    if kind == "support":
        clear_state(context)
        body = (
            "📩 <b>پیام پشتیبانی</b>\n\n"
            f"از: {esc(who(user))}\n"
            f"آیدی عددی: <code>{uid}</code>\n\n"
            f"{esc(text)}"
        )
        await safe_send(
            context.bot,
            ADMIN_ID,
            body,
            parse_mode=ParseMode.HTML,
            reply_markup=Markup([[Btn("پاسخ دادن", callback_data=f"sup:reply:{uid}")]]),
        )
        await msg.reply_text("پیام شما برای پشتیبانی ارسال شد ✅")
        return

    # ====================== بخش‌های ادمین ======================
    if not is_admin(uid):
        clear_state(context)
        return

    if kind == "admin_reply":
        target = state[1]
        clear_state(context)
        ok = await safe_send(context.bot, target, f"💬 پاسخ پشتیبانی:\n\n{text}")
        await msg.reply_text("پاسخ ارسال شد ✅" if ok else "ارسال نشد (کاربر ربات را بلاک کرده).")
        return

    if kind == "broadcast":
        clear_state(context)
        ids = [r["user_id"] for r in run("SELECT user_id FROM users").fetchall()]
        await msg.reply_text(f"در حال ارسال برای {len(ids)} کاربر...")
        sent = failed = 0
        for target in ids:
            if await safe_send(context.bot, target, text):
                sent += 1
            else:
                failed += 1
            await asyncio.sleep(0.05)
        await msg.reply_text(f"پیام همگانی تمام شد.\nموفق: {sent}\nناموفق: {failed}")
        return

    if kind == "admin_price":
        idx = state[1]
        x = parse_number(text)
        if x is None or x <= 0:
            await msg.reply_text("لطفاً یک عدد معتبر (بزرگ‌تر از صفر) وارد کنید:")
            return
        clear_state(context)
        set_rate(idx, x)
        await msg.reply_text(f"قیمت «{GROUPS[idx][0]}» روی {x} تنظیم شد ✅")
        return

    if kind in ("usr_add", "usr_sub"):
        target = state[1]
        x = parse_number(text)
        if x is None or not x.is_integer() or x <= 0:
            await msg.reply_text("لطفاً یک عدد صحیح معتبر (تومان) وارد کنید:")
            return
        amount = int(x)
        clear_state(context)
        if kind == "usr_add":
            add_balance(target, amount)
            await safe_send(
                context.bot, target, f"موجودی کیف پول شما {fmt(amount)} تومان افزایش یافت ✅"
            )
            await msg.reply_text(
                f"{fmt(amount)} تومان اضافه شد. موجودی جدید: {fmt(get_balance(target))} تومان"
            )
        else:
            if not deduct_balance(target, amount):
                await msg.reply_text(
                    f"موجودی کاربر کافی نیست (موجودی: {fmt(get_balance(target))} تومان)."
                )
                return
            await safe_send(
                context.bot, target, f"مبلغ {fmt(amount)} تومان از کیف پول شما کسر شد."
            )
            await msg.reply_text(
                f"{fmt(amount)} تومان کسر شد. موجودی جدید: {fmt(get_balance(target))} تومان"
            )
        return

    if kind == "usr_msg":
        target = state[1]
        clear_state(context)
        ok = await safe_send(context.bot, target, text)
        await msg.reply_text("پیام ارسال شد ✅" if ok else "ارسال نشد (کاربر ربات را بلاک کرده).")
        return


# ============================ دریافت عکس رسید ============================
async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    user = update.effective_user
    state = context.user_data.get("state")
    if not state or state[0] != "receipt":
        return
    amount = context.user_data.get("topup_amount")
    if not amount:
        clear_state(context)
        await msg.reply_text("درخواست شارژ منقضی شد. دوباره از «کیف پول» شروع کنید.")
        return

    clear_state(context)
    context.user_data.pop("topup_amount", None)
    tid = run(
        "INSERT INTO topups(user_id, amount, created) VALUES(?,?,?)",
        (user.id, amount, int(time.time())),
    ).lastrowid

    caption = (
        "🧾 <b>رسید شارژ کیف پول</b>\n\n"
        f"مبلغ: {fmt(amount)} تومان\n"
        f"خریدار: {esc(who(user))}\n"
        f"آیدی عددی: <code>{user.id}</code>"
    )
    try:
        await context.bot.send_photo(
            ADMIN_ID,
            msg.photo[-1].file_id,
            caption=caption,
            parse_mode=ParseMode.HTML,
            reply_markup=Markup(
                [
                    [
                        Btn("✅ تایید", callback_data=f"top:ok:{tid}"),
                        Btn("❌ رد", callback_data=f"top:no:{tid}"),
                    ]
                ]
            ),
        )
    except Exception as e:
        log.error("send receipt failed: %s", e)
        await msg.reply_text("ارسال رسید ناموفق بود، دوباره تلاش کنید.")
        return
    await msg.reply_text("رسید شما برای ادمین ارسال شد، منتظر تایید باشید ⏳")


# ============================ دکمه‌های شیشه‌ای ============================
def users_page(page):
    total = run("SELECT COUNT(*) c FROM users").fetchone()["c"]
    pages = max(1, math.ceil(total / PER_PAGE))
    page = min(max(page, 0), pages - 1)
    rows = run(
        "SELECT * FROM users ORDER BY joined DESC LIMIT ? OFFSET ?",
        (PER_PAGE, page * PER_PAGE),
    ).fetchall()
    kb = []
    for r in rows:
        name = ("@" + r["username"]) if r["username"] else (r["full_name"] or "بدون نام")
        kb.append([Btn(f"{name} | {r['user_id']}", callback_data=f"usr:{r['user_id']}")])
    nav = []
    if page > 0:
        nav.append(Btn("⬅️ قبلی", callback_data=f"adm:users:{page - 1}"))
    if page < pages - 1:
        nav.append(Btn("بعدی ➡️", callback_data=f"adm:users:{page + 1}"))
    if nav:
        kb.append(nav)
    text = f"لیست کاربران ({total} نفر) - صفحه {page + 1} از {pages}:"
    return text, Markup(kb)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    data = q.data.split(":")
    action = data[0]

    admin_actions = {"top", "ord", "sup", "adm", "usr"}
    if action in admin_actions and not is_admin(uid):
        await q.answer("دسترسی ندارید.", show_alert=True)
        return
    await q.answer()
    upsert_user(q.from_user)

    # ---------------- انتخاب گروه خرید ----------------
    if action == "buy":
        idx = int(data[1])
        if get_rate(idx) is None:
            await q.message.reply_text("قیمت این بخش هنوز تنظیم نشده است.")
            return
        context.user_data["state"] = ("buy_amount", idx)
        context.user_data.pop("buy", None)
        await q.message.reply_text("مقداری که می‌خواهید را وارد کنید (به میلیون):")
        return

    # ---------------- پرداخت با کیف پول ----------------
    if action == "paywallet":
        buy = context.user_data.get("buy")
        if not buy or "card" not in buy:
            await q.message.reply_text("سفارش منقضی شد. دوباره از «خرید میوپوینت» شروع کنید.")
            return
        if not deduct_balance(uid, buy["price"]):
            await q.message.reply_text("موجودی کیف پول کافی نیست، اول کیف پولت را شارژ کن.")
            return
        context.user_data.pop("buy", None)
        oid = run(
            "INSERT INTO orders(user_id, amount, price, card, created) VALUES(?,?,?,?,?)",
            (uid, buy["amount"], buy["price"], buy["card"], int(time.time())),
        ).lastrowid
        await q.edit_message_reply_markup(reply_markup=None)
        await q.message.reply_text(
            f"مبلغ {fmt(buy['price'])} تومان از کیف پول شما کسر شد.\n"
            "سفارش شما ثبت شد، منتظر واریز باشید ⏳"
        )
        text = (
            "🛒 <b>سفارش جدید میوپوینت</b>\n\n"
            f"خریدار: {esc(who(q.from_user))}\n"
            f"آیدی عددی: <code>{uid}</code>\n"
            f"شماره کارت میوی: <code>{buy['card']}</code>\n"
            f"مقدار: {fmt(buy['amount'])} میلیون\n"
            f"مبلغ پرداخت‌شده: {fmt(buy['price'])} تومان"
        )
        await safe_send(
            context.bot,
            ADMIN_ID,
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=Markup(
                [
                    [
                        Btn("واریز شد", callback_data=f"ord:done:{oid}"),
                        Btn("واریز نشد", callback_data=f"ord:fail:{oid}"),
                    ],
                    [Btn("شماره کارت اشتباه است", callback_data=f"ord:card:{oid}")],
                ]
            ),
        )
        return

    # ---------------- نتیجه‌ی سفارش (ادمین) ----------------
    if action == "ord":
        decision, oid = data[1], int(data[2])
        order = run("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not order:
            return
        new_status = {"done": "done", "fail": "failed", "card": "bad_card"}[decision]
        cur = run(
            "UPDATE orders SET status=? WHERE id=? AND status='pending'", (new_status, oid)
        )
        if cur.rowcount == 0:
            await q.message.reply_text("این سفارش قبلاً بررسی شده است.")
            return
        buyer = order["user_id"]
        if decision == "done":
            await safe_send(context.bot, buyer, "میوپوینت شما واریز شد، ممنون از خرید شما 🌹")
            note = "✅ واریز شد"
        elif decision == "fail":
            await safe_send(context.bot, buyer, "میوپوینت شما واریز نشد.")
            note = "❌ واریز نشد"
        else:
            add_balance(buyer, order["price"])
            await safe_send(
                context.bot,
                buyer,
                "شماره کارت بانک میوی‌تان اشتباه است، موجودی به کیف پولتان برگشت "
                "و در صورت نیاز دوباره سفارش دهید.",
            )
            note = "↩️ شماره کارت اشتباه؛ موجودی برگشت داده شد"
        await q.edit_message_reply_markup(reply_markup=None)
        await q.message.reply_text(f"سفارش #{oid}: {note}")
        return

    # ---------------- شارژ کیف پول ----------------
    if action == "charge":
        context.user_data["state"] = ("topup_amount",)
        await q.message.reply_text(
            f"مبلغی که می‌خواهید شارژ کنید را وارد کنید "
            f"(حداقل ۲۰ هزار تومان و حداکثر ۵ میلیون)\nمثال: 50000"
        )
        return

    if action == "paid":
        if not context.user_data.get("topup_amount"):
            await q.message.reply_text("درخواست شارژ منقضی شد. دوباره از «کیف پول» شروع کنید.")
            return
        context.user_data["state"] = ("receipt",)
        await q.message.reply_text("لطفاً رسید خود را ارسال کنید (به صورت عکس).")
        return

    # ---------------- تایید / رد رسید (ادمین) ----------------
    if action == "top":
        decision, tid = data[1], int(data[2])
        row = run("SELECT * FROM topups WHERE id=?", (tid,)).fetchone()
        if not row:
            return
        new_status = "approved" if decision == "ok" else "rejected"
        cur = run(
            "UPDATE topups SET status=? WHERE id=? AND status='pending'", (new_status, tid)
        )
        if cur.rowcount == 0:
            await q.message.reply_text("این رسید قبلاً بررسی شده است.")
            return
        if decision == "ok":
            add_balance(row["user_id"], row["amount"])
            await safe_send(context.bot, row["user_id"], "رسید شما تایید شد ✅")
            note = f"✅ تایید شد (+{fmt(row['amount'])} تومان)"
        else:
            await safe_send(context.bot, row["user_id"], "رسید شما رد شد ❌")
            note = "❌ رد شد"
        await q.edit_message_reply_markup(reply_markup=None)
        await q.message.reply_text(f"رسید #{tid}: {note}")
        return

    # ---------------- پشتیبانی: پاسخ ادمین ----------------
    if action == "sup":
        target = int(data[2])
        context.user_data["state"] = ("admin_reply", target)
        await q.message.reply_text("متن خود را ارسال کنید:")
        return

    # ---------------- پنل ادمین ----------------
    if action == "adm":
        sub = data[1]
        if sub == "bc":
            context.user_data["state"] = ("broadcast",)
            await q.message.reply_text("متن خود را وارد کنید:")
        elif sub == "users":
            text, markup = users_page(int(data[2]))
            try:
                await q.edit_message_text(text, reply_markup=markup)
            except Exception:
                await q.message.reply_text(text, reply_markup=markup)
        elif sub == "prices":
            rows = []
            for i, (title, _, _) in enumerate(GROUPS):
                rate = get_rate(i)
                label = f"{title} (فعلی: {rate if rate is not None else 'تنظیم نشده'})"
                rows.append([Btn(label, callback_data=f"adm:price:{i}")])
            await q.message.reply_text("کدام بخش؟", reply_markup=Markup(rows))
        elif sub == "price":
            idx = int(data[2])
            context.user_data["state"] = ("admin_price", idx)
            await q.message.reply_text(f"«{GROUPS[idx][0]}»\nقیمت خود را وارد کنید:")
        return

    # ---------------- مدیریت کاربر ----------------
    if action == "usr":
        if len(data) == 2:
            target = int(data[1])
            r = run("SELECT * FROM users WHERE user_id=?", (target,)).fetchone()
            if not r:
                await q.message.reply_text("کاربر پیدا نشد.")
                return
            text = (
                f"👤 {esc(r['full_name'] or 'بدون نام')}\n"
                f"یوزرنیم: {('@' + esc(r['username'])) if r['username'] else '-'}\n"
                f"آیدی عددی: <code>{r['user_id']}</code>\n"
                f"موجودی: {fmt(r['balance'])} تومان"
            )
            await q.message.reply_text(
                text,
                parse_mode=ParseMode.HTML,
                reply_markup=Markup(
                    [
                        [
                            Btn("➕ اضافه کردن موجودی", callback_data=f"usr:add:{target}"),
                            Btn("➖ کسر موجودی", callback_data=f"usr:sub:{target}"),
                        ],
                        [Btn("✉️ ارسال پیام به کاربر", callback_data=f"usr:msg:{target}")],
                    ]
                ),
            )
        else:
            sub, target = data[1], int(data[2])
            if sub == "add":
                context.user_data["state"] = ("usr_add", target)
                await q.message.reply_text("مبلغ مورد نظر برای اضافه شدن (تومان) را وارد کنید:")
            elif sub == "sub":
                context.user_data["state"] = ("usr_sub", target)
                await q.message.reply_text("مبلغ مورد نظر برای کسر (تومان) را وارد کنید:")
            elif sub == "msg":
                context.user_data["state"] = ("usr_msg", target)
                await q.message.reply_text("متن پیام را ارسال کنید:")
        return


# ============================ سرور سلامت (اختیاری) ============================
def keep_alive():
    port = os.environ.get("PORT")
    if not port:
        return

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = HTTPServer(("0.0.0.0", int(port)), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


# ============================ اجرا ============================
def main():
    if not BOT_TOKEN:
        raise SystemExit("متغیر محیطی BOT_TOKEN تنظیم نشده است.")
    keep_alive()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot started")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
