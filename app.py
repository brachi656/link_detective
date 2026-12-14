"""ממשק Streamlit: שתי הגרסאות זו לצד זו. להצגה בלבד, לא חלק מהלמידה.

הרצה:  streamlit run app.py
"""
import queue
import time
from concurrent.futures import ThreadPoolExecutor

import streamlit as st

from config import API_KEY, MODEL, PRICE_IN, PRICE_OUT
from graph_version import graph
from sdk_version.agent import SDKDetective

st.set_page_config(page_title="בלש הקישורים", page_icon="🔍", layout="wide")
st.markdown(
    "<style>body, .stMarkdown, .stTextInput, .stButton {direction: rtl; text-align: right;}</style>",
    unsafe_allow_html=True,
)
ss = st.session_state


# ---------- הרצת שתי הגרסאות ----------

def run_graph(url, on_step):
    start = time.time()
    result = graph.run(url, on_step)
    result["seconds"] = round(time.time() - start, 1)
    return result


def run_sdk(url, on_step):
    detective = SDKDetective()
    return detective, detective.investigate(url, on_step)


def safe(future):
    """מחזיר (תוצאה, שגיאה) כדי שתקלה בטור אחד לא תפיל את השני."""
    try:
        return future.result(), None
    except Exception as error:
        return None, f"{type(error).__name__}: {error}"


def investigate(url):
    if "sdk_obj" in ss:
        try:
            ss.sdk_obj.close()
        except Exception:
            pass
    for key in ["graph", "graph_err", "sdk", "sdk_err", "sdk_obj", "g_quiz", "s_quiz", "g_qa", "s_qa"]:
        ss.pop(key, None)

    # כל גרסה שולחת את הצעדים שלה לתור, והממשק מציג אותם בזמן אמת
    updates = queue.Queue()
    left, right = st.columns(2)
    boxes = {
        "graph": left.status("🕸️ הגרף עובד...", expanded=True),
        "sdk": right.status("🤖 ה-SDK עובד...", expanded=True),
    }

    with ThreadPoolExecutor(max_workers=2) as pool:  # שתי הגרסאות רצות במקביל
        g_future = pool.submit(run_graph, url, lambda step: updates.put(("graph", step)))
        s_future = pool.submit(run_sdk, url, lambda step: updates.put(("sdk", step)))
        done = {"graph": False, "sdk": False}
        while not all(done.values()) or not updates.empty():
            try:
                who, step = updates.get(timeout=0.3)
                boxes[who].text(step)
            except queue.Empty:
                pass
            for who, future in (("graph", g_future), ("sdk", s_future)):
                if future.done() and not done[who]:
                    done[who] = True
                    ok = future.exception() is None
                    boxes[who].update(
                        label="✅ סיים" if ok else "❌ נכשל",
                        state="complete" if ok else "error",
                        expanded=False,
                    )
        ss.graph, ss.graph_err = safe(g_future)
        sdk_pair, ss.sdk_err = safe(s_future)
    if sdk_pair:
        ss.sdk_obj, ss.sdk = sdk_pair


# ---------- תצוגה ----------

def show_analysis(data):
    st.markdown("**📝 תקציר**")
    st.text(data.get("summary", ""))  # st.text: בלי עיבוד markdown, כדי שקישורים/תמונות מהדף לא יוצגו
    st.markdown("**📌 נקודות עיקריות**")
    for point in data.get("key_points", []):
        st.text(f"• {point}")
    st.markdown("**✅ משימות**")
    for task in data.get("tasks", []):
        st.text(f"• {task}")


def show_metrics(seconds, tokens_in, tokens_out, cost, calls_label, calls):
    a, b, c = st.columns(3)
    a.metric("⏱️ זמן", f"{seconds} שנ'")
    b.metric("💰 עלות", f"${cost:.4f}")
    c.metric(calls_label, calls)
    st.caption(f"טוקנים: {tokens_in:,} נכנסים · {tokens_out:,} יוצאים")


def show_feedback(feedback):
    icon = "✅" if feedback.get("correct") else "❌"
    st.text(f"{icon} {feedback.get('explanation', '')}")


def ask_box(key, ask_fn):
    """תיבת "שאלי את הבלש": היסטוריה + טופס. ask_fn(question) מחזירה (תשובה, עלות)."""
    st.divider()
    st.markdown("**🔎 שאלי את הבלש**")
    history = ss.setdefault(key, [])
    for question, answer_text, cost in history:
        st.caption(f"❓ {question}")
        st.text(answer_text)
        st.caption(f"עלות: ${cost:.4f}")
    with st.form(f"{key}_form", clear_on_submit=True):
        question = st.text_input("שאלה על הדף")
        if st.form_submit_button("שאל") and question:
            try:
                answer_text, cost = ask_fn(question)
            except Exception as error:
                st.error(f"{type(error).__name__}: {error}")
                st.stop()
            history.append((question, answer_text, cost))
            st.rerun()


