"""The sign-in security check (captcha), issued and checked by the server (2026-11-16).

Before this, the login page made up the code in the browser, wrote it into the page and compared it there: the server never
checked it, so POST /vendors/login with only an email and password signed anyone in, and a script could read the code from
the page. Now:

    GET  /vendors/captcha   -> {"captcha_id", "image"}: a fresh code drawn as a distorted PNG (the code itself is never sent)
                               and a signed, expiring id that carries only a keyed hash of the answer
    POST /vendors/login     needs "captcha_id" and "captcha" (the code as read): checked here (verify) before the password;
                               every id is good for ONE attempt (right or wrong) and for CAPTCHA_TTL_SECONDS

The id is signed with the portal's session key (auth.py AUTH_SECRET_KEY), so a code issued by this backend survives a restart
and cannot be forged; an id already tried is remembered in SAP (T032, key type CAPTCHA_NONCE: the insert is the use, a duplicate
means it was used) until it expires, so one attempt per id holds on every worker. verify raises sap_client.SapError when SAP cannot
be reached: the caller answers 503 and the sign-in does not go on.
"""
import base64
import hashlib
import hmac
import io
import random
import secrets

from flask import Blueprint, jsonify
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from portal.core import auth
from portal.services import sap_core

bp = Blueprint("login_captcha", __name__)

CHARACTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: hard to tell apart
LENGTH = 5
CAPTCHA_TTL_SECONDS = 5 * 60
MISSING = "Enter the security code shown."
EXPIRED = "The security code has expired. Use the new code shown."
WRONG = "The security code does not match. Please try again with the new code."

_serializer = URLSafeTimedSerializer(auth._secret, salt="login-captcha")
NONCE_KEY_TYPE = "CAPTCHA_NONCE"


def _digest(nonce, answer):
    return hmac.new(auth._secret.encode("utf-8"), f"{nonce}:{answer}".encode("utf-8"), hashlib.sha256).hexdigest()


def _font(size):
    for name in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf", "LiberationSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # an older Pillow without a sized default font
        return ImageFont.load_default()


def _render(code):
    """The code as a PNG: each character turned and shifted, over noise lines and dots, lightly blurred."""
    rng = random.SystemRandom()
    width, height = 180, 56
    image = Image.new("RGB", (width, height), (238, 242, 251))
    draw = ImageDraw.Draw(image)
    for _ in range(6):
        draw.line([(rng.randint(0, width), rng.randint(0, height)), (rng.randint(0, width), rng.randint(0, height))],
                  fill=(rng.randint(120, 190), rng.randint(130, 200), rng.randint(170, 230)), width=rng.randint(1, 2))
    font = _font(32)
    step = (width - 20) // len(code)
    for index, character in enumerate(code):
        glyph = Image.new("RGBA", (48, 52), (0, 0, 0, 0))
        ImageDraw.Draw(glyph).text((8, 4), character, font=font, fill=(rng.randint(10, 60), rng.randint(30, 80), rng.randint(110, 170), 255))
        glyph = glyph.rotate(rng.uniform(-28, 28), resample=Image.BICUBIC, expand=False)
        image.paste(glyph, (10 + index * step + rng.randint(-3, 3), rng.randint(-2, 6)), glyph)
    for _ in range(140):
        draw.point((rng.randint(0, width - 1), rng.randint(0, height - 1)), fill=(rng.randint(90, 200), rng.randint(90, 200), rng.randint(90, 220)))
    for _ in range(2):
        draw.arc([rng.randint(-20, 40), rng.randint(-10, 20), rng.randint(120, 200), rng.randint(40, 70)],
                 start=rng.randint(0, 180), end=rng.randint(180, 360), fill=(40, 70, 150), width=2)
    image = image.filter(ImageFilter.SMOOTH)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def issue():
    """A new code: {"captcha_id", "image", "expires_in"}. The code is in neither (only its keyed hash, inside the signed id)."""
    code = "".join(secrets.choice(CHARACTERS) for _ in range(LENGTH))
    nonce = secrets.token_urlsafe(16)
    # expires_in: how long the code lasts, in seconds, so the screen can count it down without trusting the clock of the browser.
    return {"captcha_id": _serializer.dumps({"n": nonce, "h": _digest(nonce, code)}), "image": _render(code), "expires_in": CAPTCHA_TTL_SECONDS}


def verify(captcha_id, answer):
    """None when `answer` is the code of `captcha_id`; else the reason for the customer. One attempt per id, right or wrong.
    Raises sap_client.SapError when SAP cannot record the use (nothing is let through on a guess)."""
    if not isinstance(captcha_id, str) or not captcha_id.strip() or not isinstance(answer, str) or not answer.strip():
        return MISSING
    try:
        payload = _serializer.loads(captcha_id.strip(), max_age=CAPTCHA_TTL_SECONDS)
    except SignatureExpired:
        return EXPIRED
    except BadSignature:
        return WRONG
    nonce, expected = (payload or {}).get("n"), (payload or {}).get("h")
    if not isinstance(nonce, str) or not isinstance(expected, str):
        return WRONG
    if not sap_core.claim(NONCE_KEY_TYPE, nonce, ttl_seconds=CAPTCHA_TTL_SECONDS):
        return WRONG
    given = "".join(answer.split()).upper()
    return None if hmac.compare_digest(_digest(nonce, given), expected) else WRONG


@bp.get("/vendors/captcha")
def new_captcha():
    response = jsonify(issue())
    response.headers["Cache-Control"] = "no-store"
    return response
