"""הגדרות משותפות לשתי הגרסאות."""
import os
from dotenv import load_dotenv

load_dotenv()  # טוען את ANTHROPIC_API_KEY מקובץ .env

# שימוש בתעודות של Windows (נדרש מאחורי סינון כמו נטפרי)
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

MODEL = "claude-haiku-5-5"   # שורה אחת להחלפת מודל

MAX_LINKS = 3                # כמה קישורים נוספים מותר לקרוא
MAX_PAGE_CHARS = 6000        # חיתוך טקסט של כל דף, לשליטה בעלות
QUIZ_QUESTIONS = 2           # מספר שאלות בחידון
SDK_MAX_TURNS = 12           # תקרת סבבים לגרסת ה-SDK

# מחירים לחישוב עלות (דולר למיליון טוקנים)
PRICE_IN = 0.10
PRICE_OUT = 0.50

API_KEY = os.getenv("ANTHROPIC_API_KEY")
