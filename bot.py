import asyncio
import json
import logging
import os
import random
from datetime import datetime
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    PollAnswerHandler,
    ContextTypes,
    filters,
)

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN", "9140366124:AAGU9I8o4hzplpPqC7QmzEcKz6KiKZVM7GM")
QUESTIONS_FILE = "hfx_mcq_3_sections.json"
STATE_FILE = "poll_user_state.json"

raw_admin_ids = os.getenv("ADMIN_IDS", "6792311422")
ADMIN_IDS = {
    int(x.strip()) for x in raw_admin_ids.split(",") if x.strip().isdigit()
}

with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
    ALL_QUESTIONS = json.load(f)

Q_MAP = {q["id"]: q for q in ALL_QUESTIONS}

RANGES = {
    "1–38": {
        "label": "1–38",
        "title": "1-bo'lim (1–38)",
        "questions": [q for q in ALL_QUESTIONS if 1 <= q["id"] <= 38],
    },
    "39–76": {
        "label": "39–76",
        "title": "2-bo'lim (39–76)",
        "questions": [q for q in ALL_QUESTIONS if 39 <= q["id"] <= 76],
    },
    "77–113": {
        "label": "77–113",
        "title": "3-bo'lim (77–113)",
        "questions": [q for q in ALL_QUESTIONS if 77 <= q["id"] <= 113],
    },
    "1–113": {
        "label": "1–113",
        "title": "Barcha savollar (1–113)",
        "questions": list(ALL_QUESTIONS),
    },
}


def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("sessions", {})
                data.setdefault("known_users", {})
                return data
    return {"sessions": {}, "known_users": {}}


def save_state(state: dict) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            ["1–38", "39–76"],
            ["77–113", "1–113"],
            ["Statistika", "To'xtatish"],
        ],
        resize_keyboard=True,
    )


def shorten_option(text: str, max_len: int = 96) -> str:
    text = " ".join(text.split())
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


async def notify_admins_new_user(user, context: ContextTypes.DEFAULT_TYPE, is_new: bool) -> None:
    if not ADMIN_IDS or not user:
        return

    full_name = user.full_name or "Noma'lum"
    username = f"@{user.username}" if user.username else "yo'q"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    status_label = "🆕 *Yangi foydalanuvchi kirdi!*" if is_new else "🔁 *Foydalanuvchi botga qayta kirdi*"

    msg = (
        f"{status_label}\n"
        f"• Ism: *{full_name}*\n"
        f"• Username: {username}\n"
        f"• ID: `{user.id}`\n"
        f"• Vaqt: `{now_str}`"
    )

    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                chat_id=admin_id,
                text=msg,
                parse_mode="Markdown",
            )
        except Exception as exc:
            logging.warning(f"Adminga xabar yuborilmadi ({admin_id}): {exc}")


async def register_and_notify_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return

    user_id = str(user.id)
    state = load_state()
    known_users = state["known_users"]

    is_new = user_id not in known_users
    known_users[user_id] = {
        "id": user.id,
        "full_name": user.full_name or "",
        "username": user.username or "",
        "first_seen": known_users[user_id]["first_seen"] if not is_new else datetime.now().isoformat(),
        "last_seen": datetime.now().isoformat(),
    }
    save_state(state)

    if is_new:
        await notify_admins_new_user(user, context, is_new=True)


async def send_next_poll(chat_id: int, user_id: str, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = load_state()
    session = state["sessions"].get(user_id)
    if not session:
        return

    idx = session["index"]
    queue = session["queue"]
    total = len(queue)

    if idx >= total:
        correct = session["correct"]
        wrong = session["wrong"]
        pct = round((correct / total) * 100, 1) if total else 0
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                f"🏁 *Test yakunlandi!* [{session['range_label']}]\n"
                f"• To'g'ri javoblar: *{correct} / {total}*\n"
                f"• Xato javoblar: *{wrong}*\n"
                f"• Natija: *{pct}%*"
            ),
            reply_markup=main_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    q = Q_MAP[queue[idx]]
    prefix = f"[{session['range_label']} | {idx + 1}/{total}] "
    raw_question = q["question"]

    max_q_len = 295 - len(prefix)
    if len(raw_question) > max_q_len:
        raw_question = raw_question[: max_q_len - 1].rstrip() + "…"

    question_text = f"{prefix}{raw_question}"

    raw_options = [
        {"text": shorten_option(q["correct_answer"]), "is_correct": True},
        *[{"text": shorten_option(d), "is_correct": False} for d in q["distractors"]],
    ]

    seen = set()
    unique_options = []
    for opt in raw_options:
        key = opt["text"].lower()
        if key not in seen:
            seen.add(key)
            unique_options.append(opt)

    fallback_pool = [
        "Yuqoridagilarning barchasi",
        "Hech biri to'g'ri emas",
        "Faqat birinchi javob to'g'ri",
        "Ma'lumot ko'rsatilmagan",
    ]
    for fb in fallback_pool:
        if len(unique_options) >= 4:
            break
        if fb.lower() not in seen:
            seen.add(fb.lower())
            unique_options.append({"text": fb, "is_correct": False})

    unique_options = unique_options[:4]
    random.shuffle(unique_options)

    correct_option_id = next(i for i, o in enumerate(unique_options) if o["is_correct"])
    option_strings = [o["text"] for o in unique_options]

    poll_msg = await context.bot.send_poll(
        chat_id=chat_id,
        question=question_text,
        options=option_strings,
        type="quiz",
        correct_option_id=correct_option_id,
        is_anonymous=False,
    )

    session["active_poll_id"] = poll_msg.poll.id
    session["active_correct_id"] = correct_option_id
    save_state(state)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await register_and_notify_user(update, context)
    await update.message.reply_text(
        "Assalomu alaykum! **Hayot faoliyati xavfsizligi** fanidan Telegram Quiz  botga xush kelibsiz.\n\n"
        "Savollar haqiqiy **Telegram Quiz** so‘rovnoma ko‘rinishida yuboriladi.\n"
        "Oraliqni tanlang:\n"
        "• **1–38** (1-bo'lim)\n"
        "• **39–76** (2-bo'lim)\n"
        "• **77–113** (3-bo'lim)\n"
        "• **1–113** (Barcha savollar)",
        reply_markup=main_menu_keyboard(),
        parse_mode="Markdown",
    )


