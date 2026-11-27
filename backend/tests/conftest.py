import pytest

from backend.services.rcon_service import reset_rcon_service


@pytest.fixture
def rcon_reset():
    """Reset the module-level RCON singleton around a test.

    Opt in per module with ``pytestmark = pytest.mark.usefixtures("rcon_reset")``.
    """
    reset_rcon_service()
    yield
    reset_rcon_service()
