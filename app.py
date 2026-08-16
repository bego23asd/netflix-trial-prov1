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


def make_payload(user_email: str, flwssn: str) -> dict:
    """Build the CLCSWebInitSignup payload (the opening call)."""
    return {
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


def build_cookie_header(flwssn: str) -> str:
    """Build the cookie header purely from known values."""
    return f"nfvdid={NFVDID_VALUE}; flwssn={flwssn}"


def build_headers(req_id: str, top_uuid: str, flwssn: str) -> dict:
    """Build the full request headers including the Cookie header."""
    return {
        'User-Agent': 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36',
        'Content-Type': 'application/json',
        'Origin': 'https://www.netflix.com',
        'Referer': 'https://www.netflix.com/',
        'Accept-Language': 'en-US,en;q=0.9',
        'x-netflix.request.id': req_id,
        'x-netflix.request.toplevel.uuid': top_uuid,
        'x-netflix.request.clcs.bucket': 'high',
        'x-netflix.context.form-factor': 'phone',
        'x-netflix.context.app-version': 'v38c5b0da',
        'x-netflix.context.locales': 'en-in',
        'Cookie': build_cookie_header(flwssn),
    }


def find_path(obj, target, path=""):
    """Walk a JSON tree and return the path to the first key occurrence."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == target:
                return path + "/" + k
            r = find_path(v, target, path + "/" + k)
            if r:
                return r
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            r = find_path(v, target, path + f"[{i}]")
            if r:
                return r
    return None


def list_screen_updates(node, out=None):
    """Collect every serverScreenUpdate string in the component tree."""
    if out is None:
        out = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "serverScreenUpdate" and isinstance(v, str):
                out.append(v)
            list_screen_updates(v, out)
    elif isinstance(node, list):
        for v in node:
            list_screen_updates(v, out)
    return out


async def send_trial(user_email: str, debug: bool = False) -> dict:
    """Send the two GraphQL payloads for a trial.

    Payload #2 must be built DYNAMICALLY: Netflix returns a fresh
    serverState + serverScreenUpdate on the first call, and the second
    call has to echo THAT state or the flow stalls / no email is sent.
    """
    flwssn = str(uuid.uuid4())
    req_id = str(uuid.uuid4())
    top_uuid = str(uuid.uuid4())
    payload1 = make_payload(user_email, flwssn)
    headerz = build_headers(req_id, top_uuid, flwssn)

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

            # Fresh state from call #1
            import json

            try:
                obj = json.loads(resp1.text)
                screen = obj["data"]["clcsWebInitSignup"]["screen"]
                fresh_server_state = screen.get("serverState")
                updates = list_screen_updates(screen.get("componentTree", {}))
                # The email-submit button's serverScreenUpdate is the longest one;
                # header links are shorter (~288 chars).
                fresh_screen_update = max(updates, key=len) if updates else None
            except Exception:
                fresh_server_state = None
                fresh_screen_update = None

            if not fresh_server_state or not fresh_screen_update:
                return {
                    "success": False,
                    "message": "Could not read the fresh screen state from Netflix.",
                    "debug": resp1.text[:400] if debug else "",
                }

            payload2 = {
                "operationName": "CLCSScreenUpdate",
                "variables": {
                    "format": "HTML",
                    "imageFormat": "PNG",
                    "locale": "en-IN",
                    "serverState": fresh_server_state,
                    "serverScreenUpdate": fresh_screen_update,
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
