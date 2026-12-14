"""ה-State: כל מה שהגרף זוכר. כל נוד קורא ממנו ומחזיר רק את השדות שהוא משנה."""
import operator
from typing import Annotated, TypedDict


class DetectiveState(TypedDict, total=False):
    # קלט
    url: str

    # שלב הקריאה
    main_html: str
    main_text: str
    links: list[dict]          # כל הקישורים שנמצאו בדף
    chosen_urls: list[str]     # הקישורים שהמודל בחר
    texts: list[dict]          # כל הדפים שנקראו: {"url", "text"}

    # שלב הניתוח
    analysis: dict             # {"summary", "key_points", "tasks"}

    # שלב החידון
    questions: list[str]
    q_index: int               # באיזו שאלה אנחנו עכשיו
    answers: Annotated[list[str], operator.add]    # מצטבר: כל נוד מוסיף לרשימה
    feedback: Annotated[list[dict], operator.add]  # {"correct", "explanation"}

    # מדידה (גם הם מצטברים: כל קריאה למודל מוסיפה)
    tokens_in: Annotated[int, operator.add]
    tokens_out: Annotated[int, operator.add]
    steps: Annotated[list[str], operator.add]      # יומן צעדים לממשק
