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
