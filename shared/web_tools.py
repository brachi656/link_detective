"""כלי אינטרנט שכתבנו בעצמנו (גרסת הגרף משתמשת בהם; ל-SDK יש WebFetch מובנה)."""
import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from config import MAX_PAGE_CHARS

HEADERS = {"User-Agent": "Mozilla/5.0 (link-detective student project)"}
JUNK_TAGS = ["script", "style", "nav", "header", "footer", "aside", "noscript", "form"]
MAX_BYTES = 2_000_000   # לא מורידים יותר מ-2MB, גם אם הקובץ ענק
MAX_REDIRECTS = 5


def is_safe_url(url: str) -> bool:
    """בודק שהכתובת היא http/https ושלא מובילה לכתובת פנימית (localhost, רשת ביתית וכו')."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or None)
    except socket.gaierror:
        return False  # שם שלא קיים
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            return False
    return True


def download(url: str) -> str:
    """מוריד את ה-HTML הגולמי, ובודק כל כתובת בדרך (גם בהפניות). זורק שגיאה ברורה אם נכשל."""
    for _ in range(MAX_REDIRECTS + 1):
        if not is_safe_url(url):
            raise ValueError(f"כתובת פנימית או לא מורשית נחסמה: {url}")
        response = requests.get(
            url, headers=HEADERS, timeout=15, allow_redirects=False, stream=True
        )
        if response.is_redirect:  # הפניה: בודקים את הכתובת החדשה לפני שממשיכים
            url = urljoin(url, response.headers["Location"])
            response.close()
            continue
        response.raise_for_status()
        content = b""
        for chunk in response.iter_content(64_000):
            content += chunk
            if len(content) >= MAX_BYTES:
                break
        response.close()
        response._content = content
        response.encoding = response.apparent_encoding  # חשוב לעברית
        return response.text
    raise ValueError("יותר מדי הפניות")


def html_to_text(html: str) -> str:
    """מנקה HTML ומחזיר טקסט קריא בלבד, חתוך לאורך מקסימלי."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(JUNK_TAGS):
        tag.decompose()
    lines = (line.strip() for line in soup.get_text("\n").splitlines())
    text = "\n".join(line for line in lines if line)
    return text[:MAX_PAGE_CHARS]


def fetch_page(url: str) -> dict:
    """מוריד דף ומחזיר גם טקסט נקי וגם HTML (לחילוץ קישורים)."""
    html = download(url)
    return {"url": url, "html": html, "text": html_to_text(html)}


def extract_links(html: str, base_url: str, limit: int = 40) -> list[dict]:
    """מחזיר קישורים מאותו אתר עם הטקסט שלהם, בלי כפולים, עוגנים ותפריטים."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["nav", "header", "footer", "aside"]):
        tag.decompose()

    site = urlparse(base_url).netloc
    seen, links = {base_url.rstrip("/")}, []
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"]).split("#")[0].rstrip("/")
        text = a.get_text(" ", strip=True)
        if not text or len(text) < 3 or url in seen:
            continue
        if urlparse(url).netloc != site or not url.startswith("http"):
            continue
        seen.add(url)
        links.append({"url": url, "text": text[:100]})
        if len(links) >= limit:
            break
    return links
