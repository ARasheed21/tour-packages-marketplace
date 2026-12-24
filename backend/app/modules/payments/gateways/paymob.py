"""Paymob: the Intention API, its checkout page and its signed messages.

Checked on 2026-12-22 against Paymob's own integration guide and API examples (links in
docs/payments/README.md)."""

import hashlib
import hmac
import json
import re
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlencode

import httpx
import structlog

from app.gateway import GatewayError, ResilientClient
from app.modules.payments.ports import (
    BadSignature,
    Callback,
    Checkout,
    CheckoutRequest,
    GatewayRefused,
    GatewayTransaction,
    GatewayUnavailable,
)

log = structlog.get_logger()

BASE_URL = "https://accept.paymob.com"
TOKEN_SECONDS = 50 * 60  # Paymob's tokens work for 60 minutes

# What Paymob signs, in this order. NOT in it: our own reference, and the refunded amount.
SIGNED_FIELDS = (
    "amount_cents",
    "created_at",
    "currency",
    "error_occured",
    "has_parent_transaction",
    "id",
    "integration_id",
    "is_3d_secure",
    "is_auth",
    "is_capture",
    "is_refunded",
    "is_standalone_payment",
    "is_voided",
    "order.id",
    "owner",
    "pending",
    "source_data.pan",
    "source_data.sub_type",
    "source_data.type",
    "success",
)
# How Paymob writes an empty value isn't documented. Each of these is as hard to forge.
_EMPTY = ("", "null", "None")


def _field(obj: Mapping[str, Any], path: str) -> Any:
    value: Any = obj
    for name in path.split("."):
        value = value.get(name) if isinstance(value, Mapping) else None
    return value


# The signed text has nothing between its values. Only when each has its documented type and form
# does one signature fit one message, and not also the same text cut in other places. What is left
# is the border between order.id and owner: another order number belongs to another order of ours,
# or to none.
_FLAGS = (
    "error_occured",
    "has_parent_transaction",
    "is_3d_secure",
    "is_auth",
    "is_capture",
    "is_refunded",
    "is_standalone_payment",
    "is_voided",
    "pending",
    "success",
)
_NUMBERS = ("amount_cents", "id", "integration_id", "owner")
_CREATED_AT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,9})?(Z|[+-]\d\d:?\d\d)?", re.ASCII)
_CURRENCY = re.compile(r"[A-Z]{3}")


def _is_number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def malformed(obj: Mapping[str, Any]) -> str | None:
    """The first signed field that isn't written as documented."""
    order = obj.get("order")
    if not _is_number(order.get("id") if isinstance(order, Mapping) else order):
        return "order.id"
    for name in _FLAGS:
        if not isinstance(obj.get(name), bool):
            return name
    for name in _NUMBERS:
        if not _is_number(obj.get(name)):
            return name
    for name, form in (("created_at", _CREATED_AT), ("currency", _CURRENCY)):
        value = obj.get(name)
        if not isinstance(value, str) or form.fullmatch(value) is None:
            return name
    return None


def signed_text(obj: Mapping[str, Any], empty: str = "") -> str:
    parts = []
    for path in SIGNED_FIELDS:
        value = _field(obj, path)
        if path == "order.id" and value is None:  # some answers have only the number
            value = obj.get("order")
        if isinstance(value, bool):
            parts.append("true" if value else "false")
        else:
            parts.append(empty if value is None else str(value))
    return "".join(parts)


def sign(obj: Mapping[str, Any], secret: str, empty: str = "") -> str:
    text = signed_text(obj, empty)
    return hmac.new(secret.encode(), text.encode(), hashlib.sha512).hexdigest()


def _names(full: str) -> tuple[str, str]:
    first, _, last = full.strip().partition(" ")
    return first[:50] or "Guest", last.strip()[:50] or first[:50] or "Guest"


