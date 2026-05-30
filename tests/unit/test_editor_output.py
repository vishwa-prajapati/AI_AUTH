"""Tests for editor delimiter output parsing."""

from utils.editor_output import MARKER_CHAPTER, MARKER_NOTES, parse_editor_response


def test_parse_delimiter_format():
    raw = f"""{MARKER_CHAPTER}
Elena smiled. "Hey," Marcus said.
{MARKER_NOTES}
["Fixed opening hook", "Removed redundancy"]
"""
    edited, notes, wc = parse_editor_response(raw, "fallback")
    assert "Elena smiled" in edited
    assert '"Hey," Marcus said.' in edited
    assert notes == ["Fixed opening hook", "Removed redundancy"]
    assert wc >= 5


def test_parse_fallback_on_garbage():
    edited, notes, wc = parse_editor_response("not valid output", "keep this text")
    assert edited == "keep this text"
    assert wc == 3


def test_salvage_partial_json():
    partial = (
        '{"edited_chapter": "She said \\"Hello\\" to him.",'
        '\n   "edit_notes": ["ok"]}'
    )
    edited, notes, wc = parse_editor_response(partial, "fallback")
    assert "Hello" in edited
