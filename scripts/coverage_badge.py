"""Render an SVG coverage badge from a Cobertura ``coverage.xml``.

Usage: ``python scripts/coverage_badge.py coverage.xml coverage.svg``

No external service is involved: the badge is a small self-contained SVG.
The coverage file is produced by our own CI run, but it is parsed with the
standard library only and an unreadable or malformed file fails loudly.
"""

import sys
from pathlib import Path
from xml.etree import ElementTree

# (minimum percent, colour), checked in order.
COLOURS = (
    (90.0, "#4c1"),
    (80.0, "#a3c51c"),
    (70.0, "#dfb317"),
    (60.0, "#fe7d37"),
    (0.0, "#e05d44"),
)


def read_percent(xml_path: Path) -> float:
    """Return the line+branch coverage percent from a Cobertura file."""
    root = ElementTree.parse(xml_path).getroot()  # noqa: S314 - own CI output
    rate = root.get("line-rate")
    if rate is None:
        raise ValueError("coverage.xml has no line-rate attribute")
    branch_rate = root.get("branch-rate")
    value = float(rate)
    # With branch coverage enabled, report the combined figure like
    # coverage.py's own total does.
    lines_valid = int(root.get("lines-valid", "0"))
    branches_valid = int(root.get("branches-valid", "0"))
    if branch_rate is not None and branches_valid:
        covered = float(rate) * lines_valid + float(branch_rate) * (
            branches_valid
        )
        value = covered / (lines_valid + branches_valid)
    return round(value * 100, 1)


def colour_for(percent: float) -> str:
    for minimum, colour in COLOURS:
        if percent >= minimum:
            return colour
    return COLOURS[-1][1]


def render(percent: float) -> str:
    label, value = "coverage", f"{percent:.0f}%"
    label_w, value_w = 62, 40
    width = label_w + value_w
    colour = colour_for(percent)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="20" role="img" aria-label="{label}: {value}">'
        f'<rect width="{label_w}" height="20" fill="#555"/>'
        f'<rect x="{label_w}" width="{value_w}" height="20" '
        f'fill="{colour}"/>'
        '<g fill="#fff" text-anchor="middle" '
        'font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">'
        f'<text x="{label_w / 2}" y="14">{label}</text>'
        f'<text x="{label_w + value_w / 2}" y="14">{value}</text>'
        "</g></svg>\n"
    )


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    percent = read_percent(Path(argv[1]))
    Path(argv[2]).write_text(render(percent), encoding="utf-8")
    print(f"coverage {percent}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
