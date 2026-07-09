"""Packaging smoke tests: the installed entry point works and the version is
single-sourced from package metadata."""

from importlib.metadata import version

from typer.testing import CliRunner

from eval_doctor.cli import app

runner = CliRunner()


def test_version_flag_matches_package_metadata():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert version("eval-doctor") in result.output


def test_help_lists_all_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("audit", "interview", "show-taxonomy"):
        assert command in result.output
