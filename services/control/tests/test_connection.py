"""Step 1.14: the one small call that tests a provider account, and the rules for where it may go.

No outside service is contacted: the network is replaced here, and the call to our own server is tested against a
real stand-in in test_providers.py. What matters most is where a call may not go, and that a secret never shows.
"""

import asyncio
from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr

from llm_control.connection import Answer, LookUp, ProviderCalls, Target
from llm_shared.region import load_region

UAE = load_region("uae").model_copy(update={"own_server_hosts": ["ollama", "llm.internal"]})
SECRET = SecretStr("made-up-key-" + "4f2a" * 6)
PUBLIC = "20.233.10.5"  # a public address, as a provider's name leads to


def names(table: dict[str, list[str]]) -> LookUp:
    async def look_up(host: str, port: int) -> list[str]:
        if host not in table:
            raise OSError("not found")
        return table[host]

    return look_up


def calls(answer: Callable[[httpx.Request], httpx.Response]) -> tuple[list[httpx.Request], httpx.MockTransport]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer(request)

    return seen, httpx.MockTransport(handle)


def openai(host: str = "ae.api.openai.com") -> Target:
    return Target("openai", host, "/v1", is_self_hosted=False, plain_http=False)


def run(provider: ProviderCalls, target: Target, secret: SecretStr | None = SECRET) -> Answer:
    return asyncio.run(provider.test(target, secret))


def test_a_working_account_is_called_once_at_the_address_its_name_led_to() -> None:
    seen, transport = calls(lambda _: httpx.Response(200, json={"data": []}))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"ae.api.openai.com": [PUBLIC]}))
    assert run(provider, openai()) == Answer(True, "The provider answered.")
    (request,) = seen
    assert request.method == "GET" and request.url.host == PUBLIC and request.url.path == "/v1/models"
    assert request.url.scheme == "https" and request.extensions["sni_hostname"] == "ae.api.openai.com"
    assert request.headers["host"] == "ae.api.openai.com"  # the certificate is checked for the name, not the number
    assert request.headers["authorization"] == f"Bearer {SECRET.get_secret_value()}"


@pytest.mark.parametrize("ip", ["10.0.0.5", "127.0.0.1", "169.254.169.254", "::1", "fd00:ec2::254"])
def test_a_public_name_that_leads_inside_is_never_called(ip: str) -> None:
    seen, transport = calls(lambda _: httpx.Response(200))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"ae.api.openai.com": [PUBLIC, ip]}))
    answer = run(provider, openai())
    assert not answer.is_working
    assert "private network" in answer.message or "cloud machine" in answer.message
    assert seen == []  # one bad address is enough: the name could switch to it at any time


def test_an_address_the_region_does_not_list_is_never_called() -> None:
    seen, transport = calls(lambda _: httpx.Response(200))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"api.openai.com": [PUBLIC]}))
    answer = run(provider, openai("api.openai.com"))
    assert answer == Answer(False, "The region does not list this address, so no call goes there.")
    assert seen == []


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (401, "The provider refused the secret."),
        (403, "The provider refused the secret."),
        (404, "The provider answered with code 404. Check the address."),
        (302, "The provider answered with code 302. Check the address."),  # a redirect is never followed
        (500, "The provider answered with code 500. Check the address."),
    ],
)
def test_what_a_failed_answer_says(status: int, message: str) -> None:
    echo = f"Your key {SECRET.get_secret_value()} is wrong"  # some services repeat what they were sent
    seen, transport = calls(lambda _: httpx.Response(status, text=echo, headers={"location": "http://10.0.0.5/"}))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"ae.api.openai.com": [PUBLIC]}))
    assert run(provider, openai()) == Answer(False, message)
    assert len(seen) == 1


def test_a_provider_that_cannot_be_reached() -> None:
    def broken(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"refused, while sending {SECRET.get_secret_value()}")

    _, transport = calls(broken)
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"ae.api.openai.com": [PUBLIC]}))
    answer = run(provider, openai())
    assert answer == Answer(False, "The provider could not be reached.")
    assert SECRET.get_secret_value() not in repr(answer)


def test_a_name_that_cannot_be_found() -> None:
    _, transport = calls(lambda _: httpx.Response(200))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({}))
    assert run(provider, openai()) == Answer(False, "The name of the server could not be found.")


def test_our_own_server_on_the_private_network_is_called_without_tls_and_without_a_key() -> None:
    seen, transport = calls(lambda _: httpx.Response(200, json={"data": []}))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"ollama": ["10.0.0.7"]}))
    target = Target("openai_compatible", "ollama:11434", "/v1", is_self_hosted=True, plain_http=True)
    assert run(provider, target, None).is_working
    (request,) = seen
    assert str(request.url) == "http://10.0.0.7:11434/v1/models" and "authorization" not in request.headers
    assert request.headers["host"] == "ollama:11434"


