"""The region files and the start check: every address a part uses must belong to its region."""

from pathlib import Path

import pytest
from pydantic import AnyHttpUrl

from llm_shared.region import REGIONS_DIR, RegionFileError, host_allowed, load_region, service_addresses
from llm_shared.settings import ServiceSettings, SettingsError, load

UAE = (REGIONS_DIR / "uae.toml").read_text(encoding="utf-8")


class Part(ServiceSettings, frozen=True):
    """A made-up part that uses a database, a fast store and a test model."""

    database_host: str = "postgres"
    valkey_host: str = "valkey"
    test_model_url: AnyHttpUrl | None = None
    public_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8080")


@pytest.mark.parametrize("name", ["uae", "eu", "india", "us"])
def test_every_region_has_a_complete_file(name: str) -> None:
    region = load_region(name)
    assert region.name == name
    assert region.approved_locations and region.provider_hosts
    assert len(region.location_codes()) == len(region.approved_locations), "each location is listed once"


def test_the_uae_file_matches_the_regions_document() -> None:
    uae = load_region("uae")
    assert (uae.time_zone, uae.currency, uae.language) == ("Asia/Dubai", "AED", "en")
    assert "ae.api.openai.com" in uae.provider_hosts


def test_no_region_allows_an_address_of_another() -> None:
    files = {n: load_region(n) for n in ("uae", "eu", "india", "us")}
    for name, region in files.items():
        for other, theirs in files.items():
            if other != name:
                assert not set(region.provider_hosts) & set(theirs.provider_hosts), (name, other)
                assert not region.location_codes() & theirs.location_codes(), (name, other)


@pytest.mark.parametrize(
    ("host", "allowed"),
    [
        ("postgres", True),  # a name inside the copy's own network
        ("test-model:8010", True),
        ("localhost", True),
        ("127.0.0.1", True),
        ("[::1]:5432", True),
        ("ae.api.openai.com", True),
        ("ae.api.openai.com:443", True),
        ("my-model.uaenorth.inference.ml.azure.com", True),
        ("uaenorth.inference.ml.azure.com", False),  # the pattern needs a name in front
        ("evil-uaenorth.inference.ml.azure.com", False),
        ("eu.api.openai.com", False),
        ("api.openai.com", False),  # OpenAI's address without a region
        ("10.0.0.5", False),  # a private network can reach another region
        ("", False),
        # A plain number is a public IP address in disguise: 134744072 and 0x8080808 both mean 8.8.8.8.
        ("134744072", False),
        ("0x8080808", False),
        ("0X8080808:443", False),
        ("0177.0.0.1", True),  # 127.0.0.1 written in octal
        ("2130706433", True),  # 127.0.0.1 as one number
    ],
)
def test_which_addresses_belong_to_the_uae(host: str, allowed: bool) -> None:
    uae = load_region("uae")
    assert host_allowed(host, uae.provider_hosts) is allowed


def test_settings_name_every_address_they_point_at() -> None:
    part = Part(test_model_url=AnyHttpUrl("http://test-model:8010"))
    assert service_addresses(part) == {
        "DATABASE_HOST": "postgres",
        "VALKEY_HOST": "valkey",
        "TEST_MODEL_URL": "test-model",
    }


def test_the_built_in_names_start_in_every_region() -> None:
    for name in ("uae", "eu", "india", "us"):
        assert load(Part, {"REGION": name}).region == name


def test_an_unknown_region_stops_the_start() -> None:
    with pytest.raises(SettingsError) as caught:
        load(Part, {"REGION": "mars"})
    assert caught.value.problems == [
        "REGION is 'mars', but there is no settings file for it. Known regions: eu, india, uae, us."
    ]


def test_a_data_store_outside_the_region_stops_the_start() -> None:
    with pytest.raises(SettingsError) as caught:
        load(Part, {"DATABASE_HOST": "gateway.postgres.database.azure.com", "VALKEY_HOST": "cache.eu.example.org"})
    assert [p.split(" ")[0] for p in caught.value.problems] == ["DATABASE_HOST", "VALKEY_HOST"]
    assert "not an address of the uae region" in caught.value.problems[0]


def test_a_number_that_means_a_public_address_stops_the_start() -> None:
    with pytest.raises(SettingsError) as caught:
        load(Part, {"DATABASE_HOST": "134744072", "VALKEY_HOST": "0x8080808"})
    assert [p.split(" ")[0] for p in caught.value.problems] == ["DATABASE_HOST", "VALKEY_HOST"]


def test_a_listed_data_store_starts(tmp_path: Path) -> None:
    own = tmp_path / "uae.toml"
    own.write_text(UAE.replace("service_hosts = []", 'service_hosts = ["gateway.postgres.database.azure.com"]'))
    settings = load(Part, {"REGION_FILE": str(own), "DATABASE_HOST": "gateway.postgres.database.azure.com"})
    assert settings.database_host == "gateway.postgres.database.azure.com"


def test_an_empty_region_file_setting_means_the_built_in_file() -> None:
    assert load(Part, {"REGION_FILE": ""}).region_file is None


def test_a_region_file_for_another_region_stops_the_start(tmp_path: Path) -> None:
    own = tmp_path / "mine.toml"
    own.write_text(UAE)
    with pytest.raises(SettingsError, match="describes 'uae'"):
        load(Part, {"REGION": "eu", "REGION_FILE": str(own)})


def test_a_missing_region_file_stops_the_start(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match="REGION_FILE names a file that does not exist"):
        load(Part, {"REGION_FILE": str(tmp_path / "nothing.toml")})


