"""Smoke tests: the instance boots and cloud-init applies our cloud-config."""

import lxd
import yaml


def test_cloud_init_finished_cleanly(instance):
    """cloud-init finished with no errors and no warnings."""
    status = instance.cloud_init
    detail = (
        f"exit code {status.exit_code}, "
        f"errors: {status.report['errors']}, "
        f"warnings: {status.report['recoverable_errors']}"
    )
    assert status.exit_code == 0, f"cloud-init did not finish cleanly: {detail}"

def test_user_data_reached_instance(instance, user_data):
    """The instance received our cloud-config, not another one or none."""
    result = lxd.run(instance.name, ["cloud-init", "query", "userdata"], timeout=30)
    received = result.stdout
    lines_received = received.splitlines()
    first_line = lines_received[0] if lines_received else ""
    
    assert first_line == "#cloud-config", f"header missing, expected #cloud-config and received {first_line!r}"
        
    got = yaml.safe_load(received)
    expected = yaml.safe_load(user_data)
    detail = (
        f"received {got}, "
        f"instead of {expected}"
    )
    
    assert got == expected, f"cloud-init did not read user-data correctly: {detail}"
    