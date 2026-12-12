from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import logging
import urllib.error
import urllib.request
from typing import Iterable

from django.conf import settings
from django.db import close_old_connections, transaction

from api.models import DevicePushToken

logger = logging.getLogger(__name__)

EXPO_PUSH_CHUNK_SIZE = 100
EXPO_PUSH_TIMEOUT_SECONDS = 10
VALID_EXPO_TOKEN_PREFIXES = ("ExponentPushToken[", "ExpoPushToken[")
_PUSH_EXECUTOR = ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="expo-push"
)


def is_valid_expo_push_token(token: str) -> bool:
    """Return True if token matches Expo's push token format."""
    cleaned = (token or "").strip()
    return cleaned.startswith(VALID_EXPO_TOKEN_PREFIXES) and cleaned.endswith("]")


def build_expo_message(
    token: str,
    *,
    title: str,
    body: str,
    data: dict | None = None,
) -> dict:
    """Construct an Expo push notification payload dict."""
    return {
        "to": token,
        "title": title,
        "body": body,
        "data": data or {},
        "sound": "default",
        "channelId": "default",
    }


def _post_expo_chunk(chunk: list[dict]) -> dict:
    """POST a single chunk of push messages to the Expo Push API."""
    api_url = getattr(
        settings,
        "EXPO_PUSH_API_URL",
        "https://exp.host/--/api/v2/push/send",
    )
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "HighgateCompetitions/1.0",
    }
    access_token = getattr(settings, "EXPO_ACCESS_TOKEN", "").strip()
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"

    req = urllib.request.Request(
        api_url,
        data=json.dumps(chunk).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=EXPO_PUSH_TIMEOUT_SECONDS) as resp:
        raw_bytes = resp.read()
        resp_headers = getattr(resp, "headers", None)
        encoding = (
            (resp_headers.get("Content-Encoding") or "").lower()
            if resp_headers is not None
            else ""
        )
        if "gzip" in encoding:
            raw_bytes = gzip.decompress(raw_bytes)
        raw = raw_bytes.decode("utf-8")
    parsed = json.loads(raw) if raw else {}
    return parsed if isinstance(parsed, dict) else {}


def _deactivate_stale_tokens(tokens: Iterable[str]) -> None:
    """Mark unregistered Expo push tokens inactive so we stop targeting them."""
    unique_tokens = [t for t in set(tokens) if t]
    if unique_tokens:
        DevicePushToken.objects.filter(expo_push_token__in=unique_tokens).update(
            is_active=False
        )


def send_push_messages(
    messages: list[dict],
    *,
    async_send: bool | None = None,
) -> dict:
    """
    Validate, chunk, and send Expo push messages (async via daemon thread by default).
    Handles DeviceNotRegistered receipts by deactivating stale DevicePushToken rows.
    """
    if not messages or not getattr(settings, "PUSH_NOTIFICATIONS_ENABLED", True):
        return {"sent": 0, "failed": 0, "deactivated": [], "errors": []}

    valid_messages = [
        msg for msg in messages if is_valid_expo_push_token(msg.get("to", ""))
    ]
    if not valid_messages:
        return {"sent": 0, "failed": 0, "deactivated": [], "errors": []}

    def _deliver() -> dict:
        sent = 0
        failed = 0
        deactivated: list[str] = []
        errors: list[str] = []

        for idx in range(0, len(valid_messages), EXPO_PUSH_CHUNK_SIZE):
            chunk = valid_messages[idx : idx + EXPO_PUSH_CHUNK_SIZE]
            try:
                response = _post_expo_chunk(chunk)
            except urllib.error.HTTPError as exc:
                err_body = ""
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")[:300]
                except OSError:
                    pass
                msg = f"Expo Push API HTTP {exc.code}: {err_body or exc.reason}"
                logger.warning("Push delivery failed: %s", msg)
                errors.append(msg)
                failed += len(chunk)
                continue
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                msg = f"Expo Push API error: {exc}"
                logger.warning("Push delivery failed: %s", msg)
                errors.append(msg)
                failed += len(chunk)
                continue

            tickets = response.get("data")
            if not isinstance(tickets, list):
                api_errors = response.get("errors")
                msg = f"Unexpected Expo Push API response: {api_errors or response}"
                logger.warning("Push delivery unexpected response: %s", msg)
                errors.append(msg)
                failed += len(chunk)
                continue

            stale_in_chunk: list[str] = []
            for msg_item, ticket in zip(chunk, tickets):
                if not isinstance(ticket, dict):
                    failed += 1
                    continue
                if ticket.get("status") == "ok":
                    sent += 1
                else:
                    failed += 1
                    details = ticket.get("details")
                    err_code = (
                        details.get("error") if isinstance(details, dict) else None
                    )
                    err_msg = ticket.get("message") or err_code or "Expo ticket error"
                    errors.append(str(err_msg))
                    if err_code == "DeviceNotRegistered":
                        tok = msg_item.get("to", "")
                        if tok:
                            stale_in_chunk.append(tok)
                            deactivated.append(tok)

            if stale_in_chunk:
                _deactivate_stale_tokens(stale_in_chunk)

        return {
            "sent": sent,
            "failed": failed,
            "deactivated": deactivated,
            "errors": errors,
        }

    use_async = (
        getattr(settings, "PUSH_NOTIFICATIONS_ASYNC", True)
        if async_send is None
        else async_send
    )
    if use_async:

        def _deliver_in_thread() -> None:
            try:
                _deliver()
            except Exception:
                logger.exception("Unhandled error during background push delivery")
            finally:
                close_old_connections()

        _PUSH_EXECUTOR.submit(_deliver_in_thread)
        return {"queued": len(valid_messages)}

    return _deliver()


def notify_users_after_commit(notifications_by_user: dict[int, dict]) -> int:
    """
    Schedule Expo push delivery after the current DB transaction commits.
    notifications_by_user maps user_id -> {"title": str, "body": str, "data": dict}.
    Returns the number of distinct recipient users scheduled.
    """
    if not notifications_by_user or not getattr(
        settings, "PUSH_NOTIFICATIONS_ENABLED", True
    ):
        return 0

    payload_snapshot = dict(notifications_by_user)

    def _dispatch() -> None:
        user_ids = list(payload_snapshot.keys())
        tokens = list(
            DevicePushToken.objects.filter(
                user_id__in=user_ids,
                is_active=True,
                user__is_active=True,
            ).values_list("user_id", "expo_push_token")
        )
        if not tokens:
            return

        messages: list[dict] = []
        for user_id, token in tokens:
            if not is_valid_expo_push_token(token):
                continue
            item = payload_snapshot.get(user_id)
            if not item:
                continue
            messages.append(
                build_expo_message(
                    token.strip(),
                    title=item["title"],
                    body=item["body"],
                    data=item.get("data"),
                )
            )
        if messages:
            send_push_messages(messages)

    transaction.on_commit(_dispatch)
    return len(payload_snapshot)