def test_a_provider_whose_connection_comes_later_is_not_called() -> None:
    seen, transport = calls(lambda _: httpx.Response(200))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({}))
    target = Target("bedrock", "bedrock-runtime.us-east-1.amazonaws.com", "", is_self_hosted=False, plain_http=False)
    answer = run(provider, target)
    assert answer == Answer(False, "Connections to this provider come in a later step.")
    assert seen == []


def test_when_one_checked_address_does_not_connect_the_next_one_is_tried() -> None:
    def first_is_down(request: httpx.Request) -> httpx.Response:
        if request.url.host == "20.233.10.5":
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"data": []})

    seen, transport = calls(first_is_down)
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"ae.api.openai.com": [PUBLIC, "20.233.10.6"]}))
    assert run(provider, openai()).is_working
    assert [r.url.host for r in seen] == [PUBLIC, "20.233.10.6"]


def test_our_own_server_is_called_over_tls_unless_it_is_marked_plain() -> None:
    seen, transport = calls(lambda _: httpx.Response(200, json={"data": []}))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"llm.internal": ["10.0.0.8"]}))
    target = Target("openai_compatible", "llm.internal:8443", "/v1", is_self_hosted=True, plain_http=False)
    assert run(provider, target).is_working
    (request,) = seen
    assert str(request.url) == "https://10.0.0.8:8443/v1/models"
    assert request.extensions["sni_hostname"] == "llm.internal"


def test_a_secret_that_cannot_be_sent_is_a_plain_failure_that_does_not_show_it() -> None:
    _, transport = calls(lambda _: httpx.Response(200))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"ae.api.openai.com": [PUBLIC]}))
    answer = run(provider, openai(), SecretStr("made-up-kéy-0000"))
    assert answer == Answer(False, "The secret has characters a provider cannot accept.")


def test_a_name_the_system_cannot_look_up_is_not_found() -> None:
    async def too_long(host: str, port: int) -> list[str]:
        raise UnicodeError("label too long")

    _, transport = calls(lambda _: httpx.Response(200))
    provider = ProviderCalls(UAE, transport=transport, look_up=too_long)
    assert run(provider, openai()) == Answer(False, "The name of the server could not be found.")


# Anthropic and Microsoft Foundry (step 1.21) --------------------------------------------------------------------

US = load_region("us")
ANTHROPIC = Target("anthropic", "api.anthropic.com", "/v1", is_self_hosted=False, plain_http=False)
FOUNDRY_HOST = "example-trading-uae.services.ai.azure.com"  # made up; a copy's owner lists each one exactly
FOUNDRY = Target("azure_foundry", FOUNDRY_HOST, "", is_self_hosted=False, plain_http=False)


def test_anthropic_takes_its_key_in_its_own_header_with_the_api_version() -> None:
    listed = {"data": [{"type": "model", "id": "claude-opus-5-6"}, {"type": "model", "id": "claude-haiku-5-5"}]}
    seen, transport = calls(lambda _: httpx.Response(200, json={**listed, "has_more": False}))
    provider = ProviderCalls(US, transport=transport, look_up=names({"api.anthropic.com": ["160.79.104.10"]}))
    assert run(provider, ANTHROPIC) == Answer(True, "The provider answered.")
    assert asyncio.run(provider.models(ANTHROPIC, SECRET)) == ["claude-haiku-5-5", "claude-opus-5-6"]
    for request in seen:
        assert request.url.path == "/v1/models" and request.url.params["limit"] == "1000"  # one page of all
        assert request.headers["x-api-key"] == SECRET.get_secret_value() and "authorization" not in request.headers
        assert request.headers["anthropic-version"] == "2026-10-21"


def test_anthropic_is_not_called_from_a_region_that_does_not_list_it() -> None:
    seen, transport = calls(lambda _: httpx.Response(200))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({"api.anthropic.com": ["160.79.104.10"]}))
    assert run(provider, ANTHROPIC) == Answer(False, "The region does not list this address, so no call goes there.")
    assert seen == []


def test_a_foundry_resource_is_tested_at_its_own_address_with_the_key_in_azures_header() -> None:
    region = UAE.model_copy(update={"provider_hosts": [*UAE.provider_hosts, FOUNDRY_HOST]})
    seen, transport = calls(lambda _: httpx.Response(200, json={"object": "list", "data": [{"id": "gpt-5.6"}]}))
    provider = ProviderCalls(region, transport=transport, look_up=names({FOUNDRY_HOST: [PUBLIC]}))
    assert run(provider, FOUNDRY) == Answer(True, "The provider answered.")
    (request,) = seen
    assert request.url.path == "/openai/v1/models" and "api-version" not in request.url.params
    assert request.headers["api-key"] == SECRET.get_secret_value() and "authorization" not in request.headers
    assert request.headers["host"] == FOUNDRY_HOST


def test_a_foundry_resource_the_region_does_not_list_exactly_is_never_called() -> None:
    seen, transport = calls(lambda _: httpx.Response(200))
    provider = ProviderCalls(UAE, transport=transport, look_up=names({FOUNDRY_HOST: [PUBLIC]}))
    assert not run(provider, FOUNDRY).is_working
    assert seen == []
