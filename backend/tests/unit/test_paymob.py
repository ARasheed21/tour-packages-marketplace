"""The Paymob adapter against its documented messages. No network."""

import hashlib
import hmac
import json
from typing import Any

import httpx
import pytest

from app.contracts.payments import Money, Payer
from app.gateway import ResilientClient, RetryPolicy
from app.modules.payments.gateways.paymob import PaymobGateway, read_transaction, sign, signed_text
from app.modules.payments.ports import (
    BadSignature,
    CheckoutRequest,
    GatewayRefused,
    GatewayUnavailable,
)

SECRET = "hmac-secret"
OBJ: dict[str, Any] = {
    "id": 2556706,
    "pending": False,
    "amount_cents": 750050,
    "success": True,
    "is_auth": False,
    "is_capture": False,
    "is_standalone_payment": True,
    "is_voided": False,
    "is_refunded": False,
    "is_3d_secure": True,
    "integration_id": 6741,
    "has_parent_transaction": False,
    "order": {"id": 4778239, "merchant_order_id": "ours"},
    "created_at": "2026-12-22T10:33:44.592345",
    "currency": "EGP",
    "error_occured": False,
    "owner": 4705,
    "source_data": {"type": "card", "pan": "2346", "sub_type": "MasterCard"},
    "is_live": False,
}
# Written out by hand, in the documented order: a change of the list or of how a value is
# written has to fail here.
TEXT = (
    "7500502026-12-22T10:33:44.592345EGPfalsefalse25567066741truefalsefalsefalsetruefalse"
    "47782394705false2346MasterCardcardtrue"
)


def _gateway(answer: Any = None, clock: Any = None) -> PaymobGateway:
    transport = httpx.MockTransport(answer or (lambda _: httpx.Response(500)))
    client = ResilientClient(
        "paymob", timeout=1.0, retry=RetryPolicy(attempts=1), transport=transport
    )
    more = {"clock": clock} if clock else {}
    return PaymobGateway(
        client,
        secret_key="sk_test_1",
        public_key="pk_test_1",
        api_key="api",
        hmac_secret=SECRET,
        integration_ids=(6741, 6742),
        **more,
    )


def _message(obj: dict[str, Any], type_: str = "TRANSACTION") -> bytes:
    return json.dumps({"type": type_, "obj": obj}).encode()


REQUEST = CheckoutRequest(
    reference="attempt-1",
    amount=Money(amount_minor=750050, currency="EGP"),
    payer=Payer(name="Mona", email="mona@example.com", phone="+201000000000"),
    description="Nile Cruise " * 10,
    expires_in=3600,
    callback_url="https://site/api/v1/payments/callbacks/paymob",
    return_url="https://site/back",
)


def test_the_signature_covers_the_documented_fields_in_order() -> None:
    assert signed_text(OBJ) == TEXT
    expected = hmac.new(SECRET.encode(), TEXT.encode(), hashlib.sha512).hexdigest()
    assert sign(OBJ, SECRET) == expected
    assert sign(OBJ | {"order": 4778239}, SECRET) == expected


def test_a_signed_message_is_read() -> None:
    signature = sign(OBJ, SECRET)
    callback = _gateway().read_callback(_message(OBJ), {"hmac": signature.upper()})
    found = callback.transaction
    assert (callback.signature, found.id, found.order_id) == (signature, "2556706", "4778239")
    assert (found.amount_minor, found.currency, found.integration_id) == (750050, "EGP", "6741")
    assert found.success and not found.pending and not found.child and found.live is False


@pytest.mark.parametrize("empty", ["", "null", "None"])
def test_empty_values_may_be_written_in_three_ways(empty: str) -> None:
    obj = OBJ | {"source_data": {"type": "wallet", "pan": None, "sub_type": None}}
    callback = _gateway().read_callback(_message(obj), {"hmac": sign(obj, SECRET, empty)})
    assert callback.transaction.success


@pytest.mark.parametrize(
    "change",
    [{"amount_cents": 1}, {"success": False}, {"order": {"id": 1}}, {"id": 1}, {"pending": True}],
)
def test_a_changed_message_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(BadSignature):
        _gateway().read_callback(_message(OBJ | change), {"hmac": sign(OBJ, SECRET)})


