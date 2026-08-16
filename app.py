"""Netflix Trial Sender - Backend API (for Render).

API-only Flask app. The frontend (hosted on Vercel) calls /api/send-trial.
CORS is enabled so any origin (e.g. your vercel.app) can call it.
"""

import asyncio
import os
import uuid

import httpx
from flask import Flask, jsonify, request
from flask_cors import CORS

app = Flask(__name__)
CORS(app)  # allow cross-origin requests from the Vercel frontend

URL = "https://web.prod.cloud.netflix.com/graphql"
TIMEOUT = 60  # generous: Render free tier has cold starts

NFVDID_VALUE = "BQFmAAEBEDfQY0dAGiJZuocAfFU2CQpAYdUwSM-D1OYmnErF2ElCBLm3CS95c_ywNg2ALWYqpR11S7Q7F8GGn_WlsEleYshSjx9uKQE-KVY35tPLE1ZtgQ%3D%3D"


def make_payloads(user_email: str, flwssn: str) -> tuple:
    """Build the two GraphQL payloads for a given email + flow session."""
    payload1 = {
        "operationName": "CLCSWebInitSignup",
        "variables": {
            "inputNode": "WELCOME",
            "locale": "en-IN",
            "inputFields": [
                {"name": "flwssn", "value": {"stringValue": flwssn}},
                {"name": "email", "value": {"stringValue": user_email}},
                {"name": "recaptchaError", "value": {"stringValue": "LOAD_TIMED_OUT"}},
                {"name": "recaptchaResponseTime", "value": {}},
                {"name": "recaptchaSiteKey", "value": {"stringValue": "6LdqW_EqAAAAAO87Fb_kcZfNzs0IqJRcKiJDYpUv"}},
                {"name": "recaptchaToken", "value": {}},
            ],
        },
        "extensions": {
            "persistedQuery": {
                "id": "5d76d6a0-ccfe-4c31-b587-b4e1954732ca",
                "version": 102,
            }
        },
    }

    payload2 = {
        "operationName": "CLCSScreenUpdate",
        "variables": {
            "format": "HTML",
            "imageFormat": "PNG",
            "locale": "en-IN",
            "serverState": "Bgjru+vcAxLTAf/qOOEwXPLVxW+7Jod9WpjYuKN8j1qfhQpzCK4mmQts5eMSeaP+l7s6NKcNBO4rmYabFFCVnMpCH3ib4AicvXAKm30Z+s5W3Cst0D0BK5x/pwn3QmByi/OgGwU/fzaiR5oxSlZe4fKVexWHISkE4GMzJqLaaXQR0M73ynZB9idNBfqsz3RA5WJN+DGAbVUOZlWl8eZqffvQpp/5MGubeQFpdwKqkAx1nHh7/xI1i9tDU0KLgrvkZrbe6nQ1MX2nc9TBxqnVVxtc3ptHdqydP1wlIu0YBiIOCgydgLg1SvK6tSPOff8=",
            "serverScreenUpdate": "Bgjru+vcAxKSAjDnHOxlaIbFSbwaWzZo/REHFnNG7OtpcXdKTDlcL4/o+huGi/fNW+jrqNDqDSsv1iytiG/ZtvO9ierUE9M1Kc/yEj9JsSiG3XpPciFDzPd6psSaG68XLbos+Qie0wniXCtJyWDLDuLd9ayCMB8qGCxwbov6B41kCQY/zArwlecm0GNoJdd5jvZfBJVtytD6mMCYnPA/9zhX4okj+6IGet9xOCYt76IDiuyESxgKbaOLcd6DQIDSBf4m/lYi2Tasj7olPkCaDIXxjU+0UY+b7eDyhvi2if2vt6510ARrGsSZq8DaazQmrpAbfiCW47s1/1mR59vUMYeT8VCqqAvbNwipqyP1DQMHtoTnCoWns0+x6IgYBiIOCgx9EW4i3i9SUswnHEg=",
            "inputFields": [
                {"name": "email", "value": {"stringValue": user_email}},
                {"name": "pipcConsent", "value": {"booleanValue": False}},
            ],
        },
        "extensions": {
            "persistedQuery": {
                "id": "0fd81de7-07af-4c7d-802f-0f4ea4181aa3",
                "version": 102,
            }
        },
    }

    return payload1, payload2


def build_cookie_header(flwssn: str) -> str:
    """Build the cookie header purely from known values."""
    return f"nfvdid={NFVDID_VALUE}; flwssn={flwssn}"


def build_headers(flwssn: str) -> dict:
    """Build the full request headers including the Cookie header."""
    return {
        'User-Agent': 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36',
        'Content-Type': 'application/json',
        'Origin': 'https://www.netflix.com',
        'Referer': 'https://www.netflix.com/',
        'Accept-Language': 'en-US,en;q=0.9',
        'x-netflix.request.id': str(uuid.uuid4()),
        'x-netflix.request.toplevel.uuid': str(uuid.uuid4()),
        'x-netflix.request.clcs.bucket': 'high',
        'x-netflix.context.form-factor': 'phone',
        'x-netflix.context.app-version': 'v38c5b0da',
        'x-netflix.context.locales': 'en-in',
        'Cookie': build_cookie_header(flwssn),
    }


async def send_trial(user_email: str, debug: bool = False) -> dict:
    """Send the two GraphQL payloads for a trial."""
    flwssn = str(uuid.uuid4())
    payload1, payload2 = make_payloads(user_email, flwssn)
    headerz = build_headers(flwssn)

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp1 = await client.post(URL, json=payload1, headers=headerz)

            if '"errors"' in resp1.text.lower():
                detail = resp1.text[:400] if debug else ""
                return {
                    "success": False,
                    "message": "Signup init was rejected by Netflix.",
                    "debug": detail or "Pass {'debug': true} in the request body to see Netflix's raw reply.",
                }

            resp2 = await client.post(URL, json=payload2, headers=headerz)
            text2 = resp2.text.lower()

            if '"errors"' in text2:
                return {
                    "success": False,
                    "message": "Screen update was rejected by Netflix.",
                    "debug": resp2.text[:400] if debug else "",
                }

            # New Netflix signup flow: it sends an email MAGIC LINK instead of
            # granting the trial directly. Detect that screen and tell the truth.
            if "email-register-link-sent" in text2 or "sign-up link" in text2:
                return {
                    "success": True,
                    "message": "A sign-up link email was sent. The user must TAP/click the link in the email to finish signing up (30-day trial follows after).",
                    "debug": "Netflix returned the 'email-register-link-sent' screen.",
                }

            if resp2.status_code == 200:
                return {"success": True, "message": "Successfully sent 30 days trial for your email"}
            return {
                "success": False,
                "message": f"Screen update was rejected by Netflix (status {resp2.status_code}).",
                "debug": resp2.text[:400] if debug else "",
            }
    except Exception as e:
        return {"success": False, "message": f"Something broke: {e}. Maybe your internet sucks."}


@app.route("/")
def index():
    return jsonify({"service": "Netflix Trial Sender API", "status": "ok", "docs": "POST /api/send-trial with JSON {\"email\": \"...\"}"})


@app.route("/api/send-trial", methods=["POST"])
def api_send_trial():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip()
    debug = bool(data.get("debug"))

    if not email or "@" not in email:
        return jsonify({"success": False, "message": "Please enter a valid email address."}), 400

    result = asyncio.run(send_trial(email, debug=debug))
    return jsonify(result)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
