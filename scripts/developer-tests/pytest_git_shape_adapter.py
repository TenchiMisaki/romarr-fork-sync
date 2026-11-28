"""Trusted test-runner shim for one synthetic non-container Git shape test.

The upstream selfupdate.detect() correctly prioritizes actual container markers.
The named test models an LXC/bare-metal Git checkout, so the Docker-hosted CI
runner must mask its own marker ONLY for that test. Never alter application
code, every other test, or the actual running container's security boundary.
"""
import pytest

SYNTHETIC_GIT_TEST = (
    "tests/test_selfupdate.py::test_a_git_checkout_is_detected_as_self_updatable"
)


@pytest.fixture(autouse=True)
def _synthetic_git_checkout_environment(request):
    if request.node.nodeid != SYNTHETIC_GIT_TEST:
        yield
        return
    from romarr import selfupdate

    original = selfupdate._container_marker
    selfupdate._container_marker = lambda: False
    try:
        yield
    finally:
        selfupdate._container_marker = original
