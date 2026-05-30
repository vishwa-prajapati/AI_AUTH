"""LLM JSON coercion helpers."""

from utils.llm_json import as_list, as_str


def test_as_str_from_dict():
    s = as_str({"dedication": "To readers", "tone": "warm"})
    assert "dedication" in s
    assert "To readers" in s


def test_as_list_none():
    assert as_list(None) == []
    assert as_list(["a"]) == ["a"]
