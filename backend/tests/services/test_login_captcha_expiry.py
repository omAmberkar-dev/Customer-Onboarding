"""The sign-in code says how long it lasts, so the screen can count it down (api/onboarding/login_captcha.py issue)."""
from portal.api.onboarding import login_captcha


def test_a_new_code_says_how_many_seconds_it_lasts():
    out = login_captcha.issue()
    assert out["expires_in"] == login_captcha.CAPTCHA_TTL_SECONDS == 300
    assert set(out) == {"captcha_id", "image", "expires_in"}
