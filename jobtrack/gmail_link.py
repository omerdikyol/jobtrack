"""Turn what a person can copy out of Gmail into an API id or a search."""

from __future__ import annotations

import base64
import binascii
import re
import string
from urllib.parse import unquote

# Gmail's web UI writes thread tokens in an alphabet without vowels. Google
# does not document this; a token that does not decode is reported as such.
_TOKEN_ALPHABET = "BCDFGHJKLMNPQRSTVWXZbcdfghjklmnpqrstvwxz"
_BASE64 = string.ascii_uppercase + string.ascii_lowercase + string.digits + "+/"
_HEX_ID = re.compile(r"[0-9a-f]{15,17}")
_TOKEN = re.compile(f"[{_TOKEN_ALPHABET}]{{20,}}")


def decode_token(token: str) -> str | None:
    """The API thread id behind an address-bar token such as ``FMfcgz...``."""
    if not _TOKEN.fullmatch(token):
        return None
    number = 0
    for char in token:
        number = number * len(_TOKEN_ALPHABET) + _TOKEN_ALPHABET.index(char)
    digits = ""
    while number:
        number, rest = divmod(number, 64)
        digits = _BASE64[rest] + digits
    try:
        decoded = base64.b64decode(digits + "=" * (-len(digits) % 4)).decode("ascii")
    except (binascii.Error, UnicodeDecodeError):
        return None
    match = re.fullmatch(r"(?:thread-)?f:(\d+)", decoded)
    return format(int(match.group(1)), "x") if match else None


def parse(text: str) -> tuple[str, str]:
    """``("id", hex)``, ``("search", query)`` or ``("unreadable", "")``.

    An id names a thread or a message; the caller tries both.
    """
    text = (text or "").strip()
    permalink = re.search(r"perm(?:msgid|thid)=(?:msg|thread)-f:(\d+)", unquote(text))
    if permalink:
        return "id", format(int(permalink.group(1)), "x")
    if re.match(r"(?:https?://)?mail\.google\.com/", text):
        _, _, fragment = text.partition("#")
        last = fragment.split("?")[0].rstrip("/").rpartition("/")[2]
        found = last if _HEX_ID.fullmatch(last) else decode_token(last)
        return ("id", found) if found else ("unreadable", "")
    if _HEX_ID.fullmatch(text):
        return "id", text
    if token := decode_token(text):
        return "id", token
    if text.startswith("<") and text.endswith(">") and "@" in text:
        return "search", f"rfc822msgid:{text[1:-1]}"
    # A bare x@y is either a Message-ID or a sender's address; braces mean OR.
    if re.fullmatch(r"[^\s:<>{}]+@[^\s:<>{}]+", text):
        return "search", f"{{rfc822msgid:{text} from:{text}}}"
    return "search", text