@pytest.mark.parametrize(
    ("body", "query"),
    [
        (_message(OBJ), {}),
        (_message(OBJ), {"hmac": ""}),
        (_message(OBJ), {"hmac": "é"}),
        (_message(OBJ), {"hmac": sign(OBJ, "another secret")}),
        (_message(OBJ, "TOKEN"), {"hmac": sign(OBJ, SECRET)}),
        (b"{}", {"hmac": sign({}, SECRET)}),
        (b"[1]", {"hmac": "x"}),
        (b"\xff", {"hmac": "x"}),
        (b"[" * 60_000, {"hmac": "x"}),
        (_message({"id": None}), {"hmac": sign({"id": None}, SECRET)}),
    ],
)
def test_anything_else_is_refused(body: bytes, query: dict[str, str]) -> None:
    with pytest.raises(BadSignature):
        _gateway().read_callback(body, query)


def test_what_a_transaction_says() -> None:
    assert not read_transaction(OBJ | {"error_occured": True}).success
    assert not read_transaction(OBJ | {"success": "true"}).success  # only a real true counts
    assert read_transaction(OBJ | {"has_parent_transaction": True}).child
    assert read_transaction(OBJ | {"is_refunded": True}).reversed
    assert read_transaction(OBJ | {"is_voided": True}).reversed
    for bad in (None, [], {"id": 1}, OBJ | {"amount_cents": "1.5"}, OBJ | {"amount_cents": True}):
        with pytest.raises(ValueError):
            read_transaction(bad)


async def test_a_page_is_asked_for_once_and_its_link_is_built() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"intention_order_id": 99, "client_secret": "cs/1"})

    checkout = await _gateway(answer).create_checkout(REQUEST)
    assert checkout.order_id == "99"
    assert checkout.url == (
        "https://accept.paymob.com/unifiedcheckout/?publicKey=pk_test_1&clientSecret=cs%2F1"
    )
    [request] = seen
    assert request.url == "https://accept.paymob.com/v1/intention/"
    assert request.headers["Authorization"] == "Token sk_test_1"
    body = json.loads(request.content)
    assert (body["amount"], body["currency"]) == (750050, "EGP")
    assert body["payment_methods"] == [6741, 6742]
    assert sum(i["amount"] * i["quantity"] for i in body["items"]) == body["amount"]
    assert len(body["items"][0]["name"]) <= 50
    assert body["billing_data"]["first_name"] == body["billing_data"]["last_name"] == "Mona"
    assert body["special_reference"] == "attempt-1" and body["expiration"] == 3600
    assert body["notification_url"].endswith("/payments/callbacks/paymob")


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(500), GatewayUnavailable),
        (httpx.Response(429), GatewayUnavailable),
        (httpx.Response(200, text="<html>"), GatewayUnavailable),
        (httpx.Response(200, json=[]), GatewayUnavailable),
        (httpx.Response(200, json={}), GatewayUnavailable),
        (httpx.Response(401, json={}), GatewayRefused),
        (httpx.Response(400, json={}), GatewayRefused),
    ],
)
async def test_answers_that_make_no_page(response: httpx.Response, error: type[Exception]) -> None:
    calls = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return response

    with pytest.raises(error):
        await _gateway(answer).create_checkout(REQUEST)
    assert len(calls) == 1  # a second try could make a second order


async def test_no_answer_at_all() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(GatewayUnavailable):
        await _gateway(answer).create_checkout(REQUEST)


async def test_an_order_is_looked_up_with_a_token_that_is_kept() -> None:
    now, tokens, answers = [0.0], [], [httpx.Response(200, json=OBJ)] * 5

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/tokens":
            assert json.loads(request.content) == {"api_key": "api"}
            tokens.append(f"t{len(tokens)}")
            return httpx.Response(201, json={"token": tokens[-1]})
        assert request.headers["Authorization"] == f"Bearer {tokens[-1]}"
        assert json.loads(request.content)["order_id"] == "4778239"
        return answers.pop(0)

    gateway = _gateway(answer, clock=lambda: now[0])
    for _ in range(2):
        found = await gateway.find_by_order("4778239")
        assert found is not None and found.id == "2556706"
    assert len(tokens) == 1
    now[0] = 51 * 60
    await gateway.find_by_order("4778239")
    assert len(tokens) == 2
    # A token that stopped working early is replaced once.
    answers[:] = [httpx.Response(401, json={}), httpx.Response(200, json=OBJ)]
    assert await gateway.find_by_order("4778239") is not None
    assert len(tokens) == 3
    answers[:] = [httpx.Response(404, json={})]
    assert await gateway.find_by_order("4778239") is None
    answers[:] = [httpx.Response(401, json={})] * 2
    with pytest.raises(GatewayRefused):
        await gateway.find_by_order("4778239")