def _refunded(obj: Mapping[str, Any], amount: int) -> int:
    """How much went back. A voided payment went back as a whole, which isn't counted there."""
    if obj.get("is_voided") is True:
        return amount
    total = obj.get("refunded_amount_cents")
    try:
        minor = 0 if total is None else int(str(total))
    except ValueError:
        raise ValueError("no refunded amount") from None
    if minor == 0 and obj.get("is_refunded") is True:
        raise ValueError("refunded, but not how much")  # better no answer than a wrong one
    return minor


def read_transaction(obj: Any, *, refunds: bool = False) -> GatewayTransaction:
    """Raises ValueError for anything that isn't a transaction.

    refunds: also how much of it went back. Only for an answer to us: it isn't signed."""
    if not isinstance(obj, Mapping):
        raise ValueError("not a transaction")
    order = obj.get("order")
    order_id = order.get("id") if isinstance(order, Mapping) else order
    transaction_id, amount = obj.get("id"), obj.get("amount_cents")
    if order_id is None or isinstance(amount, bool):
        raise ValueError("not a transaction")
    number = str(transaction_id)
    if isinstance(transaction_id, bool) or not (number.isascii() and number.isdigit()):
        raise ValueError("not a transaction")  # later questions and refunds need its number
    try:
        minor = int(str(amount))
    except ValueError:
        raise ValueError("not a transaction") from None
    live, settled = obj.get("is_live"), obj.get("is_settled")
    return GatewayTransaction(
        id=number,
        order_id=str(order_id),
        amount_minor=minor,
        currency=str(obj.get("currency")),
        integration_id=str(obj.get("integration_id")),
        success=obj.get("success") is True and obj.get("error_occured") is not True,
        pending=obj.get("pending") is True,
        child=obj.get("has_parent_transaction") is True,
        reversed=obj.get("is_refunded") is True or obj.get("is_voided") is True,
        live=live if isinstance(live, bool) else None,
        refunded_minor=_refunded(obj, minor) if refunds else 0,
        settled=settled if isinstance(settled, bool) else None,
    )


