"""Shared pytest fixtures: one LXD instance per test session.

The instance boots with cloud-config/baseline.yaml as user-data. Tests only
start after cloud-init has finished, and the instance is always deleted at
the end of the session, whether tests pass, fail or error.
"""

from __future__ import annotations

import secrets
import warnings
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

import lxd

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE = REPO_ROOT / "cloud-config" / "baseline.yaml"
NAME_PREFIX = "cisb-test-"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--image",
        default="ubuntu:24.04",
        help="LXD image to test, e.g. ubuntu:22.04 (default: %(default)s)",
    )
    parser.addoption(
        "--vm",
        action="store_true",
        help="test a virtual machine instead of a container",
    )


@dataclass(frozen=True)
class Instance:
    """A booted test instance, as handed to the tests."""

    name: str
    image: str
    vm: bool
    ip: str
    cloud_init: lxd.CloudInitStatus


@pytest.fixture(scope="session")
def user_data() -> str:
    """The cloud-config under test, exactly as stored in the repo."""
    return BASELINE.read_text()


@pytest.fixture(scope="session")
def instance(request: pytest.FixtureRequest, user_data: str) -> Iterator[Instance]:
    """Launch an instance, wait until cloud-init is done, delete it at the end."""
    image = request.config.getoption("--image")
    vm = request.config.getoption("--vm")
    # Random suffix: concurrent runs (e.g. 22.04 and 24.04) never collide.
    name = NAME_PREFIX + secrets.token_hex(4)

    _warn_about_leftovers()
    try:
        # launch() is inside the try: if it fails halfway, delete() still runs.
        lxd.launch(name, image, vm=vm, user_data=user_data)
        lxd.wait_for_agent(name)
        status = lxd.wait_for_cloud_init(name)
        ip = lxd.ipv4(name)
        yield Instance(name=name, image=image, vm=vm, ip=ip, cloud_init=status)
    finally:
        lxd.delete(name)


def _warn_about_leftovers() -> None:
    """Warn about cisb-test-* instances left by earlier runs.

    They are not deleted automatically: they may belong to another run that
    is still going. Remove them by hand with `lxc delete --force <name>`.
    """
    leftovers = lxd.list_names(NAME_PREFIX)
    if leftovers:
        warnings.warn(f"leftover test instances: {', '.join(leftovers)}", stacklevel=2)
