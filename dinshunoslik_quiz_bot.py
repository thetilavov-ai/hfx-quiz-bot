import asyncio
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import random
from pathlib import Path
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Poll, Update
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    PollAnswerHandler,
)

BOT_TOKEN = "9100203566:AAF5Bmcv_6sN6vU1zKWDgYhN13hkjBftwyc"
QUESTIONS_FILE = Path("questions.json")
STATS_FILE = Path("stats.json")
CHUNK_SIZE = 50


def load_questions() -> list[dict]:
    if not QUESTIONS_FILE.exists():
        return []
    with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def load_stats() -> dict:
    if not STATS_FILE.exists():
        return {}
    try:
        with open(STATS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_stats(stats: dict) -> None:
    with open(STATS_FILE, "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)


def get_user_stats(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> dict:
    all_stats: dict = context.bot_data.setdefault("all_stats", load_stats())
    key = str(user_id)
    if key not in all_stats:
        all_stats[key] = {
            "total_answered": 0,
            "correct": 0,
            "wrong": 0,
            "completed_quizzes": 0,
            "stopped_quizzes": 0,
        }
    return all_stats[key]


def get_chunks(
    questions: list[dict], chunk_size: int = CHUNK_SIZE
) -> list[tuple[int, int, int, list[dict]]]:
    total = len(questions)
    chunks = []
    num_chunks = math.ceil(total / chunk_size)
    for idx in range(num_chunks):
        start_i = idx * chunk_size
        end_i = min((idx + 1) * chunk_size, total)
        chunks.append((idx, start_i + 1, end_i, questions[start_i:end_i]))
    return chunks


def build_sections_keyboard(questions: list[dict]) -> InlineKeyboardMarkup:
    chunks = get_chunks(questions)
    rows = []
    current_row = []
    for idx, start_n, end_n, _ in chunks:
        btn = InlineKeyboardButton(
            text=f"{idx + 1}-bo'lim ({start_n}-{end_n})",
            callback_data=f"start_chunk:{idx}",
        )
        current_row.append(btn)
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)

    if questions:
        rows.append([
            InlineKeyboardButton(
                text=f"🎲 Barchasi aralash ({len(questions)} ta)",
                callback_data="start_chunk:all",
            )
        ])
    return InlineKeyboardMarkup(rows)


def format_summary_text(
    title: str,
    answered: int,
    total_in_quiz: int,
    correct: int,
    wrong: int,
    stopped_early: bool = False,
) -> str:
    percent = round((correct / answered) * 100, 1) if answered else 0
    header = "🛑 <b>Test to'xtatildi!</b>" if stopped_early else "✅ <b>Test yakunlandi!</b>"
    return (
        f"{header}\n"
        f"📌 Bo'lim: <b>{title}</b>\n"
        f"📝 Javob berilgan: <b>{answered} / {total_in_quiz}</b>\n"
        f"✔️ To'g'ri javoblar: <b>{correct}</b>\n"
        f"❌ Noto'g'ri javoblar: <b>{wrong}</b>\n"
        f"📊 Aniqlik: <b>{percent}%</b>\n\n"
        f"Statistika: /stats | Qayta boshlash: /start"
    )


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    questions = load_questions()
    if not questions:
        await update.message.reply_text(
            "⚠️ `questions.json` topilmadi yoki bo'sh. Avval `parse_questions.py` orqali yarating."
        )
        return

    await update.message.reply_text(
        f"📚 <b>Dinshunoslik Quiz Poll Bot</b>\n"
        f"Jami savollar: <b>{len(questions)} ta</b> (har bo'limda <b>{CHUNK_SIZE} ta</b> savol)\n\n"
        f"Buyruqlar:\n"
        f"• /start — bo'lim tanlash\n"
        f"• /stop — joriy testni to'xtatish va natijani ko'rish\n"
        f"• /stats — umumiy va joriy statistika\n\n"
        f"Bo'limni tanlang:",
        reply_markup=build_sections_keyboard(questions),
        parse_mode="HTML",
    )


async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    sessions: dict[int, dict] = context.bot_data.setdefault("quiz_sessions", {})
    session = sessions.pop(user.id, None)

    if not session:
        await update.message.reply_text(
            "ℹ️ Hozir faol test yo'q. Yangi test boshlash uchun /start bosing."
        )
        return

    # Remove active poll mapping if still open
    poll_map: dict[str, tuple[int, int]] = context.bot_data.get("poll_map", {})
    active_poll_id = session.get("active_poll_id")
    if active_poll_id:
        poll_map.pop(active_poll_id, None)

    u_stats = get_user_stats(context, user.id)
    u_stats["stopped_quizzes"] += 1
    save_stats(context.bot_data["all_stats"])

    answered = session["current"]
    total_in_quiz = len(session["items"])
    correct = session["correct"]
    wrong = answered - correct

    await update.message.reply_text(
        format_summary_text(
            title=session["title"],
            answered=answered,
            total_in_quiz=total_in_quiz,
            correct=correct,
            wrong=wrong,
            stopped_early=True,
        ),
        parse_mode="HTML",
    )


async def stop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Test to'xtatildi")

    user = update.effective_user
    sessions: dict[int, dict] = context.bot_data.setdefault("quiz_sessions", {})
    session = sessions.pop(user.id, None)

    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except Exception:
        pass

    if not session:
        await query.message.reply_text("ℹ️ Faol test topilmadi. /start bosing.")
        return

    poll_map: dict[str, tuple[int, int]] = context.bot_data.get("poll_map", {})
    active_poll_id = session.get("active_poll_id")
    if active_poll_id:
        poll_map.pop(active_poll_id, None)

    u_stats = get_user_stats(context, user.id)
    u_stats["stopped_quizzes"] += 1
    save_stats(context.bot_data["all_stats"])

    answered = session["current"]
    total_in_quiz = len(session["items"])
    correct = session["correct"]
    wrong = answered - correct

    await query.message.reply_text(
        format_summary_text(
            title=session["title"],
            answered=answered,
            total_in_quiz=total_in_quiz,
            correct=correct,
            wrong=wrong,
            stopped_early=True,
        ),
        parse_mode="HTML",
    )


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    u_stats = get_user_stats(context, user.id)
    sessions: dict[int, dict] = context.bot_data.get("quiz_sessions", {})
    active_session = sessions.get(user.id)

    total_ans = u_stats["total_answered"]
    correct = u_stats["correct"]
    wrong = u_stats["wrong"]
    overall_pct = round((correct / total_ans) * 100, 1) if total_ans else 0

    lines = [
        "📊 <b>Sizning statistikangiz</b>\n",
        f"📝 Jami ishlangan savollar: <b>{total_ans} ta</b>",
        f"✔️ To'g'ri javoblar: <b>{correct} ta</b>",
        f"❌ Noto'g'ri javoblar: <b>{wrong} ta</b>",
        f"🎯 Umumiy aniqlik: <b>{overall_pct}%</b>",
        f"🏁 Yakunlangan testlar: <b>{u_stats['completed_quizzes']} ta</b>",
        f"🛑 To'xtatilgan testlar: <b>{u_stats['stopped_quizzes']} ta</b>",
    ]

    if active_session:
        cur_ans = active_session["current"]
        cur_tot = len(active_session["items"])
        cur_cor = active_session["correct"]
        cur_wro = cur_ans - cur_cor
        cur_pct = round((cur_cor / cur_ans) * 100, 1) if cur_ans else 0
        lines.extend([
            "\n▶️ <b>Joriy faol test:</b>",
            f"• Bo'lim: <b>{active_session['title']}</b>",
            f"• Progress: <b>{cur_ans} / {cur_tot}</b>",
            f"• To'g'ri / Noto'g'ri: <b>{cur_cor}</b> / <b>{cur_wro}</b> ({cur_pct}%)",
            "• To'xtatish uchun: /stop",
        ])

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def send_next_poll(
    chat_id: int, user_id: int, context: ContextTypes.DEFAULT_TYPE
) -> None:
    sessions: dict[int, dict] = context.bot_data.setdefault("quiz_sessions", {})
    session = sessions.get(user_id)
    if not session:
        return

    idx = session["current"]
    items = session["items"]
    total = len(items)

    if idx >= total:
        u_stats = get_user_stats(context, user_id)
        u_stats["completed_quizzes"] += 1
        save_stats(context.bot_data["all_stats"])

        correct_cnt = session["correct"]
        wrong_cnt = total - correct_cnt

        await context.bot.send_message(
            chat_id=chat_id,
            text=format_summary_text(
                title=session["title"],
                answered=total,
                total_in_quiz=total,
                correct=correct_cnt,
                wrong=wrong_cnt,
                stopped_early=False,
            ),
            parse_mode="HTML",
        )
        sessions.pop(user_id, None)
        return

    q_obj = items[idx]
    opts = [str(o).strip() for o in q_obj["options"]]
    random.shuffle(opts)

    correct_text = str(q_obj["correct"]).strip()
    try:
        correct_idx = opts.index(correct_text)
    except ValueError:
        correct_idx = 0

    question_header = f"[{idx + 1}/{total}] {q_obj['question']}"
    poll_question = (
        question_header[:297] + "..."
        if len(question_header) > 300
        else question_header
    )
    poll_options = [
        (opt[:97] + "..." if len(opt) > 100 else opt) for opt in opts[:10]
    ]

    poll_msg = await context.bot.send_poll(
        chat_id=chat_id,
        question=poll_question,
        options=poll_options,
        type=Poll.QUIZ,
        correct_option_id=correct_idx,
        is_anonymous=False,
    )

    session["active_poll_id"] = poll_msg.poll.id
    poll_map: dict[str, tuple[int, int]] = context.bot_data.setdefault("poll_map", {})
    poll_map[poll_msg.poll.id] = (user_id, correct_idx)


async def start_chunk_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    if not data.startswith("start_chunk:"):
        return

    chunk_key = data.split(":", 1)[1]
    questions = load_questions()
    if not questions:
        await query.message.reply_text("⚠️ Savollar bazasi bo'sh.")
        return

    if chunk_key == "all":
        selected = list(questions)
        title = f"Barchasi aralash ({len(selected)} ta)"
    else:
        c_idx = int(chunk_key)
        chunks = get_chunks(questions)
        if c_idx < 0 or c_idx >= len(chunks):
            await query.message.reply_text("Noto'g'ri bo'lim tanlandi.")
            return
        _, start_n, end_n, selected = chunks[c_idx]
        selected = list(selected)
        title = f"{c_idx + 1}-bo'lim ({start_n}–{end_n})"

    random.shuffle(selected)

    user = update.effective_user
    chat = update.effective_chat
    sessions: dict[int, dict] = context.bot_data.setdefault("quiz_sessions", {})
    sessions[user.id] = {
        "chat_id": chat.id,
        "title": title,
        "items": selected,
        "current": 0,
        "correct": 0,
        "active_poll_id": None,
    }

    stop_kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(text="🛑 Testni to'xtatish", callback_data="stop_quiz")]
    ])

    await query.message.reply_text(
        f"▶️ <b>{title}</b> boshlandi!\n"
        f"Testni to'xtatish uchun /stop bosing yoki quyidagi tugmani ishlating.",
        reply_markup=stop_kb,
        parse_mode="HTML",
    )
    await send_next_poll(chat.id, user.id, context)