@pytest.mark.parametrize(
    ("change", "named"),
    [
        (('currency = "AED"', 'currency = "dirham"'), "currency"),
        (("provider_hosts = [", 'provider_hosts = ["https://ae.api.openai.com",'), "provider_hosts"),
        (('name = "uae"', 'name = "uae"\nextra = 1'), "extra"),
        (("[[approved_locations]]", "[[approved_locations]]\nnot toml"), "cannot be read"),
    ],
)
def test_a_wrong_region_file_stops_the_start(tmp_path: Path, change: tuple[str, str], named: str) -> None:
    own = tmp_path / "uae.toml"
    own.write_text(UAE.replace(*change, 1))
    with pytest.raises(RegionFileError, match=named):
        load_region("uae", own)


def test_production_needs_the_region_s_own_web_address(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match="PUBLIC_URL is http://localhost:8080/"):
        load(Part, {"ENVIRONMENT": "production"})
    own = tmp_path / "uae.toml"
    own.write_text(UAE.replace("https://uae.example.com", "https://ai.northwind.example"))
    env = {"ENVIRONMENT": "production", "REGION_FILE": str(own), "PUBLIC_URL": "https://ai.northwind.example"}
    assert load(Part, env).environment == "production"


# Where a provider account may point --------------------------------------------------------------------------

UAE_REGION = load_region("uae")


@pytest.mark.parametrize(
    ("host", "own_server", "refused"),
    [
        ("ae.api.openai.com", False, False),
        ("api.openai.com", False, False),  # not refused: saved, but not allowed here (see below)
        ("localhost:11434", False, True),  # an internal system, reached through the provider form
        ("ollama", False, True),
        ("10.0.0.5", False, True),
        ("192.168.1.20:8000", False, True),
        ("[::1]:8000", False, True),
        ("8.8.8.8", False, True),  # a provider has a name: a bare number hides where it goes
        ("ollama:11434", True, False),  # our own server on the private network
        ("10.0.0.5:8000", True, False),
        ("[::1]:8000", True, False),  # our own server on this computer, over IPv6
        ("169.254.169.254", True, True),  # the cloud machine's own keys: never, not even for our own servers
        ("[fe80::1]", True, True),
        ("metadata.google.internal", True, True),
        ("", False, True),
        ("ae.api.openai.com/v1", False, True),
        ("user@ae.api.openai.com", False, True),
    ],
)
def test_which_provider_addresses_are_refused(host: str, own_server: bool, refused: bool) -> None:
    from llm_shared.region import provider_address_refusal

    assert (provider_address_refusal(host, own_server=own_server) is not None) == refused


@pytest.mark.parametrize(
    ("host", "own_server", "allowed"),
    [
        ("ae.api.openai.com", False, True),
        ("api.openai.com", False, False),  # OpenAI, but processing outside the UAE
        ("model.uaenorth.inference.ml.azure.com", True, True),  # our own server with a public name: listed
        ("my-own-box.example.com", True, False),  # our own server, but at a public name the region does not list
        ("test-model:8010", True, True),  # the built-in test model: on every region's list of our own servers
        ("ollama:11434", True, False),  # our own server, but not on the list: no customer may point at the network
        ("postgres:5432", True, False),  # the product's own database, which a customer must never reach
        ("valkey", True, False),
        ("127.0.0.1:8000", True, False),
    ],
)
def test_which_provider_addresses_are_allowed_here(host: str, own_server: bool, allowed: bool) -> None:
    from llm_shared.region import provider_allowed_here

    assert provider_allowed_here(host, UAE_REGION, own_server=own_server) == allowed


@pytest.mark.parametrize(
    ("ip", "own_server", "refused"),
    [
        ("20.233.10.5", False, False),
        ("10.0.0.5", False, True),  # a public name that leads to an internal system
        ("127.0.0.1", False, True),
        ("::ffff:10.0.0.5", False, True),
        ("100.64.0.1", False, True),  # shared address space, inside some networks
        ("10.0.0.5", True, False),
        ("::1", True, False),
        ("169.254.169.254", True, True),
        ("fd00:ec2::254", True, True),
        ("100.100.100.200", True, True),
        ("0.0.0.0", True, True),  # noqa: S104  (an address a name may lead to, checked here; nothing listens)
        ("224.0.0.1", True, True),
    ],
)
def test_which_looked_up_addresses_are_refused(ip: str, own_server: bool, refused: bool) -> None:
    from llm_shared.region import looked_up_address_refusal

    assert (looked_up_address_refusal(ip, own_server=own_server) is not None) == refused


@pytest.mark.parametrize(
    ("address", "parts"),
    [("ollama:11434", ("ollama", 11434)), ("AE.api.openai.com.", ("ae.api.openai.com", None)), ("[::1]:8", ("::1", 8))],
)
def test_an_address_splits_into_host_and_port(address: str, parts: tuple[str, int | None]) -> None:
    from llm_shared.region import split_address

    assert split_address(address) == parts


def test_our_own_servers_must_be_on_the_region_list() -> None:
    from llm_shared.region import provider_allowed_here

    ours = UAE_REGION.model_copy(update={"own_server_hosts": ["ollama", "10.0.0.7"]})
    assert provider_allowed_here("ollama:11434", ours, own_server=True)
    assert provider_allowed_here("10.0.0.7:8000", ours, own_server=True)
    assert not provider_allowed_here("ollama:11434", ours, own_server=False)  # only when marked as ours
    assert not provider_allowed_here("postgres", ours, own_server=True)


@pytest.mark.parametrize("own_server", [False, True])
@pytest.mark.parametrize(
    "host",
    ["10.1", "169.254.43518", "0251.0376.0251.0376", "0x7f.1", "2130706433", "a" * 70 + ".internal", "x" * 254],
)
def test_short_number_forms_and_overlong_names_are_refused(host: str, own_server: bool) -> None:
    from llm_shared.region import provider_address_refusal

    assert provider_address_refusal(host, own_server=own_server) is not None