def graph_ask(question):
    r = graph.ask(ss.graph["thread_id"], question)
    return r["answer"], (r["tokens_in"] * PRICE_IN + r["tokens_out"] * PRICE_OUT) / 1_000_000


def sdk_ask(question):
    r = ss.sdk_obj.ask(question)  # אותו סשן
    return r["answer"], r["cost_usd"]


def graph_column():
    st.subheader("🕸️ גרף LangGraph + API")
    if ss.get("graph_err"):
        st.error(ss.graph_err)
        return
    if "graph" not in ss:
        return
    g = ss.graph
    cost = (g["tokens_in"] * PRICE_IN + g["tokens_out"] * PRICE_OUT) / 1_000_000
    llm_calls = sum(1 for s in g["steps"] if s.startswith("🧠"))
    show_metrics(g["seconds"], g["tokens_in"], g["tokens_out"], cost, "🧠 קריאות למודל", llm_calls)
    with st.expander("👣 צעדים", expanded=True):
        for step in g["steps"]:
            st.text(step)
    show_analysis(g["analysis"])

    st.divider()
    if not ss.get("g_quiz") and st.button("🎯 התחל חידון", key="g_start"):
        ss.g_quiz = True
    if ss.get("g_quiz"):
        for i, fb in enumerate(g.get("feedback", [])):
            st.markdown(f"**שאלה {i + 1}:**")
            st.text(g["questions"][i])
            st.caption(f"התשובה שלך: {g['answers'][i]}")
            show_feedback(fb)
        if g["pending"]:
            q = g["pending"]
            with st.form(f"g_form_{q['index']}"):
                st.markdown(f"**שאלה {q['index'] + 1}:**")
                st.text(q["question"])
                text = st.text_input("התשובה שלך")
                if st.form_submit_button("שלח") and text:
                    seconds = g["seconds"]
                    try:
                        ss.graph = graph.answer(g["thread_id"], text)  # Command(resume=...)
                    except RuntimeError as error:
                        st.error(str(error))
                        st.stop()
                    ss.graph["seconds"] = seconds
                    st.rerun()
        else:
            score = sum(1 for f in g["feedback"] if f.get("correct"))
            st.success(f"סיימת! {score}/{len(g['feedback'])}")

    ask_box("g_qa", graph_ask)


def sdk_column():
    st.subheader("🤖 Claude Agent SDK")
    if ss.get("sdk_err"):
        st.error(ss.sdk_err)
        return
    if "sdk" not in ss:
        return
    s = ss.sdk
    obj = ss.sdk_obj
    show_metrics(s["seconds"], obj.tokens_in, obj.tokens_out, obj.cost_usd, "🔧 קריאות לכלים", len(s["steps"]))
    st.caption("כולל קריאות פנימיות של WebFetch והנחיית המערכת של Claude Code · מודלים: " + ", ".join(sorted(obj.models)))
    with st.expander("👣 צעדים (המודל החליט)", expanded=True):
        for step in s["steps"]:
            st.text(step)
    show_analysis(s)

    st.divider()
    if "s_quiz" not in ss and st.button("🎯 התחל חידון", key="s_start"):
        ss.s_quiz = []  # רשימת (שאלה, תשובה, בדיקה)
    if "s_quiz" in ss:
        questions = s.get("questions", [])
        for i, (q, a, fb) in enumerate(ss.s_quiz):
            st.markdown(f"**שאלה {i + 1}:**")
            st.text(q)
            st.caption(f"התשובה שלך: {a}")
            show_feedback(fb)
        i = len(ss.s_quiz)
        if i < len(questions):
            with st.form(f"s_form_{i}"):
                st.markdown(f"**שאלה {i + 1}:**")
                st.text(questions[i])
                text = st.text_input("התשובה שלך")
                if st.form_submit_button("שלח") and text:
                    fb = obj.quiz_answer(questions[i], text)  # אותו סשן
                    ss.s_quiz.append((questions[i], text, fb))
                    st.rerun()
        else:
            score = sum(1 for _, _, f in ss.s_quiz if f.get("correct"))
            st.success(f"סיימת! {score}/{len(ss.s_quiz)}")

    ask_box("s_qa", sdk_ask)


# ---------- העמוד ----------

st.title("🔍 בלש הקישורים")
st.caption(f"אותו אייגנט, שתי דרכים · מודל: {MODEL}")

if not API_KEY:
    st.error("לא נמצא ANTHROPIC_API_KEY. בדקי את הקובץ .env בתיקייה link_detective.")
    st.stop()

url = st.text_input("כתובת של דף אינטרנט", placeholder="https://...")
if st.button("🔎 חקור!", type="primary") and url:
    investigate(url)
    st.rerun()  # מציירים מחדש את העמוד עם התוצאות

left, right = st.columns(2)
with left:
    graph_column()
with right:
    sdk_column()
