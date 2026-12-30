import ssl
import subprocess

from aiohttp.test_utils import TestServer
import pytest

from custom_components.frigate_https.const import DOMAIN
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .fake_frigate import FakeFrigate


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    return


@pytest.fixture(scope="session")
def tls(tmp_path_factory):
    d = tmp_path_factory.mktemp("tls")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=frigate", "-keyout", d / "k", "-out", d / "c"],
                   check=True, capture_output=True)
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(d / "c", d / "k")
    return ctx


@pytest.fixture
async def frigate(tls, socket_enabled):
    fake = FakeFrigate()
    server = TestServer(fake.app, scheme="https")
    await server.start_server(ssl=tls)
    fake.url = f"https://127.0.0.1:{server.port}"
    yield fake
    await server.close()


@pytest.fixture
def data(frigate):
    return {"url": frigate.url, "username": "homeassistant", "password": "secret",
            "verify_ssl": False}


@pytest.fixture
async def entry(hass, data):
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture(scope="session", autouse=True)
def mock_bluetooth_adapters():
    """Le Bluetooth n'est pas utilisé ici."""
    yield
