"""Thin wrapper around the `lxc` CLI, used by the test fixtures.

Every call goes through subprocess with an argument list (never a shell),
and every call has a timeout, so nothing in the test suite can hang forever.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence


class LXDError(RuntimeError):
    """An `lxc` command failed or timed out."""


def _lxc(
    args: Sequence[str],
    *,
    timeout: float,
    check: bool = True,
    input: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run `lxc <args>` and return the finished process.

    Raises LXDError on timeout, and on a non-zero exit code when check=True.
    """
    cmd = ["lxc", *args]
    # Never let lxc inherit our stdin: when stdin is not a terminal,
    # `lxc launch` reads instance config from it and blocks until EOF.
    stdin = None if input is not None else subprocess.DEVNULL
    try:
        proc = subprocess.run(
            cmd,
            input=input,
            stdin=stdin,
            capture_output=True,
            text=True,
            errors="replace",  # never crash on non-UTF-8 output from the guest
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise LXDError(f"{cmd!r} timed out after {timeout}s") from exc
    if check and proc.returncode != 0:
        raise LXDError(
            f"{cmd!r} exited with {proc.returncode}\n"
            f"stdout: {proc.stdout.strip()}\nstderr: {proc.stderr.strip()}"
        )
    return proc


def launch(
    name: str,
    image: str,
    *,
    vm: bool,
    user_data: str,
    timeout: float = 300,
) -> None:
    """Create and start an instance with the given cloud-config as user-data.

    Returns as soon as LXD reports the instance started; cloud-init and (in a
    VM) the LXD agent are usually still booting at that point.
    """
    # A cloud-config without this header is silently ignored by cloud-init,
    # e.g. after yaml.safe_dump() drops the leading comment.
    if not user_data.startswith("#cloud-config\n"):
        raise ValueError("user_data must start with a '#cloud-config' line")

    args = ["launch", image, name, "--config", f"cloud-init.user-data={user_data}"]
    if vm:
        args.append("--vm")
    _lxc(args, timeout=timeout)


def run(
    name: str,
    cmd: Sequence[str],
    *,
    timeout: float,
    check: bool = True,
    input: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command inside the instance as root, via `lxc exec`.

    This bypasses SSH entirely: use it to inspect the instance, never to
    test whether access to it is allowed.
    """
    # "--" ends lxc's own options, so flags in cmd are not parsed by lxc.
    return _lxc(["exec", name, "--", *cmd], timeout=timeout, check=check, input=input)
