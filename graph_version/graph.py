"""בניית הגרף והרצתו. כאן מחליטים את סדר הצעדים, לא המודל."""
import uuid

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from graph_version import nodes
from graph_version.state import DetectiveState


def build_graph():
    """מחבר את הנודים לפי הסדר, מוסיף לולאת חידון, ומקמפל עם MemorySaver."""
    g = StateGraph(DetectiveState)

    g.add_node("fetch_page", nodes.fetch_page_node)
    g.add_node("extract_links", nodes.extract_links_node)
    g.add_node("choose_links", nodes.choose_links_node)
    g.add_node("fetch_links", nodes.fetch_links_node)
    g.add_node("analyze", nodes.analyze_node)
    g.add_node("make_quiz", nodes.make_quiz_node)
    g.add_node("ask_user", nodes.ask_user_node)
    g.add_node("check_answer", nodes.check_answer_node)

    g.add_edge(START, "fetch_page")
    g.add_edge("fetch_page", "extract_links")
    g.add_edge("extract_links", "choose_links")
    g.add_edge("choose_links", "fetch_links")
    g.add_edge("fetch_links", "analyze")
    g.add_edge("analyze", "make_quiz")
    g.add_edge("make_quiz", "ask_user")
    g.add_edge("ask_user", "check_answer")
    g.add_conditional_edges(
        "check_answer", nodes.more_questions, {"ask_user": "ask_user", "done": END}
    )

    # MemorySaver שומר את ה-State לפי thread_id, כדי שאפשר יהיה לחזור אחרי interrupt
    return g.compile(checkpointer=MemorySaver())


GRAPH = build_graph()


def _snapshot(config) -> dict:
    """מחזיר את ה-State הנוכחי, ואת השאלה שמחכה לתשובה (אם הגרף עצר)."""
    snap = GRAPH.get_state(config)
    pending = None
    for task in snap.tasks:
        if task.interrupts:
            pending = task.interrupts[0].value  # {"question", "index"}
    return {**snap.values, "pending": pending, "thread_id": config["configurable"]["thread_id"]}


def run(url: str, on_step=None) -> dict:
    """מריץ חקירה חדשה עד העצירה בשאלה הראשונה של החידון.

    on_step: פונקציה שמקבלת כל צעד ברגע שנוד מסתיים (לתצוגה חיה בממשק).
    """
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    start = {"url": url, "tokens_in": 0, "tokens_out": 0, "steps": []}
    # stream במקום invoke: מקבלים את העדכון של כל נוד מיד כשהוא מסתיים
    for update in GRAPH.stream(start, config, stream_mode="updates"):
        for node_output in update.values():
            if on_step and isinstance(node_output, dict):
                for step in node_output.get("steps", []):
                    on_step(step)
    return _snapshot(config)


def ask(thread_id: str, question: str) -> dict:
    """שאלה חופשית על הדף. לא נוד בגרף: קריאה צדדית שמשתמשת בטקסטים שב-MemorySaver."""
    values = GRAPH.get_state({"configurable": {"thread_id": thread_id}}).values
    if not values:
        raise RuntimeError("הזיכרון של הגרף התאפס (הקוד נטען מחדש). צריך להריץ חקירה חדשה.")
    answer_text, t_in, t_out = nodes.answer_question(values["texts"], question)
    return {"answer": answer_text, "tokens_in": t_in, "tokens_out": t_out}


def answer(thread_id: str, text: str) -> dict:
    """ממשיך את הגרף מהעצירה עם התשובה של המשתמש."""
    config = {"configurable": {"thread_id": thread_id}}
    if not GRAPH.get_state(config).values:  # MemorySaver שומר בזיכרון בלבד
        raise RuntimeError("הזיכרון של הגרף התאפס (הקוד נטען מחדש). צריך להריץ חקירה חדשה.")
    GRAPH.invoke(Command(resume=text), config)
    return _snapshot(config)
