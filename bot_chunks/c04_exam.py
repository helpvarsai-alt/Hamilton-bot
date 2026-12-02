import json, os, time, threading, sys, re, random
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

_state = {}

def _b(): return sys.modules['__main__'].bot

def get_db():
    try:
        return json.load(open("data/pyq_master.json"))
    except:
        return {"practice": {}, "practice_adv": {}, "papers": {}}

# AI solution prompt with 5-part structure
AI_SOLUTION_PROMPT = """Provide a concise solution in the following five parts:
1. **Process** – Step‑by‑step reasoning.
2. **Angle** – Key insight or trick.
3. **Shortcut** – Faster method if any.
4. **Generalize** – How the approach extends to similar problems.
5. **Formula** – Relevant formula(s) used."""

def start_practice(uid):
    state = _state[uid]
    db = get_db()
    # PYQs from practice_adv, AI questions from practice
    pyq_source = db.get("practice_adv", {})
    ai_source = db.get("practice", {})

    # Gather all PYQ entries
    pyq_list = []
    for subj, chapters in pyq_source.items():
        for ch, data in chapters.items():
            qs = data.get("normal", [])
            for q in qs:
                q["_meta"] = {"subj": subj, "ch": ch}
                pyq_list.append(q)

    # Gather all AI entries
    ai_list = []
    for subj, chapters in ai_source.items():
        for ch, data in chapters.items():
            qs = data.get("normal", [])
            for q in qs:
                q["_meta"] = {"subj": subj, "ch": ch}
                ai_list.append(q)

    selected = []
    selected += random.sample(pyq_list, min(6, len(pyq_list)))
    selected += random.sample(ai_list, min(4, len(ai_list)))
    random.shuffle(selected)

    if not selected:
        # No questions available yet: say so instead of "all questions complete".
        bot.send_message(uid, "🎯 Set your exam with /mode first, then open /exam to practise.",
                         parse_mode="HTML")
        state["active"] = False
        return

    state["qs"] = selected
    state["idx"] = 0
    state["active"] = True
    state["flow"] = False
    state["mode"] = "practice"
    try:
        _b().delete_message(uid, call.message.message_id)
    except:
        pass
    send_question(uid)

@bot.message_handler(commands=['exam'])
def cmd_exam(message):
    uid = message.chat.id
    _state[uid] = {"active": False}
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(InlineKeyboardButton("📖 Practice", callback_data="f_mode:practice"),
           InlineKeyboardButton("📝 Test", callback_data="f_mode:test"))
    kb.add(InlineKeyboardButton("🔍 PYQs", callback_data="f_mode:pyq"))
    _b().send_message(uid, "🎓 <b>Exam Center</b>\nSelect Mode:", parse_mode="HTML", reply_markup=kb)

