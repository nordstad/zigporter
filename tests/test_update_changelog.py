"""Tests for scripts/update_changelog.py (run by the publish workflow after each tag)."""

import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "update_changelog", Path(__file__).parent.parent / "scripts" / "update_changelog.py"
)
assert _SPEC is not None and _SPEC.loader is not None
update_changelog_module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(update_changelog_module)
update_changelog = update_changelog_module.update_changelog

NOTES = (
    "## What's Changed\n"
    "* feat: add thing by @someone in https://github.com/o/r/pull/12\n"
    "* fix: broken thing by @someone in https://github.com/o/r/pull/13\n"
)

CHANGELOG = """# Changelog

## [Unreleased]

## [1.0.0] - 2026-01-01

### Added

- first

[Unreleased]: https://github.com/nordstad/zigporter/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/nordstad/zigporter/releases/tag/v1.0.0
"""


def test_update_changelog_adds_new_version_section(tmp_path):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(CHANGELOG)

    update_changelog(path, "1.1.0", NOTES, "2026-02-01")

    text = path.read_text()
    assert text.count("## [1.1.0] - 2026-02-01") == 1
    assert "- feat: add thing (#12)" in text
    assert "- fix: broken thing (#13)" in text
    assert "compare/v1.1.0...HEAD" in text
    assert "[1.1.0]: https://github.com/nordstad/zigporter/compare/v1.0.0...v1.1.0" in text


def test_update_changelog_leaves_existing_version_section_alone(tmp_path):
    """A section written by the bump PR must not get a second, auto-generated one."""
    path = tmp_path / "CHANGELOG.md"
    path.write_text(
        CHANGELOG.replace("## [1.0.0]", "## [1.1.0] - 2026-02-01\n\n- curated\n\n## [1.0.0]")
    )
    before = path.read_text()

    update_changelog(path, "1.1.0", NOTES, "2026-02-01")

    assert path.read_text() == before
