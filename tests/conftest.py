import pytest


@pytest.fixture(scope="session")
def ee_session():
    """An initialized Earth Engine session, or skip (no credentials is not a test failure)."""
    ee = pytest.importorskip("ee")
    from geepipe.config import init_ee

    try:
        init_ee()
    except RuntimeError as exc:
        pytest.skip(f"Earth Engine unavailable: {str(exc).splitlines()[0]}")
    return ee