class PaymobGateway:
    name = "paymob"

    def __init__(
        self,
        client: ResilientClient,
        *,
        secret_key: str,
        public_key: str,
        api_key: str,
        hmac_secret: str,
        integration_ids: tuple[int, ...],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.integrations = frozenset(str(i) for i in integration_ids)
        self._methods = list(integration_ids)
        self._secret_key = secret_key
        self._public_key = public_key
        self._api_key = api_key
        self._hmac_secret = hmac_secret
        self._clock = clock
        self._token: tuple[str, float] | None = None

    async def create_checkout(self, attempt: CheckoutRequest) -> Checkout:
        first, last = _names(attempt.payer.name)
        body = {
            "amount": attempt.amount.amount_minor,
            "currency": attempt.amount.currency,
            "payment_methods": self._methods,
            "items": [
                {
                    "name": attempt.description[:50],
                    "amount": attempt.amount.amount_minor,
                    "description": attempt.description[:255],
                    "quantity": 1,
                }
            ],
            "billing_data": {
                "first_name": first,
                "last_name": last,
                "email": attempt.payer.email,
                "phone_number": attempt.payer.phone,
                **dict.fromkeys(("apartment", "floor", "street", "building"), "NA"),
                **dict.fromkeys(("city", "state"), "NA"),
                "country": "EGY",
            },
            "special_reference": attempt.reference,
            "expiration": attempt.expires_in,
            "notification_url": attempt.callback_url,
            "redirection_url": attempt.return_url,
        }
        # Never sent twice: the attempt is closed instead, and the payer makes a new one.
        data = await self._call("POST", "/v1/intention/", self._secret_header(), json=body)
        order_id = data.get("intention_order_id")
        secret = data.get("client_secret")
        if order_id is None or not isinstance(secret, str):
            raise GatewayUnavailable("no order in the answer")
        page = urlencode({"publicKey": self._public_key, "clientSecret": secret})
        return Checkout(str(order_id), f"{BASE_URL}/unifiedcheckout/?{page}")

    def read_callback(self, body: bytes, query: Mapping[str, str]) -> Callback:
        given = query.get("hmac", "").lower()
        try:
            message = json.loads(body)
            obj = message["obj"]
            if message["type"] != "TRANSACTION" or not isinstance(obj, dict):
                raise BadSignature
        except (ValueError, KeyError, TypeError, RecursionError):
            raise BadSignature from None
        try:
            # Every way is tried, so the time taken doesn't tell which one fits.
            fits = [
                hmac.compare_digest(sign(obj, self._hmac_secret, empty).encode(), given.encode())
                for empty in _EMPTY
            ]
            if not any(fits):
                raise BadSignature
            if (field := malformed(obj)) is not None:
                # Signed, but not as documented: the payment is found by asking instead.
                log.error("paymob_message_malformed", field=field)
                raise BadSignature
            return Callback(given, read_transaction(obj))
        except (ValueError, RecursionError):  # also text that can't be encoded
            raise BadSignature from None

    async def find_by_order(self, order_id: str) -> GatewayTransaction | None:
        try:
            data = await self._ask(
                "POST", "/api/ecommerce/orders/transaction_inquiry", {"order_id": order_id}
            )
        except GatewayRefused as exc:
            if exc.status == 404:  # nobody has tried to pay this order
                return None
            raise
        return self._transaction(data)

    async def get_transaction(self, transaction_id: str) -> GatewayTransaction:
        return self._transaction(
            await self._ask("GET", f"/api/acceptance/transactions/{int(transaction_id)}"),
            refunds=True,
        )

    async def refund(self, transaction_id: str, amount_minor: int) -> GatewayTransaction:
        """Never sent twice here: without an answer it may have happened (refund_step.py)."""
        body = {"transaction_id": int(transaction_id), "amount_cents": amount_minor}
        return self._transaction(
            await self._call(
                "POST", "/api/acceptance/void_refund/refund", self._secret_header(), json=body
            )
        )

    # --- calls -----------------------------------------------------------------------

    def _secret_header(self) -> dict[str, str]:
        return {"Authorization": f"Token {self._secret_key}"}

    @staticmethod
    def _transaction(data: Mapping[str, Any], *, refunds: bool = False) -> GatewayTransaction:
        try:
            return read_transaction(data, refunds=refunds)
        except ValueError as exc:
            raise GatewayUnavailable("no transaction in the answer") from exc

    async def _ask(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """A question, which can be repeated. A token that no longer works is replaced once."""
        for last in (False, True):
            token = await self._auth_token()
            sent = {**body, "auth_token": token} if body is not None else None
            try:
                return await self._call(
                    method, path, {"Authorization": f"Bearer {token}"}, json=sent, safe=True
                )
            except GatewayRefused as exc:
                if exc.status != 401 or last:
                    raise
                self._token = None
        raise AssertionError("unreachable")  # pragma: no cover

    async def _auth_token(self) -> str:
        now = self._clock()
        if self._token is not None and now < self._token[1]:
            return self._token[0]
        data = await self._call(
            "POST", "/api/auth/tokens", {}, json={"api_key": self._api_key}, safe=True
        )
        token = data.get("token")
        if not isinstance(token, str):
            raise GatewayUnavailable("no token in the answer")
        self._token = (token, now + TOKEN_SECONDS)
        return token

    async def _call(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        *,
        json: dict[str, Any] | None = None,
        safe: bool = False,
    ) -> dict[str, Any]:
        """Never logs a body: they hold keys, links and people."""
        try:
            response = await self.client.request(
                method, BASE_URL + path, safe=safe, headers=headers, json=json
            )
        except (httpx.HTTPError, GatewayError, TimeoutError) as exc:
            raise GatewayUnavailable(type(exc).__name__) from exc
        if response.status_code >= 500 or response.status_code == 429:
            raise GatewayUnavailable(f"answered {response.status_code}")
        if not response.is_success:
            log.warning("paymob_refused", path=path, status=response.status_code)
            raise GatewayRefused(response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise GatewayUnavailable("not JSON") from exc
        if not isinstance(data, dict):
            raise GatewayUnavailable("not an object")
        return data
