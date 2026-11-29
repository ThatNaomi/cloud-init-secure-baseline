"""Thin wrapper around the `lxc` CLI, used by the test fixtures.

Every call goes through subprocess with an argument list (never a shell),
and every call has a timeout, so nothing in the test suite can hang forever.
"""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


class LXDError(RuntimeError):
    """An `lxc` command failed or timed out."""


def _shorten(cmd: Sequence[str], limit: int = 60) -> str:
    """Render a command for error messages, truncating long arguments
    (the user-data passed to `lxc launch` can be many lines long)."""
    parts = [a if len(a) <= limit else a[:limit] + "...<truncated>" for a in cmd]
    return repr(parts)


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
        raise LXDError(f"{_shorten(cmd)} timed out after {timeout}s") from exc
    if check and proc.returncode != 0:
        raise LXDError(
            f"{_shorten(cmd)} exited with {proc.returncode}\n"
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


def wait_for_agent(name: str, *, timeout: float = 180, interval: float = 2) -> None:
    """Block until `lxc exec` works in the instance.

    Containers are ready at once. VMs need the LXD agent to start inside the
    guest first; until then `lxc exec` fails even though the VM is "Running".
    """
    # monotonic(), not time(): immune to clock jumps (NTP, WSL resume).
    deadline = time.monotonic() + timeout
    last_error = ""
    while True:
        try:
            proc = run(name, ["true"], timeout=15, check=False)
            if proc.returncode == 0:
                return
            last_error = proc.stderr.strip()
        except LXDError as exc:  # the exec itself hung while the agent starts
            last_error = str(exc)
        if time.monotonic() >= deadline:
            raise LXDError(
                f"{name}: lxc exec not working after {timeout}s; "
                f"last error: {last_error}"
            )
        time.sleep(interval)


@dataclass(frozen=True)
class CloudInitStatus:
    """Result of `cloud-init status --wait --format json`.

    exit_code: 0 = done, 1 = error, 2 = done with recoverable errors
    (warnings such as a schema validation failure). Note that with exit
    code 2, report["status"] is still "done" and report["errors"] is empty.
    """

    exit_code: int
    report: dict[str, Any]


def wait_for_cloud_init(name: str, *, timeout: float = 600) -> CloudInitStatus:
    """Block until cloud-init finishes in the instance and return its status.

    Call wait_for_agent() first: in a VM, an early `lxc exec` fails and
    this raises LXDError because the output is not cloud-init JSON.
    The caller decides what counts as success.
    """
    proc = run(
        name,
        ["cloud-init", "status", "--wait", "--format", "json"],
        timeout=timeout,
        check=False,  # exit codes 1 and 2 are results, not wrapper failures
    )
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise LXDError(
            f"{name}: cloud-init status output is not JSON "
            f"(exit {proc.returncode})\nstdout: {proc.stdout[:500]}\n"
            f"stderr: {proc.stderr.strip()}"
        ) from exc
    return CloudInitStatus(exit_code=proc.returncode, report=report)


def ipv4(name: str, *, timeout: float = 120, interval: float = 2) -> str:
    """Return the instance's first global IPv4 address, waiting for DHCP.

    Does not assume an interface name: it is eth0 in containers but e.g.
    enp5s0 in VMs. In a VM the address is reported by the LXD agent, so
    this also waits for the agent.
    """
    deadline = time.monotonic() + timeout
    while True:
        proc = _lxc(["query", f"/1.0/instances/{name}/state"], timeout=15)
        network = json.loads(proc.stdout).get("network") or {}
        for iface, info in sorted(network.items()):
            if iface == "lo":
                continue
            for addr in info.get("addresses", []):
                if addr["family"] == "inet" and addr["scope"] == "global":
                    return addr["address"]
        if time.monotonic() >= deadline:
            raise LXDError(f"{name}: no global IPv4 address after {timeout}s")
        time.sleep(interval)


def exists(name: str) -> bool:
    """Whether an instance with this name exists (in any state)."""
    proc = _lxc(["query", f"/1.0/instances/{name}"], timeout=15, check=False)
    return proc.returncode == 0


def delete(name: str, *, timeout: float = 120) -> None:
    """Force-delete the instance. Succeeds if it is already gone.

    Checks the result instead of parsing lxc's error messages: if the
    instance still exists afterwards, raises LXDError.
    """
    proc = _lxc(["delete", "--force", name], timeout=timeout, check=False)
    if exists(name):
        raise LXDError(
            f"{name}: still exists after `lxc delete --force` "
            f"(exit {proc.returncode}): {proc.stderr.strip()}"
        )


def list_names(prefix: str) -> list[str]:
    """Names of all instances whose name starts with prefix."""
    proc = _lxc(["list", prefix, "--format", "csv", "-c", "n"], timeout=30)
    # lxc's filter is a prefix match; re-check so the contract does not
    # depend on lxc's filter syntax.
    return [n for n in proc.stdout.split() if n.startswith(prefix)]
