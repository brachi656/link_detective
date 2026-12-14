"""גרסת ה-SDK: המודל מחליט לבד מה לקרוא ומתי. ה-Harness (לולאה, כלים, זיכרון) מובנה.

ClaudeSDKClient הוא אסינכרוני. כדי שהסשן יישאר פתוח בין לחיצות בממשק,
המחלקה מריצה אותו על לולאת asyncio משלה ברקע, וחושפת פונקציות רגילות.
"""
import asyncio
import json
import threading
import time
from urllib.parse import urlparse

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

from config import MODEL, SDK_MAX_TURNS
from shared import prompts


def site_of(url: str) -> str:
    """שם האתר בלי www, כדי ש-www.x.com ו-x.com ייחשבו אותו אתר."""
    return urlparse(url).netloc.lower().removeprefix("www.")


def make_options(url: str) -> ClaudeAgentOptions:
    """ההגדרות: מודל, רק WebFetch, תקרת סבבים, הנחיית המערכת, ו-Hook שמגביל לאתר אחד."""
    allowed_site = site_of(url)

    async def only_same_site(input_data, tool_use_id, context):
        """Hook שרץ לפני כל קריאה ל-WebFetch: חוסם כתובות מאתר אחר.

        allowed_tools מאשר את WebFetch אוטומטית, אז ה-Hook הוא השכבה שתמיד רצה.
        גם אם דף זדוני "ישכנע" את המודל לגלוש למקום אחר, הקוד לא יאפשר.
        """
        target = input_data["tool_input"].get("url", "")
        if site_of(target) == allowed_site:
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"מותר לקרוא רק מ-{allowed_site}",
            }
        }

    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt=prompts.SYSTEM,
        tools=["WebFetch"],          # הכלים שקיימים בכלל
        allowed_tools=["WebFetch"],  # הכלים שמותר להפעיל בלי לשאול
        max_turns=SDK_MAX_TURNS,
        setting_sources=[],          # לא לטעון הגדרות Claude Code מהמחשב
        hooks={"PreToolUse": [HookMatcher(matcher="WebFetch", hooks=[only_same_site])]},
    )


def parse_json(text: str) -> dict:
    """מוציא את ה-JSON מהתשובה (אותו רעיון כמו בגרף)."""
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start : end + 1])


class SDKDetective:
    """סשן אחד לכל חקירה: החקירה והחידון באותה שיחה, כך שהמודל זוכר את הדף."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.client = None
        self.cost_usd = 0.0
        self.tokens_in = 0
        self.tokens_out = 0
        self.models = set()  # אילו מודלים ה-SDK הפעיל בפועל

    def _run(self, coro):
        """מריץ קוד אסינכרוני על הלולאה של הסשן ומחכה לתוצאה."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()

    async def _ask(self, prompt: str, on_step=None) -> tuple[str, list[str]]:
        """שולח הודעה בסשן ואוסף: הטקסט הסופי + יומן צעדים (שימוש בכלים).

        on_step: פונקציה שמקבלת כל צעד ברגע שהוא קורה (לתצוגה חיה בממשק).
        """
        await self.client.query(prompt)
        text, steps = "", []
        async for msg in self.client.receive_response():
            if isinstance(msg, AssistantMessage):
                for block in msg.content:
                    if isinstance(block, ToolUseBlock):
                        step = f"🤖 המודל קרא ל-{block.name}: {block.input.get('url', '')}"
                        steps.append(step)
                        if on_step:
                            on_step(step)
                    elif isinstance(block, TextBlock):
                        text = block.text  # שומרים את הטקסט האחרון
                        if on_step and not text.lstrip().startswith(("{", "```")):
                            on_step(f"💬 {text.strip()[:150]}")  # מה שהמודל "אומר" בדרך
            elif isinstance(msg, ResultMessage):
                self.cost_usd += msg.total_cost_usd or 0
                # model_usage: פירוט לפי מודל, כולל קריאות פנימיות (למשל WebFetch שמסכם דפים)
                for model, u in (msg.model_usage or {}).items():
                    self.models.add(model)
                    self.tokens_in += (
                        u.get("inputTokens", 0)
                        + u.get("cacheReadInputTokens", 0)
                        + u.get("cacheCreationInputTokens", 0)
                    )
                    self.tokens_out += u.get("outputTokens", 0)
        return text, steps

    def investigate(self, url: str, on_step=None) -> dict:
        """פותח סשן, שולח משימה אחת, ומחזיר תקציר, שאלות, צעדים, עלות וזמן."""
        start = time.time()

        async def go():
            self.client = ClaudeSDKClient(options=make_options(url))
            await self.client.connect()
            return await self._ask(prompts.sdk_task(url), on_step)

        text, steps = self._run(go())
        try:
            result = parse_json(text)
        except ValueError:
            # המודל סיים בלי JSON (למשל נגמרו לו הסבבים). מבקשים שוב, באותו סשן.
            if on_step:
                on_step("⚠️ לא התקבל JSON, מבקשת מהמודל לסכם שוב")
            text, _ = self._run(self._ask("החזר עכשיו רק את ה-JSON הסופי, בלי שום טקסט נוסף."))
            result = parse_json(text)
        result.update(
            steps=steps,
            seconds=round(time.time() - start, 1),
            cost_usd=self.cost_usd,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
        )
        return result

    def quiz_answer(self, question: str, answer: str) -> dict:
        """שולח תשובה באותו סשן. אין צורך לשלוח שוב את הדף: המודל זוכר."""
        text, _ = self._run(self._ask(f"השאלה: {question}\nהתשובה שלי: {answer}"))
        return parse_json(text)

    def ask(self, question: str) -> dict:
        """שאלה חופשית באותו סשן. המודל כבר "זוכר" את הדפים, אז לא שולחים אותם שוב."""
        cost_before = self.cost_usd
        text, _ = self._run(self._ask(prompts.sdk_question(question)))
        return {"answer": parse_json(text).get("answer", ""), "cost_usd": self.cost_usd - cost_before}

    def close(self):
        """סוגר את הסשן ואת הלולאה."""
        if self.client:
            self._run(self.client.disconnect())
        self.loop.call_soon_threadsafe(self.loop.stop)
