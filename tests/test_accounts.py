"""The SDK against a fake server that answers from the shared contract (contract/accounts-contract.v1.json)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from technas_accounts import AsyncTechnasAccounts, TechnasAccounts, TechnasError

CONTRACT = json.loads((Path(__file__).parent.parent / "contract" / "accounts-contract.v1.json").read_text())
ROUTES = {(r["method"], r["path"]): r for r in CONTRACT["routes"]}
UID = CONTRACT["user_id"]
SECRET = "tps_test_pk_demo12345678.whsec_demo"


class Fake:
    def __init__(self, answer=None):
        self.seen: list[httpx.Request] = []
        self.answer = answer

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.answer is not None:
            return self.answer
        route = ROUTES[(request.method, request.url.path)]
        if "request" in route:
            assert json.loads(request.content) == route["request"], route["name"]
        if "query" in route:
            assert dict(request.url.params) == route["query"], route["name"]
        return httpx.Response(route["status"], json=route["response"])


def sdk(fake: Fake) -> TechnasAccounts:
    return TechnasAccounts(SECRET, http_client=httpx.Client(transport=httpx.MockTransport(fake)))


def test_every_route_of_the_contract_is_spoken():
    fake = Fake()
    t = sdk(fake)
    assert t.config().issuer.endswith("/realms/app-demo") and t.config().methods == ["email", "whatsapp"]
    check = t.tokens.verify("eyJhbGciOiJSUzI1NiJ9.demo.signature")
    assert check.valid and check.user_id == UID and check.phone == "+22890000002" and check.roles == ["admin"]
    user = t.users.resolve(phone="+22890000002", proof="verified")
    assert user.id == UID and user.created and user.phone_verified
    page = t.users.list(search="awa", page_size=10)
    assert page.total == 1 and page.users[0].name == "Awa Mensah" and page.users[0].roles is None
    one = t.users.get(UID)
    assert one.roles == ["admin"] and one.open_sessions == 1 and one.methods == ["whatsapp"]
    assert t.users.set_roles(UID, ["admin"]) == ["admin"]
    assert t.users.disable(UID) is None
    assert t.users.revoke_sessions(UID) == 2
    assert t.roles.list() == ["admin", "staff"] and t.roles.declare(["staff"]) == ["admin", "staff"]
    spoken = {(r.method, r.url.path) for r in fake.seen}
    assert spoken == set(ROUTES), "a route of the contract has no SDK method (or the reverse)"


def test_only_the_api_key_part_of_the_secret_travels_and_never_in_the_url():
    fake = Fake()
    sdk(fake).roles.list()
    sent = fake.seen[0]
    assert sent.headers["authorization"] == "Bearer pk_demo12345678"
    assert "whsec_demo" not in str(sent.url) + json.dumps(dict(sent.headers))
    assert sent.headers["user-agent"].startswith("technas-accounts-python/")


def test_the_secret_is_read_from_the_environment_and_never_quoted(monkeypatch):
    for name in ("TECHNAS_SECRET", "TECHNAS_PAY_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(TechnasError) as refused:
        TechnasAccounts("not-a-secret-value").roles.list()
    assert refused.value.code == "invalid_secret" and "not-a-secret-value" not in str(refused.value)
    monkeypatch.setenv("TECHNAS_PAY_SECRET", SECRET)
    fake = Fake()
    t = TechnasAccounts(http_client=httpx.Client(transport=httpx.MockTransport(fake)))
    assert t.test_mode and t.roles.list() == ["admin", "staff"]


@pytest.mark.parametrize("error", CONTRACT["errors"], ids=lambda e: e["body"]["code"])
def test_errors_carry_a_stable_code(error):
    t = sdk(Fake(httpx.Response(error["status"], json=error["body"])))
    with pytest.raises(TechnasError) as raised:
        t.users.get(UID)
    assert raised.value.code == error["body"]["code"] and raised.value.status == error["status"]
    assert raised.value.retryable is error["retryable"]


def test_nothing_leaves_for_a_bad_argument():
    fake = Fake()
    t = sdk(fake)
    for bad in (lambda: t.users.get("../balance"), lambda: t.users.resolve(), lambda: t.users.list(page_size=500),
                lambda: t.users.resolve(phone="+22890000002", email="a@b.fr"), lambda: t.users.set_roles(UID, "admin")):
        with pytest.raises(TechnasError):
            bad()
    assert t.tokens.verify("short").valid is False
    assert fake.seen == []


def test_a_rejected_token_is_an_answer_not_an_exception():
    t = sdk(Fake(httpx.Response(200, json={"valid": False, "reason": "expired"})))
    check = t.tokens.verify("x" * 40)
    assert check.valid is False and check.reason == "expired" and check.user_id is None


def test_an_unreachable_server_is_a_retryable_error():
    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    t = TechnasAccounts(SECRET, http_client=httpx.Client(transport=httpx.MockTransport(down)))
    with pytest.raises(TechnasError) as raised:
        t.roles.list()
    assert raised.value.code == "unavailable" and raised.value.retryable


async def test_the_async_client_speaks_the_same_contract():
    fake = Fake()
    async with AsyncTechnasAccounts(SECRET, http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake))) as t:
        assert (await t.users.resolve(phone="+22890000002", proof="verified")).id == UID
        assert (await t.users.get(UID)).roles == ["admin"]
        assert (await t.tokens.verify("eyJhbGciOiJSUzI1NiJ9.demo.signature")).valid
        assert await t.roles.list() == ["admin", "staff"]
        assert (await t.config()).client_id == "demo-app"