async def poll_answer_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    answer = update.poll_answer
    if not answer or not answer.option_ids:
        return

    poll_map: dict[str, tuple[int, int]] = context.bot_data.get("poll_map", {})
    mapped = poll_map.pop(answer.poll_id, None)
    if not mapped:
        return

    user_id, correct_idx = mapped
    sessions: dict[int, dict] = context.bot_data.get("quiz_sessions", {})
    session = sessions.get(user_id)
    if not session:
        return

    session["active_poll_id"] = None
    chosen_idx = answer.option_ids[0]
    is_correct = chosen_idx == correct_idx

    u_stats = get_user_stats(context, user_id)
    u_stats["total_answered"] += 1
    if is_correct:
        session["correct"] += 1
        u_stats["correct"] += 1
    else:
        u_stats["wrong"] += 1
    save_stats(context.bot_data["all_stats"])

    session["current"] += 1

    await asyncio.sleep(0.8)
    await send_next_poll(session["chat_id"], user_id, context)


def main() -> None:
    start_health_server()
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CallbackQueryHandler(start_chunk_callback, pattern=r"^start_chunk:"))
    app.add_handler(CallbackQueryHandler(stop_callback, pattern=r"^stop_quiz$"))
    app.add_handler(PollAnswerHandler(poll_answer_handler))
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        pass


def start_health_server() -> None:
    port = int(os.environ.get("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def main() -> None:
    start_health_server()
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CallbackQueryHandler(start_chunk_callback, pattern=r"^start_chunk:"))
    app.add_handler(CallbackQueryHandler(stop_callback, pattern=r"^stop_quiz$"))
    app.add_handler(PollAnswerHandler(poll_answer_handler))

    print("Quiz Poll bot ishga tushdi...")
    app.run_polling()
if __name__ == "__main__":
    main()
