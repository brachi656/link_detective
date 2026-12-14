"""הנודים של הגרף. 🔧 = קוד בלבד, 🧠 = קריאה למודל, ⏸ = עצירה לקלט מהמשתמש.

כל נוד מקבל את ה-State ומחזיר מילון רק עם השדות שהוא משנה.
"""
import json

from anthropic import Anthropic
from langgraph.types import interrupt

from config import API_KEY, MAX_LINKS, MODEL, QUIZ_QUESTIONS
from shared import prompts
from shared.web_tools import extract_links, fetch_page

_client = None


# ---------- עטיפה אחת למודל ----------

def call_llm(prompt: str, max_tokens: int = 4000) -> tuple[dict, int, int]:
    """המקום היחיד שקורא ל-API. מחזיר (JSON מפוענח, טוקנים נכנסים, טוקנים יוצאים).

    max_tokens גבוה כי גם ה"חשיבה" של המודל נספרת בו. משלמים רק על מה שבאמת נכתב.
    """
    global _client
    if _client is None:
        _client = Anthropic(api_key=API_KEY)

    response = _client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=prompts.SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    # התשובה יכולה להכיל כמה בלוקים (למשל בלוק "חשיבה"). לוקחים רק את הטקסט.
    text = "".join(block.text for block in response.content if block.type == "text")
    return parse_json(text), response.usage.input_tokens, response.usage.output_tokens


def parse_json(text: str) -> dict:
    """מוציא את ה-JSON מהתשובה, גם אם המודל עטף אותו ב-```json."""
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start : end + 1])


# ---------- שלב הקריאה ----------

def fetch_page_node(state):  # 🔧
    page = fetch_page(state["url"])
    return {
        "main_html": page["html"],
        "main_text": page["text"],
        "texts": [{"url": state["url"], "text": page["text"]}],
        "steps": [f"🔧 הורדתי את הדף הראשי ({len(page['text'])} תווים)"],
    }


def extract_links_node(state):  # 🔧
    links = extract_links(state["main_html"], state["url"])
    return {"links": links, "steps": [f"🔧 מצאתי {len(links)} קישורים"]}


def choose_links_node(state):  # 🧠
    if not state["links"]:
        return {"chosen_urls": [], "steps": ["🔧 אין קישורים, מדלגת על הבחירה"]}

    links_list = "\n".join(
        f"{i}: {link['text']} -> {link['url']}" for i, link in enumerate(state["links"])
    )
    prompt = prompts.CHOOSE_LINKS.format(
        page_text=state["main_text"][:2000], links=links_list, max_links=MAX_LINKS
    )
    result, t_in, t_out = call_llm(prompt)

    valid = {link["url"] for link in state["links"]}
    chosen = [u for u in result.get("urls", []) if u in valid][:MAX_LINKS]
    return {
        "chosen_urls": chosen,
        "tokens_in": t_in,
        "tokens_out": t_out,
        "steps": [f"🧠 המודל בחר {len(chosen)} קישורים"],
    }


def fetch_links_node(state):  # 🔧
    texts, steps = list(state["texts"]), []
    for url in state["chosen_urls"]:
        try:
            texts.append({"url": url, "text": fetch_page(url)["text"]})
            steps.append(f"🔧 קראתי: {url}")
        except Exception as error:  # קישור שבור לא מפיל את כל הגרף
            steps.append(f"⚠️ דילגתי על {url} ({type(error).__name__})")
    return {"texts": texts, "steps": steps}


# ---------- שלב הניתוח ----------

def analyze_node(state):  # 🧠
    texts = "\n\n".join(f"### {t['url']}\n{t['text']}" for t in state["texts"])
    analysis, t_in, t_out = call_llm(prompts.ANALYZE.format(texts=texts))
    return {
        "analysis": analysis,
        "tokens_in": t_in,
        "tokens_out": t_out,
        "steps": ["🧠 כתבתי תקציר, נקודות עיקריות ומשימות"],
    }


# ---------- שלב החידון ----------

def make_quiz_node(state):  # 🧠
    analysis = json.dumps(state["analysis"], ensure_ascii=False)
    result, t_in, t_out = call_llm(
        prompts.MAKE_QUIZ.format(analysis=analysis, n=QUIZ_QUESTIONS)
    )
    questions = result.get("questions", [])[:QUIZ_QUESTIONS]
    return {
        "questions": questions,
        "q_index": 0,
        "tokens_in": t_in,
        "tokens_out": t_out,
        "steps": [f"🧠 הכנתי {len(questions)} שאלות לחידון"],
    }


def ask_user_node(state):  # ⏸
    question = state["questions"][state["q_index"]]
    # כאן הגרף נעצר. הערך שיגיע ב-Command(resume=...) יחזור מ-interrupt.
    answer = interrupt({"question": question, "index": state["q_index"]})
    return {"answers": [answer]}


def check_answer_node(state):  # 🧠
    i = state["q_index"]
    prompt = prompts.CHECK_ANSWER.format(
        question=state["questions"][i],
        answer=state["answers"][-1],
        analysis=json.dumps(state["analysis"], ensure_ascii=False),
    )
    result, t_in, t_out = call_llm(prompt)
    return {
        "feedback": [result],
        "q_index": i + 1,
        "tokens_in": t_in,
        "tokens_out": t_out,
        "steps": [f"🧠 בדקתי תשובה {i + 1}"],
    }


def answer_question(texts: list[dict], question: str) -> tuple[str, int, int]:  # 🧠
    """שאלה חופשית: שולחים שוב את כל הטקסטים + השאלה. מחזיר (תשובה, טוקנים נכנסים, יוצאים)."""
    joined = "\n\n".join(f"### {t['url']}\n{t['text']}" for t in texts)
    result, t_in, t_out = call_llm(prompts.ASK_QUESTION.format(texts=joined, question=question))
    return result.get("answer", ""), t_in, t_out


def more_questions(state) -> str:
    """לקשת המותנית: נשארו שאלות? חוזרים לשאול. אחרת מסיימים."""
    return "ask_user" if state["q_index"] < len(state["questions"]) else "done"
