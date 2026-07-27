import re
from pathlib import Path

from kagent import __version__


def test_makefile_exposes_standard_developer_targets():
    makefile = Path("Makefile").read_text()

    assert set(re.findall(r"^([a-z-]+):$", makefile, flags=re.MULTILINE)) == {
        "install",
        "test",
        "lint",
        "wheel",
        "check",
        "clean",
    }
    assert "scripts/run_checks.sh" in makefile
    assert "PYTHONWARNINGS=ignore" in makefile
    assert "rm -rf build dist .pytest_cache .ruff_cache *.egg-info src/*.egg-info" in makefile


def test_makefile_wheel_target_matches_release_gate():
    makefile = Path("Makefile").read_text()

    assert "--no-build-isolation" in makefile
    assert f"kagent-{__version__}-*.whl" in makefile
