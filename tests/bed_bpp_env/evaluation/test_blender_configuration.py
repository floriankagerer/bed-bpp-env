"""Tests the module `configuration` of the Blender evaluation."""

import stat
from pathlib import Path
from subprocess import CalledProcessError

import pytest

from bed_bpp_env.evaluation.blender.configuration import retrieve_blender_version


def test_retrieve_blender_version(tmp_path: Path) -> None:
    """Tests whether the first line of the output of `--version` is returned, as it is printed by Blender."""
    fake_blender = tmp_path / "blender"
    fake_blender.write_text(
        "#!/bin/sh\n"
        '[ "$1" = "--version" ] || exit 1\n'
        "printf 'Blender 4.5.4 LTS\\n\\tbuild date: 2025-10-28\\n\\tbuild time: 01:31:05\\n'\n"
    )
    fake_blender.chmod(fake_blender.stat().st_mode | stat.S_IEXEC)

    assert retrieve_blender_version(fake_blender) == "Blender 4.5.4 LTS"


def test_retrieve_blender_version_raises_if_blender_fails(tmp_path: Path) -> None:
    """Tests whether a failing Blender call is not hidden."""
    fake_blender = tmp_path / "blender"
    fake_blender.write_text("#!/bin/sh\nexit 1\n")
    fake_blender.chmod(fake_blender.stat().st_mode | stat.S_IEXEC)

    with pytest.raises(CalledProcessError):
        retrieve_blender_version(fake_blender)