# --- refunds -------------------------------------------------------------------------------


def test_what_went_back_of_a_transaction() -> None:
    def total(**changes: Any) -> int:
        return read_transaction(OBJ | changes, refunds=True).refunded_minor

    assert total() == total(refunded_amount_cents=None) == 0
    assert total(refunded_amount_cents=100, is_refunded=True) == 100
    assert total(refunded_amount_cents="100") == 100
    assert total(is_voided=True) == 750050
    with pytest.raises(ValueError):  # refunded, but not how much: nothing may be sent then
        total(is_refunded=True)
    with pytest.raises(ValueError):
        total(refunded_amount_cents="1.5")
    # A message isn't believed about it: the amount isn't signed.
    assert read_transaction(OBJ | {"refunded_amount_cents": 100}).refunded_minor == 0
    assert read_transaction(OBJ | {"is_refunded": True}).reversed


async def test_a_refund_is_asked_for_once() -> None:
    seen: list[httpx.Request] = []
    answers = [
        httpx.Response(
            201, json=OBJ | {"id": 7, "amount_cents": 100, "has_parent_transaction": True}
        ),
        httpx.Response(400, json={"message": "Insufficient balance"}),
        httpx.Response(502),
        httpx.Response(200, json={"detail": "?"}),
    ]

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answers.pop(0)

    gateway = _gateway(answer)
    refund = await gateway.refund("2556706", 100)
    assert (refund.id, refund.amount_minor, refund.child, refund.success) == ("7", 100, True, True)
    with pytest.raises(GatewayRefused):
        await gateway.refund("2556706", 100)
    for _ in range(2):  # it may have happened
        with pytest.raises(GatewayUnavailable):
            await gateway.refund("2556706", 100)
    assert len(seen) == 4
    assert seen[0].url == "https://accept.paymob.com/api/acceptance/void_refund/refund"
    assert seen[0].headers["Authorization"] == "Token sk_test_1"
    assert json.loads(seen[0].content) == {"transaction_id": 2556706, "amount_cents": 100}


@pytest.mark.parametrize(("sent", "settled"), [(True, True), (False, False), (None, None)])
def test_whether_the_money_was_transferred_to_us(sent: bool | None, settled: bool | None) -> None:
    """The field isn't documented, so it may be missing."""
    assert read_transaction(OBJ | ({} if sent is None else {"is_settled": sent})).settled is settled


CUTS: list[dict[str, Any]] = [
    # The same text as TEXT, cut in other places.
    {"has_parent_transaction": "false2", "id": 556706},
    {"has_parent_transaction": "fals", "id": "e2556706"},
    {"amount_cents": 7500502, "created_at": "026-12-22T10:33:44.592345"},
    {"created_at": "2026-12-22T10:33:44.592345E", "currency": "GP"},
    {"is_voided": "false4", "order": {"id": 7782394705}, "owner": ""},
    {"id": "2556706"},
]


@pytest.mark.parametrize("cut", CUTS)
def test_one_signature_fits_one_message(cut: dict[str, Any]) -> None:
    changed = OBJ | cut
    signature = sign(OBJ, SECRET)
    if cut is not CUTS[4]:  # that one also leaves a value out
        assert sign(changed, SECRET) == signature
    with pytest.raises(BadSignature):
        _gateway().read_callback(_message(changed), {"hmac": signature})


@pytest.mark.parametrize("name", ["owner", "is_auth", "created_at", "integration_id"])
def test_every_signed_field_has_its_documented_type(name: str) -> None:
    changed = OBJ | {name: None}
    with pytest.raises(BadSignature):
        _gateway().read_callback(_message(changed), {"hmac": sign(changed, SECRET)})


def test_text_that_cannot_be_encoded_is_refused() -> None:
    body = _message(OBJ | {"currency": "\ud800"})
    with pytest.raises(BadSignature):
        _gateway().read_callback(body, {"hmac": "x"})


@pytest.mark.parametrize("number", ["e2556706", "", "-1", True, None, 1.5])
def test_a_transaction_has_a_number(number: Any) -> None:
    with pytest.raises(ValueError, match="not a transaction"):
        read_transaction(OBJ | {"id": number})
