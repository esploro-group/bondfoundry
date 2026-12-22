"""SVG badge XML-escaping regression tests."""

from __future__ import annotations

import xml.dom.minidom

from bondfoundry_finos.badges import render_badge


def test_render_badge_escapes_xml_special_characters_without_changing_width() -> None:
    label = "R&D <core>"
    value = "<1% & >0%"
    plain_label = "X" * len(label)
    plain_value = "Y" * len(value)

    svg = render_badge(label, value)
    plain_svg = render_badge(plain_label, plain_value)

    doc = xml.dom.minidom.parseString(svg)
    plain_doc = xml.dom.minidom.parseString(plain_svg)

    root = doc.documentElement
    plain_root = plain_doc.documentElement
    assert root.getAttribute("width") == plain_root.getAttribute("width")

    texts = [
        "".join(child.data for child in node.childNodes)
        for node in doc.getElementsByTagName("text")
    ]
    assert texts == [label, value]
