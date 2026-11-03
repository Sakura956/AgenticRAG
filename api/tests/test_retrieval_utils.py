"""检索分词单元测试（BM25 路中文友好切分）。"""
from app.service.retrieval_service import _tokenize


def test_tokenize_chinese_single_chars_and_bigrams() -> None:
    tokens = _tokenize("知识库")
    assert tokens[:3] == ["知", "识", "库"]
    assert tokens[3:] == ["知识", "识库"]


def test_tokenize_english_and_digits_lowercased() -> None:
    assert _tokenize("GPT 2024") == ["gpt", "2024"]


def test_tokenize_mixed_splits_at_word_boundary() -> None:
    assert _tokenize("GPT知识") == ["gpt", "知", "识", "知识"]


def test_tokenize_ignores_punctuation_and_empty() -> None:
    assert _tokenize("，。！？ ") == []