@bot.callback_query_handler(func=lambda call: call.data.startswith('f_'))
def handle_buttons(call):
    try:
        _b().answer_callback_query(call.id)
    except:
        pass
    uid = call.from_user.id
    data = call.data
    if uid not in _state:
        _state[uid] = {}
    state = _state[uid]
    db = get_db()

    try:
        if data == "f_mode:pyq":
            state["mode"] = "pyq"
            kb = InlineKeyboardMarkup(row_width=1)
            kb.add(InlineKeyboardButton("📖 JEE Main Chapter-wise", callback_data="f_pyq_main"))
            kb.add(InlineKeyboardButton("📝 JEE Main Papers", callback_data="f_paper_main"))
            kb.add(InlineKeyboardButton("🔙 Back", callback_data="f_back"))
            _b().edit_message_text("🔍 <b>PYQ Explorer</b>", chat_id=uid,
                                   message_id=call.message.message_id, parse_mode="HTML", reply_markup=kb)

        elif data == "f_mode:practice":
            state["mode"] = "practice"
            start_practice(uid)

        elif data == "f_pyq_main":
            kb = InlineKeyboardMarkup(row_width=3)
            for s in ["Physics", "Chemistry", "Maths"]:
                kb.add(InlineKeyboardButton(s, callback_data=f"f_subj:{s}"))
            kb.add(InlineKeyboardButton("🔙 Back", callback_data="f_mode:pyq"))
            _b().edit_message_text("📚 <b>Select Subject:</b>", chat_id=uid,
                                   message_id=call.message.message_id, reply_markup=kb)

        elif data.startswith("f_subj:"):
            subj = data.split(":")[1]
            state["subj"] = subj
            source = db.get("practice_adv", {}) if state.get("mode") == "pyq" else db.get("practice", {})
            chs = list(source.get(subj, {}).keys())
            state["chs"] = chs
            kb = InlineKeyboardMarkup(row_width=1)
            for i, ch in enumerate(chs[:40]):
                kb.add(InlineKeyboardButton(ch[:40], callback_data=f"f_ch:{i}"))
            kb.add(InlineKeyboardButton("🔙 Back", callback_data="f_pyq_main"))
            _b().edit_message_text(f"📚 <b>{subj} Chapters:</b>", chat_id=uid,
                                   message_id=call.message.message_id, reply_markup=kb)

        elif data.startswith("f_ch:"):
            idx = int(data.split(":")[1])
            ch = state["chs"][idx]
            state["ch"] = ch
            source = db.get("practice_adv", {}) if state.get("mode") == "pyq" else db.get("practice", {})
            qs = source.get(state["subj"], {}).get(ch, {}).get("normal", [])
            count = len(qs)
            kb = InlineKeyboardMarkup(row_width=2)
            kb.add(InlineKeyboardButton(f"📝 Start ({count} Qs)", callback_data="f_start"))
            kb.add(InlineKeyboardButton("🌊 Flow", callback_data="f_flow"))
            kb.add(InlineKeyboardButton("🔙 Back", callback_data=f"f_subj:{state['subj']}"))
            _b().edit_message_text(f"📚 <b>{state['subj']} - {ch}</b>\n\nTotal Questions: {count}",
                                   chat_id=uid, message_id=call.message.message_id,
                                   parse_mode="HTML", reply_markup=kb)

        elif data in ["f_start", "f_flow"]:
            source = db.get("practice_adv", {}) if state.get("mode") == "pyq" else db.get("practice", {})
            qs = source.get(state["subj"], {}).get(state["ch"], {}).get("normal", [])
            if not qs:
                _b().answer_callback_query(call.id, "❌ No questions found in DB.", show_alert=True)
                return
            state["qs"] = qs
            state["idx"] = 0
            state["active"] = True
            state["flow"] = (data == "f_flow")
            try:
                _b().delete_message(uid, call.message.message_id)
            except:
                pass
            send_question(uid)

        elif data.startswith("f_ans:"):
            ans = int(data.split(":")[1])
            opts = state.get("options", [])
            ans_text = opts[ans] if 0 <= ans < len(opts) else f"Option {chr(65+ans)}"
            _b().answer_callback_query(call.id, f"Selected: {ans_text}")
            try:
                _b().delete_message(uid, call.message.message_id)
            except:
                pass
            timer_msg_id = state.get("timer_msg_id")
            if timer_msg_id:
                try:
                    _b().delete_message(uid, timer_msg_id)
                except:
                    pass
                state.pop("timer_msg_id", None)

            # Send solution if available (especially for practice/AI mode)
            current_q = state.get("qs", [])[state.get("idx", 0)]
            if state.get("mode") == "practice" and isinstance(current_q, dict) and "solution" in current_q:
                sol = current_q["solution"]
                _b().send_message(uid, f"🧠 <b>Solution:</b>\n{sol}", parse_mode="HTML")

            if state.get("flow"):
                state["idx"] += 1
                send_question(uid)

        elif data == "f_next":
            state["idx"] += 1
            try:
                _b().delete_message(uid, call.message.message_id)
            except:
                pass
            send_question(uid)

        elif data == "f_skip":
            state["idx"] += 1
            try:
                _b().delete_message(uid, call.message.message_id)
            except:
                pass
            send_question(uid)

        elif data == "f_stop":
            state["active"] = False
            _b().edit_message_text("🛑 <b>Practice Stopped.</b>", chat_id=uid,
                                   message_id=call.message.message_id, parse_mode="HTML")

        elif data == "f_back":
            try:
                _b().delete_message(uid, call.message.message_id)
            except:
                pass
            cmd_exam(call.message)

    except Exception as e:
        _b().answer_callback_query(call.id, f"⚠️ Error: {e}", show_alert=True)
        print(f"Exam error: {e}")

def send_question(uid):
    state = _state.get(uid, {})
    qs = state.get("qs", [])
    idx = state.get("idx", 0)

    if not state.get("active"):
        return

    if idx >= len(qs):
        _b().send_message(uid, "🏁 <b>All questions complete!</b>", parse_mode="HTML")
        state["active"] = False
        return

    q = qs[idx]
    img_path = q.get("img")
    text = q.get("text") or q.get("question") or ""

    # Determine options based on question type
    options = q.get("options")
    q_type = q.get("type", "mcq").lower()
    if not options:
        if q_type in ("mcq", "matrix", "match"):
            options = [chr(65+i) for i in range(4)]
        elif q_type == "assertion":
            options = ["True", "False"]
        elif q_type == "numerical":
            options = ["Answer"]
        else:
            options = [chr(65+i) for i in range(4)]

    state["options"] = options

    kb = InlineKeyboardMarkup(row_width=min(4, len(options)))
    for i, opt in enumerate(options):
        kb.add(InlineKeyboardButton(str(opt), callback_data=f"f_ans:{i}"))
    kb.row(InlineKeyboardButton("⏭ Skip", callback_data="f_skip"),
           InlineKeyboardButton("🛑 Stop", callback_data="f_stop"))

    cap = f"Q{idx+1}/{len(qs)} | {state.get('ch')}"
    if text:
        cap = f"{text}\n\n{cap}"

    if img_path and os.path.exists(img_path):
        try:
            with open(img_path, "rb") as f:
                _b().send_photo(uid, f, caption=cap, reply_markup=kb, parse_mode="HTML")
        except Exception as e:
            _b().send_message(uid, f"❌ Error sending image: {e}")
            return
    else:
        _b().send_message(uid, cap, reply_markup=kb, parse_mode="HTML")

    t_msg = _b().send_message(uid, "⏱ 0s")
    state["timer_msg_id"] = t_msg.message_id

    def timer(current_idx):
        for i in range(1, 301):
            time.sleep(1)
            if state.get("idx") != current_idx or not state.get("active"):
                break
            try:
                _b().edit_message_text(f"⏱ {i}s", chat_id=uid, message_id=t_msg.message_id)
            except:
                pass

    threading.Thread(target=timer, args=(idx,), daemon=True).start()