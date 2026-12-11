"""HTTP client for the hosted Display Control+ billing service."""

import json
import logging
import os
import urllib.error
import urllib.request
import webbrowser

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None

from billing_catalog import get_plan

if load_dotenv is not None:
    load_dotenv()


LICENSE_SERVER_BASE_URL = os.environ.get(
    "DISPLAY_CONTROL_LICENSE_SERVER",
    "https://knightlogics.com/api/knight-account",
).strip().rstrip("/")
LICENSE_SERVER_TIMEOUT_SEC = max(1.0, float(os.environ.get("LICENSE_SERVER_TIMEOUT_SEC", "6")))


def is_payment_available():
    return bool(LICENSE_SERVER_BASE_URL)


def _base_url():
    return LICENSE_SERVER_BASE_URL.rstrip("/")


def _uses_knight_account_json():
    """True when DISPLAY_CONTROL_LICENSE_SERVER is the Knight Account endpoint.

    Concatenating `/api/licenses/...` onto that URL 404s. Origin-style bases
    (local license_server.py, or https://knightlogics.com) keep REST paths.
    """
    return _base_url().endswith("/api/knight-account")


_ACCOUNT_FIELDS = (
    "email",
    "recovery_code",
    "customer_id",
    "subscription_id",
    "subscription_status",
    "subscription_current_period_end",
    "subscription_cancel_at_period_end",
    "subscription_active",
    "lifetime",
    "plan_key",
)


def _normalize_billing_payload(payload):
    if not isinstance(payload, dict):
        return payload
    if payload.get("checkout_url") and not payload.get("url"):
        payload["url"] = payload["checkout_url"]
    elif payload.get("url") and not payload.get("checkout_url"):
        payload["checkout_url"] = payload["url"]

    account = payload.get("account")
    if isinstance(account, dict) and account:
        for key in _ACCOUNT_FIELDS:
            if key in account and key not in payload:
                payload[key] = account[key]
    else:
        derived = {key: payload[key] for key in _ACCOUNT_FIELDS if key in payload}
        if derived:
            payload["account"] = derived

    if isinstance(payload.get("account"), dict):
        if payload.get("token") and not payload["account"].get("token"):
            payload["account"]["token"] = payload["token"]
        elif payload["account"].get("token") and not payload.get("token"):
            payload["token"] = payload["account"]["token"]

    return payload


def _request_json(path, payload=None, method="POST"):
    if not LICENSE_SERVER_BASE_URL:
        return {"ok": False, "error": "License server is not configured."}

    body_payload = dict(payload or {}) if payload is not None else None
    if _uses_knight_account_json():
        action = {
            "/api/licenses/create-checkout-session": "create_checkout",
            "/api/licenses/confirm-session": "confirm_session",
            "/api/licenses/restore": "restore",
            "/api/licenses/create-portal-session": "portal",
            "/api/licenses/request-code": "request_code",
            "/api/licenses/verify-code": "verify_code",
        }.get(path)
        if not action:
            return {"ok": False, "error": f"Unsupported license path for Knight Account: {path}"}
        body_payload = body_payload or {}
        body_payload["action"] = action
        body_payload.setdefault("product_id", "displaycontrol")
        if body_payload.get("plan_key") and not body_payload.get("plan_id"):
            body_payload["plan_id"] = body_payload["plan_key"]
        url = _base_url()
    else:
        url = f"{_base_url()}{path}"

    body = None
    headers = {"Accept": "application/json"}
    if body_payload is not None:
        body = json.dumps(body_payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=LICENSE_SERVER_TIMEOUT_SEC) as resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw) if raw else {"ok": True}
            return _normalize_billing_payload(parsed)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8")
            parsed = json.loads(raw) if raw else {}
        except Exception:
            parsed = {}
        if "ok" not in parsed:
            parsed["ok"] = False
        parsed.setdefault("error", f"HTTP error: {exc.code}")
        logging.warning("Billing request failed: %s %s", path, parsed.get("error", "unknown error"))
        return _normalize_billing_payload(parsed)
    except Exception as exc:
        logging.error("Billing request exception for %s: %s", path, exc)
        return {"ok": False, "error": f"License server error: {exc}"}


def create_checkout_session(plan_key, email=""):
    plan = get_plan(plan_key)
    if not plan:
        return {"ok": False, "error": f"Unsupported plan: {plan_key}"}
    if not is_payment_available():
        return {"ok": False, "error": "License server is not configured."}
    return _request_json(
        "/api/licenses/create-checkout-session",
        {"email": str(email or "").strip(), "plan_key": plan.get("key")},
    )


def create_lifetime_session(email=""):
    return create_checkout_session("lifetime", email)


def confirm_session(session_id):
    return _request_json("/api/licenses/confirm-session", {"session_id": str(session_id or "").strip()})


def restore_account_remote(email, recovery_code="", token=""):
    payload = {"email": str(email or "").strip()}
    clean_code = str(recovery_code or "").strip()
    clean_token = str(token or "").strip()
    if clean_code:
        payload["recovery_code"] = clean_code
    if clean_token:
        payload["token"] = clean_token
    if not clean_code and not clean_token:
        payload["recovery_code"] = ""
    return _request_json("/api/licenses/restore", payload)


def create_portal_session(email, recovery_code="", token=""):
    payload = {"email": str(email or "").strip()}
    clean_code = str(recovery_code or "").strip()
    clean_token = str(token or "").strip()
    if clean_code:
        payload["recovery_code"] = clean_code
    if clean_token:
        payload["token"] = clean_token
    if not clean_code and not clean_token:
        payload["recovery_code"] = ""
    return _request_json("/api/licenses/create-portal-session", payload)


def request_verification_code(email):
    return _request_json(
        "/api/licenses/request-code",
        {"email": str(email or "").strip()},
    )


def verify_code(email, code):
    return _request_json(
        "/api/licenses/verify-code",
        {"email": str(email or "").strip(), "code": str(code or "").strip()},
    )


def open_checkout(session_result):
    url = str((session_result or {}).get("url", "")).strip()
    if not url:
        return False
    try:
        webbrowser.open(url)
        return True
    except Exception as exc:
        logging.error("Could not open browser checkout URL: %s", exc)
        return False

