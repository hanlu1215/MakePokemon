from dataclasses import dataclass, field

from app.card_matcher import (
    CardMatcher,
    STATUS_AMBIGUOUS,
    STATUS_MATCHED,
    STATUS_NOT_FOUND,
)
from app.providers.base import CardQuery
from app.providers.service import SearchResult


@dataclass
class FakeCard:
    name: str
    set_code: str = ""
    card_number: str = ""
    set_name: str = ""
    language: str = "English"
    card_id: str = ""
    source: str = "fake"

    @property
    def key(self) -> str:
        return f"{self.source}:{self.card_id or self.name}-{self.set_code}-{self.card_number}"


class FakeSearch:
    """Routes CardQuery objects to canned results and records calls."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[tuple[CardQuery, bool]] = []

    def __call__(self, query: CardQuery, force_refresh: bool = False) -> SearchResult:
        self.calls.append((query, force_refresh))
        result = self.handler(query)
        if isinstance(result, SearchResult):
            return result
        return SearchResult(cards=list(result), source="fake")


LATIAS = FakeCard("Latias ex", "SSP", "76", "Surging Sparks", card_id="sv8-76")
LATIAS_JA = FakeCard(
    "ラティアスex", "SSP", "76", "Surging Sparks", language="Japanese", card_id="sv8-76-ja"
)
DREEPY = FakeCard("Dreepy", "PRE", "71", "Prismatic Evolutions", card_id="sv8pt5-71")
DRAKLOAK = FakeCard("Drakloak", "PRE", "72", "Prismatic Evolutions", card_id="sv8pt5-72")
BUDDY = FakeCard("Buddy-Buddy Poffin", "TEF", "144", "Temporal Forces", card_id="sv5-144")


def test_unique_match_by_set_code_and_number():
    search = FakeSearch(lambda q: [LATIAS] if (q.set_code, q.number) == ("SSP", "76") else [])
    out = CardMatcher(search).match("Latias ex", "SSP", "76")
    assert out.status == STATUS_MATCHED
    assert out.strategy == "set_code+number"
    assert out.candidates == [LATIAS]
    assert search.calls[0][0].set_code == "SSP"
    assert search.calls[0][0].number == "76"


def test_multiple_language_candidates_are_ambiguous_and_never_auto_picked():
    search = FakeSearch(lambda q: [LATIAS, LATIAS_JA])
    out = CardMatcher(search).match("Latias ex", "SSP", "76")
    assert out.status == STATUS_AMBIGUOUS
    assert len(out.candidates) == 2
    assert {c.language for c in out.candidates} == {"English", "Japanese"}
    assert "2" in out.note


def test_single_code_number_candidate_with_different_name_is_ambiguous():
    search = FakeSearch(lambda q: [DREEPY])
    out = CardMatcher(search).match("Dragapult ex", "PRE", "71")
    assert out.status == STATUS_AMBIGUOUS
    assert out.candidates == [DREEPY]
    assert "不一致" in out.note


def test_falls_back_from_stage1_to_stage2_name_set_number():
    def handler(q):
        if q.name:
            return []  # stage 2 name+code+number returns nothing
        return []

    # Stage 1 returns nothing, stage 2 returns the unique card.
    calls = []

    def handler2(q):
        calls.append(q)
        if q.name == "Dreepy" and q.set_code == "PRE" and q.number == "71":
            return [DREEPY]
        return []

    search = FakeSearch(handler2)
    out = CardMatcher(search).match("Dreepy", "PRE", "71")
    assert out.status == STATUS_MATCHED
    assert out.strategy == "name+set_code+number"
    assert len(calls) == 2
    assert calls[0].name == "" and calls[1].name == "Dreepy"


def test_stage3_name_plus_set_name():
    def handler(q):
        if q.name == "Dreepy" and q.set_name == "Prismatic Evolutions":
            return [DREEPY]
        return []

    search = FakeSearch(handler)
    out = CardMatcher(search).match("Dreepy", set_name="Prismatic Evolutions")
    assert out.status == STATUS_MATCHED
    assert out.strategy == "name+set_name"


def test_stage3_with_set_code_only():
    def handler(q):
        if q.name == "Dreepy" and q.set_code == "PRE":
            return [DREEPY, BUDDY]
        return []

    out = CardMatcher(FakeSearch(handler)).match("Dreepy", set_code="PRE")
    assert out.status == STATUS_MATCHED
    assert out.strategy == "name+set_name"
    assert out.candidates == [DREEPY]


def test_stage4_fuzzy_unique_high_similarity_matches():
    def handler(q):
        if q.name == "Dreepyy" and not q.set_code and not q.number:
            return [DREEPY, BUDDY, DRAKLOAK]
        return []

    out = CardMatcher(FakeSearch(handler)).match("Dreepyy", "XXX", "71")
    # Stages 1-3 find nothing; fuzzy stage finds Dreepy with high similarity.
    assert out.status == STATUS_MATCHED
    assert out.strategy == "name_fuzzy"
    assert out.candidates == [DREEPY]


def test_stage4_fuzzy_multiple_candidates_is_ambiguous():
    pikachu_ex = FakeCard("Pikachu ex", "SSP", "30", card_id="sv8-30")
    pikachu_v = FakeCard("Pikachu V", "VIV", "43", card_id="swsh4-43")
    pikachu_vmax = FakeCard("Pikachu VMAX", "VIV", "44", card_id="swsh4-44")

    def handler(q):
        if q.name == "Pikachu" and not q.set_code and not q.number:
            return [pikachu_vmax, pikachu_ex, pikachu_v]
        return []

    out = CardMatcher(FakeSearch(handler)).match("Pikachu", "ZZZ", "1")
    assert out.status == STATUS_AMBIGUOUS
    assert len(out.candidates) == 3
    assert {c.card_id for c in out.candidates} == {pikachu_ex.card_id, pikachu_v.card_id, pikachu_vmax.card_id}
    assert "3" in out.note


def test_name_only_high_similarity_still_requires_confirmation():
    search = FakeSearch(lambda q: [LATIAS])
    out = CardMatcher(search).match("Latias ex", "", "", needs_confirmation=True)
    assert out.status == STATUS_AMBIGUOUS
    assert out.candidates == [LATIAS]
    assert "人工确认" in out.note


def test_chinese_name_with_english_card_number_is_ambiguous():
    search = FakeSearch(lambda q: [LATIAS] if q.number == "76" else [])
    out = CardMatcher(search).match("拉帝亚斯ex", "SSP", "76")
    assert out.status == STATUS_AMBIGUOUS
    assert out.candidates == [LATIAS]
    assert "不一致" in out.note


def test_not_found_and_provider_errors_are_surfaced():
    def handler(q):
        return SearchResult(cards=[], source="none", errors=["Scrydex：请求超时", "PokemonTCG API：网络请求失败"])

    out = CardMatcher(FakeSearch(handler)).match("Nonexistent Card", "XYZ", "999")
    assert out.status == STATUS_NOT_FOUND
    assert out.candidates == []
    assert out.errors
    assert "请求超时" in out.note
    assert "未找到" in out.note


def test_candidates_are_deduplicated():
    search = FakeSearch(lambda q: [LATIAS, LATIAS, LATIAS_JA, LATIAS_JA])
    out = CardMatcher(search).match("Latias ex", "SSP", "76")
    assert out.candidates == [LATIAS, LATIAS_JA]


def test_fuzzy_number_mismatch_blocks_auto_match():
    other = FakeCard("Dreepy", "TWM", "128", "Twilight Masquerade", card_id="sv6-128")

    def handler(q):
        if q.name == "Dreepy" and not q.set_code and not q.number:
            return [other]
        return []

    out = CardMatcher(FakeSearch(handler)).match("Dreepy", "ZZZ", "71")
    assert out.status == STATUS_AMBIGUOUS
    assert "编号不同" in out.note


def test_force_refresh_is_passed_through():
    search = FakeSearch(lambda q: [LATIAS])
    CardMatcher(search).match("Latias ex", "SSP", "76", force_refresh=True)
    assert search.calls[0][1] is True


def test_empty_name_and_number_is_not_found_without_calling_search():
    search = FakeSearch(lambda q: [LATIAS])
    out = CardMatcher(search).match("", "", "")
    assert out.status == STATUS_NOT_FOUND
    assert search.calls == []
