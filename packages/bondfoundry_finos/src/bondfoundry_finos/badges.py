"""SVG coverage badges for README + docs.

Renders shields.io-shaped badges without depending on the shields.io
service so badges work offline + on-prem.
"""

from __future__ import annotations

import textwrap
from xml.sax.saxutils import escape

_TEMPLATE = textwrap.dedent(
    """\
    <svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="20">
      <linearGradient id="g" x2="0" y2="100%">
        <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>
        <stop offset="1" stop-opacity=".1"/>
      </linearGradient>
      <rect rx="3" width="{total_w}" height="20" fill="#555"/>
      <rect rx="3" x="{label_w}" width="{value_w}" height="20" fill="{color}"/>
      <rect rx="3" width="{total_w}" height="20" fill="url(#g)"/>
      <g fill="#fff" text-anchor="middle"
         font-family="DejaVu Sans,Verdana,Geneva,sans-serif" font-size="11">
        <text x="{label_x}" y="14">{label}</text>
        <text x="{value_x}" y="14">{value}</text>
      </g>
    </svg>
    """
)


def render_badge(label: str, value: str, *, color: str = "#4c1") -> str:
    label_w = len(label) * 7 + 10
    value_w = len(value) * 7 + 10
    total_w = label_w + value_w
    return _TEMPLATE.format(
        label=escape(label),
        value=escape(value),
        color=color,
        label_w=label_w,
        value_w=value_w,
        total_w=total_w,
        label_x=label_w // 2,
        value_x=label_w + value_w // 2,
    )


def coverage_color(pct: float) -> str:
    if pct >= 0.95:
        return "#4c1"
    if pct >= 0.85:
        return "#97ca00"
    if pct >= 0.70:
        return "#dfb317"
    if pct >= 0.50:
        return "#fe7d37"
    return "#e05d44"


def coverage_badge(label: str, percent: float) -> str:
    return render_badge(label, f"{percent * 100:.0f}%", color=coverage_color(percent))


__all__ = ["coverage_badge", "coverage_color", "render_badge"]
