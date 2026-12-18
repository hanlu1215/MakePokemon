"""Card matching logic with explicit priority and ambiguity handling.

Priority
--------
1. Set code + collector number (exact).
2. Name + set code + collector number (exact).
3. Name + set name (or set code when no set name is available).
4. Fuzzy name search.

A single candidate is only auto-confirmed when the evidence is strong.  Any
ambiguity, a missing set/number on the parsed line, or a name mismatch yields
``AMBIGUOUS`` so the user has to confirm manually.  When several candidates
exist the first one is never selected silently.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .matching_utils import (
    FUZZY_MIN_SIMILARITY,
    NAME_MATCH_SIMILARITY,
    codes_match,
    name_similarity,
    normalize_name,
    normalize_number,
    numbers_match,
)
from .providers.base import CardQuery
from .providers.service import SearchResult

STATUS_MATCHED = "MATCHED"
STATUS_AMBIGUOUS = "AMBIGUOUS"
STATUS_NOT_FOUND = "NOT_FOUND"
STATUS_MANUAL = "MANUAL"
STATUS_SKIPPED = "SKIPPED"

FUZZY_AUTO_SIMILARITY = 0.92
MAX_CANDIDATES = 12


@dataclass
class MatchOutcome:
    status: str
    candidates: list[Any] = field(default_factory=list)
    strategy: str = "none"
    note: str = ""
    errors: list[str] = field(default_factory=list)


def _key(card: Any) -> Any:
    key = getattr(card, "key", None)
    if key:
        return key
    return id(card)


def _dedupe(cards: list[Any]) -> list[Any]:
    seen: set[Any] = set()
    result: list[Any] = []
    for card in cards:
        k = _key(card)
        if k in seen:
            continue
        seen.add(k)
        result.append(card)
    return result


def _card_number(card: Any) -> str:
    return str(getattr(card, "card_number", "") or "")


def _card_code(card: Any) -> str:
    return str(getattr(card, "set_code", "") or "")


def _card_name(card: Any) -> str:
    return str(getattr(card, "name", "") or "")


def _card_set_name(card: Any) -> str:
    return str(getattr(card, "set_name", "") or "")


class CardMatcher:
    """Resolve parsed deck entries against a search function.

    ``search_fn(query, force_refresh=...)`` must return a ``SearchResult``
    (``CardService.search`` satisfies this).  Candidates only need the
    attributes ``name``, ``set_code``, ``set_name``, ``card_number`` and
    ``key``, which makes the matcher easy to test with fakes.
    """

    def __init__(self, search_fn: Callable[..., SearchResult]) -> None:
        self.search_fn = search_fn

    # ------------------------------------------------------------------ public
    def match(
        self,
        name: str,
        set_code: str = "",
        number: str = "",
        set_name: str = "",
        needs_confirmation: bool = False,
        force_refresh: bool = False,
    ) -> MatchOutcome:
        name = (name or "").strip()
        code = (set_code or "").strip()
        num = (number or "").strip()
        sname = (set_name or "").strip()

        if not name and not (code and num):
            return MatchOutcome(STATUS_NOT_FOUND, strategy="none", note="缺少卡牌名称。")

        errors: list[str] = []

        def do_search(query: CardQuery) -> list[Any]:
            result = self.search_fn(query, force_refresh=force_refresh)
            if result is None:
                return []
            errors.extend(list(getattr(result, "errors", []) or []))
            return list(getattr(result, "cards", []) or [])

        # ---------------------------------------------------------- stages 1 & 2
        if code and num:
            # Stage 1: set code + number.
            found = self._filter_code_number(
                do_search(CardQuery(set_code=code, number=num)), code, num
            )
            stage = "set_code+number"
            if not found:
                # Stage 2: name + set code + number.
                found = self._filter_code_number(
                    do_search(CardQuery(name=name, set_code=code, number=num)), code, num
                )
                stage = "name+set_code+number"
            if found:
                return self._decide(
                    found,
                    name,
                    num,
                    stage=stage,
                    force_manual=needs_confirmation,
                    fuzzy=False,
                    errors=errors,
                )

        # --------------------------------------------------------------- stage 3
        if name and (sname or code):
            query = CardQuery(
                name=name, set_code="" if sname else code, set_name=sname
            )
            found = [
                card
                for card in do_search(query)
                if self._matches_set(card, sname=sname, code=code)
            ]
            if found:
                # Prefer candidates whose name actually matches; keep others in
                # the pool so the user can still see them.
                matching = [c for c in found if name_similarity(_card_name(c), name) >= 0.6]
                pool = matching if matching else found
                return self._decide(
                    pool,
                    name,
                    num,
                    stage="name+set_name",
                    force_manual=needs_confirmation,
                    fuzzy=False,
                    errors=errors,
                )

        # --------------------------------------------------------------- stage 4
        if name:
            found = do_search(CardQuery(name=name))
            scored = []
            seen: set[Any] = set()
            for card in found:
                k = _key(card)
                if k in seen:
                    continue
                seen.add(k)
                sim = name_similarity(_card_name(card), name)
                if sim >= FUZZY_MIN_SIMILARITY:
                    scored.append((sim, card))
            if scored:
                scored.sort(key=lambda pair: -pair[0])
                top_sim = scored[0][0]
                floor = max(FUZZY_MIN_SIMILARITY, top_sim - 0.20)
                pool = [card for sim, card in scored if sim >= floor][:MAX_CANDIDATES]
                auto_block = needs_confirmation or top_sim < FUZZY_AUTO_SIMILARITY
                return self._decide(
                    pool,
                    name,
                    num,
                    stage="name_fuzzy",
                    force_manual=auto_block,
                    fuzzy=True,
                    errors=errors,
                    top_similarity=top_sim,
                )

        note = "未找到匹配的卡牌，请手动上传图片或修改文本后重试。"
        if errors:
            note += "（" + "；".join(errors[-2:]) + "）"
        return MatchOutcome(STATUS_NOT_FOUND, [], "none", note, errors)

    # ----------------------------------------------------------------- filters
    @staticmethod
    def _filter_code_number(cards: list[Any], code: str, number: str) -> list[Any]:
        result = []
        for card in _dedupe(cards):
            if not codes_match(_card_code(card), code):
                continue
            if not numbers_match(_card_number(card), number):
                continue
            result.append(card)
        return result

    @staticmethod
    def _matches_set(card: Any, *, sname: str, code: str) -> bool:
        matched = False
        if sname:
            a = normalize_name(_card_set_name(card))
            b = normalize_name(sname)
            if a and b and (a == b or a in b or b in a):
                matched = True
        if code and codes_match(_card_code(card), code):
            matched = True
        return matched

    # ------------------------------------------------------------------ decide
    def _decide(
        self,
        candidates: list[Any],
        name: str,
        number: str,
        *,
        stage: str,
        force_manual: bool,
        fuzzy: bool,
        errors: list[str],
        top_similarity: float | None = None,
    ) -> MatchOutcome:
        cands = _dedupe(candidates)
        if not cands:
            return MatchOutcome(STATUS_NOT_FOUND, [], stage, "未找到匹配的卡牌。", errors)

        if name:
            cands = sorted(cands, key=lambda c: -name_similarity(_card_name(c), name))
        top = cands[0]
        top_sim = (
            top_similarity
            if top_similarity is not None
            else (name_similarity(_card_name(top), name) if name else 1.0)
        )

        if len(cands) > 1:
            note = f"找到 {len(cands)} 个候选卡牌，请人工确认。"
            return MatchOutcome(STATUS_AMBIGUOUS, cands, stage, note, errors)

        # Exactly one candidate from here on.
        if force_manual:
            if fuzzy and top_sim >= FUZZY_AUTO_SIMILARITY:
                note = "该卡牌缺少系列代码或编号，需要人工确认。"
            elif fuzzy:
                note = f"名称相似度 {top_sim:.0%}，证据不足，请人工确认。"
            else:
                note = "需要人工确认后才能使用。"
            return MatchOutcome(STATUS_AMBIGUOUS, cands, stage, note, errors)

        if name and top_sim < NAME_MATCH_SIMILARITY:
            note = (
                f"编号对应的卡牌名称为“{_card_name(top)}”，与“{name}”不一致，请人工确认。"
            )
            return MatchOutcome(STATUS_AMBIGUOUS, cands, stage, note, errors)

        if fuzzy and number and _card_number(top):
            if not numbers_match(_card_number(top), number):
                note = "名称匹配但编号不同，请人工确认。"
                return MatchOutcome(STATUS_AMBIGUOUS, cands, stage, note, errors)

        note = f"唯一匹配（{stage}）：{_card_name(top)} [{_card_code(top)} {_card_number(top)}]"
        return MatchOutcome(STATUS_MATCHED, cands, stage, note, errors)


__all__ = [
    "CardMatcher",
    "MatchOutcome",
    "STATUS_MATCHED",
    "STATUS_AMBIGUOUS",
    "STATUS_NOT_FOUND",
    "STATUS_MANUAL",
    "STATUS_SKIPPED",
    "normalize_number",
]
