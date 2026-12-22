import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "coverage_badge", ROOT / "scripts" / "coverage_badge.py"
)
assert spec and spec.loader
badge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(badge)

XML = (
    '<coverage line-rate="{lr}" branch-rate="{br}" lines-valid="{lv}" '
    'branches-valid="{bv}"></coverage>'
)


def test_percent_combines_lines_and_branches(tmp_path: Path) -> None:
    path = tmp_path / "coverage.xml"
    path.write_text(XML.format(lr="0.9", br="0.5", lv=100, bv=100))
    assert badge.read_percent(path) == 70.0


def test_percent_without_branches(tmp_path: Path) -> None:
    path = tmp_path / "coverage.xml"
    path.write_text(XML.format(lr="0.85", br="0", lv=100, bv=0))
    assert badge.read_percent(path) == 85.0


def test_malformed_report_fails(tmp_path: Path) -> None:
    path = tmp_path / "coverage.xml"
    path.write_text("<coverage></coverage>")
    with pytest.raises(ValueError, match="line-rate"):
        badge.read_percent(path)


def test_render_shows_percent_and_colour() -> None:
    svg = badge.render(95.0)
    assert "95%" in svg and "#4c1" in svg
    assert "#e05d44" in badge.render(10.0)


def test_main_writes_svg(tmp_path: Path) -> None:
    xml = tmp_path / "coverage.xml"
    xml.write_text(XML.format(lr="0.8", br="0", lv=10, bv=0))
    out = tmp_path / "coverage.svg"
    assert badge.main(["x", str(xml), str(out)]) == 0
    assert "80%" in out.read_text()


def test_workflow_triggers_and_permissions() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "push:\n    branches: [main]" in ci
    # contents: write is granted to exactly one job, and not at top level.
    assert ci.count("contents: write") == 1
    assert ci.index("contents: write") > ci.index("coverage-badge:")
    assert "github.event_name == 'push'" in ci
