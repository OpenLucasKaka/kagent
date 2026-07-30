import re
from pathlib import Path


def test_package_declares_inline_type_information():
    pyproject = Path("pyproject.toml").read_text()

    assert Path("src/kagent/py.typed").exists()
    assert "kagent = [\"py.typed\"]" in pyproject


def test_pytest_filters_known_local_ssl_warning_noise():
    pyproject = Path("pyproject.toml").read_text()

    assert "NotOpenSSLWarning" in pyproject


def test_dev_dependencies_include_wheel_builder():
    pyproject = Path("pyproject.toml").read_text()

    assert '"setuptools>=61"' in pyproject
    assert '"wheel>=0.45,<1"' in pyproject


def test_build_system_declares_wheel_builder():
    pyproject = Path("pyproject.toml").read_text()

    assert 'requires = ["setuptools>=61", "wheel>=0.45,<1"]' in pyproject


def test_package_declares_only_cli_core_console_scripts():
    pyproject = Path("pyproject.toml").read_text()

    scripts_block = pyproject.split("[project.scripts]\n", 1)[1].split("\n[", 1)[0]
    assert set(re.findall(r"^([\w-]+) = ", scripts_block, flags=re.MULTILINE)) == {
        "kagent",
        "kagent-metrics",
        "kagent-release-manifest",
        "kagent-trace-prune",
        "kagent-trace-replay",
    }
    assert 'kagent = "kagent.cli:main"' in scripts_block
    assert 'kagent-metrics = "kagent.ops.metrics:main"' in scripts_block
    assert 'kagent-release-manifest = "kagent.ops.release_manifest:main"' in scripts_block
    assert 'kagent-trace-prune = "kagent.runtime.trace_store:main"' in scripts_block
    assert 'kagent-trace-replay = "kagent.ops.trace_replay:main"' in scripts_block


def test_package_uses_kagent_distribution_name():
    pyproject = Path("pyproject.toml").read_text()

    assert 'name = "kagent"' in pyproject