async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or user.id not in ADMIN_IDS:
        await update.message.reply_text("Bu buyruq faqat adminlar uchun.")
        return

    state = load_state()
    known_users = state["known_users"]
    total_users = len(known_users)

    recent_items = sorted(
        known_users.values(),
        key=lambda item: item.get("first_seen", ""),
        reverse=True,
    )[:10]

    lines = [f"👥 *Jami foydalanuvchilar soni:* *{total_users}*", "", "🆕 *Oxirgi 10 ta foydalanuvchi:*"]
    for item in recent_items:
        uname = f"@{item['username']}" if item.get("username") else "username yo'q"
        lines.append(f"• {item.get('full_name') or 'Noma’lum'} ({uname}) — `{item['id']}`")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def begin_session(update: Update, context: ContextTypes.DEFAULT_TYPE, range_key: str) -> None:
    await register_and_notify_user(update, context)
    user_id = str(update.effective_user.id)
    chat_id = update.effective_chat.id
    state = load_state()

    cfg = RANGES[range_key]
    pool = list(cfg["questions"])
    random.shuffle(pool)

    state["sessions"][user_id] = {
        "chat_id": chat_id,
        "range_label": cfg["label"],
        "queue": [q["id"] for q in pool],
        "index": 0,
        "correct": 0,
        "wrong": 0,
        "active_poll_id": None,
        "active_correct_id": None,
    }
    save_state(state)
    await send_next_poll(chat_id=chat_id, user_id=user_id, context=context)


async def handle_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    answer = update.poll_answer
    if not answer or not answer.user:
        return

    user_id = str(answer.user.id)
    state = load_state()
    session = state["sessions"].get(user_id)

    if not session or answer.poll_id != session.get("active_poll_id"):
        return

    chosen = answer.option_ids[0] if answer.option_ids else None
    if chosen is not None:
        if chosen == session.get("active_correct_id"):
            session["correct"] += 1
        else:
            session["wrong"] += 1

    session["index"] += 1
    session["active_poll_id"] = None
    chat_id = session["chat_id"]
    save_state(state)

    await send_next_poll(chat_id=chat_id, user_id=user_id, context=context)


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = str(update.effective_user.id)
    session = load_state()["sessions"].get(user_id)
    if not session:
        await update.message.reply_text("Sizda hali test statistikasi yo'q.", reply_markup=main_menu_keyboard())
        return

    answered = session["correct"] + session["wrong"]
    total = len(session["queue"])
    pct = round((session["correct"] / answered) * 100, 1) if answered else 0
    await update.message.reply_text(
        f"📊 *Statistika* [{session['range_label']}]:\n"
        f"• Ishlangan savollar: *{answered} / {total}*\n"
        f"• To'g'ri: *{session['correct']}*\n"
        f"• Xato: *{session['wrong']}*\n"
        f"• Aniqlik: *{pct}%*",
        reply_markup=main_menu_keyboard(),
        parse_mode="Markdown",
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await register_and_notify_user(update, context)
    text = (update.message.text or "").strip()
    user_id = str(update.effective_user.id)

    if text in RANGES:
        await begin_session(update, context, text)
        return
    if text == "Statistika":
        await stats_cmd(update, context)
        return
    if text == "To'xtatish":
        state = load_state()
        if user_id in state["sessions"]:
            del state["sessions"][user_id]
            save_state(state)
        await update.message.reply_text("Test to'xtatildi.", reply_markup=main_menu_keyboard())
        return

    await update.message.reply_text(
        "Test boshlash uchun menyudan savollar oralig'ini tanlang (masalan: `1–38`, `39–76`, `77–113`, `1–113`).",
        reply_markup=main_menu_keyboard(),
        parse_mode="Markdown",
    )
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        return


import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        return


def start_health_server() -> None:
    port = int(os.environ.get("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), _HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logging.info(f"HTTP health server listening on 0.0.0.0:{port}")

def main() -> None:
    if not TOKEN or TOKEN == "YOUR_BOT_TOKEN_HERE":
        raise RuntimeError("BOT_TOKEN muhit o'zgaruvchisini kiriting!")

    start_health_server()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(PollAnswerHandler(handle_poll_answer))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("Telegram Quiz (Poll) bot ishga tushdi...")
    app.run_polling()


if __name__ == "__main__":
    main()
