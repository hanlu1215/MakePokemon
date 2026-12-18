"""Deck list parser (PTCGL-style text, English and Chinese).

Rules
-----
* Every card line is ``<quantity> <name> [<SET> <number>]``.
* Section headings such as ``Pokémon: 12`` are optional.
* Duplicate lines are never merged and every original line is preserved.
* Lines without a set code / collector number are kept but flagged
  ``needs_confirmation`` so the matcher never silently auto-confirms them.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

CATEGORY_POKEMON = "pokemon"
CATEGORY_TRAINER = "trainer"
CATEGORY_ENERGY = "energy"
CATEGORIES = (CATEGORY_POKEMON, CATEGORY_TRAINER, CATEGORY_ENERGY)

CATEGORY_LABELS = {
    CATEGORY_POKEMON: "宝可梦",
    CATEGORY_TRAINER: "训练家",
    CATEGORY_ENERGY: "能量",
}

_HEADING_LABELS = {
    "pokémon": CATEGORY_POKEMON,
    "pokemon": CATEGORY_POKEMON,
    "pokemon cards": CATEGORY_POKEMON,
    "宝可梦": CATEGORY_POKEMON,
    "宝可梦卡": CATEGORY_POKEMON,
    "宝可梦卡牌": CATEGORY_POKEMON,
    "trainer": CATEGORY_TRAINER,
    "trainers": CATEGORY_TRAINER,
    "trainer cards": CATEGORY_TRAINER,
    "训练家": CATEGORY_TRAINER,
    "训练家卡": CATEGORY_TRAINER,
    "训练家卡牌": CATEGORY_TRAINER,
    "energy": CATEGORY_ENERGY,
    "energies": CATEGORY_ENERGY,
    "energy cards": CATEGORY_ENERGY,
    "能量": CATEGORY_ENERGY,
    "能量卡": CATEGORY_ENERGY,
}
_TOTAL_LABELS = {"total", "total cards", "总计", "合计", "总数", "总张数"}

_HEADING_RE = re.compile(r"^(?P<label>[^:：]+?)\s*[:：]\s*(?P<count>\d+)?\s*$")
_QUANTITY_RE = re.compile(r"^(?P<qty>\d{1,4})(?:[xX×])?$")
_SET_CODE_RE = re.compile(r"^[A-Z][A-Z0-9-]{1,9}$")
_NUMBER_RE = re.compile(r"^(?=.*\d)[A-Za-z0-9][A-Za-z0-9/-]{0,9}$")
_SEPARATOR_RE = re.compile(r"^[-=_*~]{3,}$")

_ENERGY_RE = re.compile(r"\benergy\b|能量", re.IGNORECASE)

# Substrings / word-boundary expressions that reliably identify Trainer cards
# when the deck text has no section headings.
_TRAINER_PATTERNS = [
    r"\bprofessor\b", r"boss['’]s orders", r"\biono\b", r"\barven\b", r"\bcynthia\b",
    r"\bjudge\b", r"\bbrassius\b", r"\bgiovanni\b", r"\bguzma\b", r"\bserena\b",
    r"\bmiriam\b", r"\broxanne\b", r"\birida\b", r"\braifort\b", r"\bcolress\b",
    r"\bcyllene\b", r"\bclavell\b", r"\bpenny\b", r"\bperrin\b", r"\bbriar\b",
    r"\bkieran\b", r"\bcarmine\b", r"\bdrayton\b", r"\blacey\b", r"\belesa\b",
    r"\bball\b", r"\bcandy\b", r"\brod\b", r"\btower\b", r"\bcatcher\b",
    r"\bstretcher\b", r"\bvessel\b", r"\bpoffin\b", r"\bvacuum\b", r"\bstadium\b",
    r"\bhelmet\b", r"\bbelt\b", r"\bcharm\b", r"\bcape\b", r"\bbracer\b",
    r"\bstone\b", r"\bmachine\b", r"\bflute\b", r"\bhorn\b", r"\burn\b",
    r"\bfan\b", r"\bletter\b", r"\bswitch\b", r"\brope\b", r"\bpad\b",
    r"\bpotion\b", r"\benergy retrieval\b", r"\bhero['’]s\b", r"\bexp\. share\b",
    r"\bmax elixir\b", r"\bfield blower\b", r"\bhammer\b", r"\bnet\b",
    r"\bpal pad\b", r"\bcounter gain\b", r"\bdefiance band\b", r"\bchoice belt\b",
    r"\bforest seal\b", r"\bprime catcher\b", r"\bsecret box\b", r"\bunfair stamp\b",
    r"\bgrand tree\b", r"\bleague headquarters\b", r"\bfestival grounds\b",
    r"\btemple of\b", r"\bpath to the peak\b", r"\bartazon\b", r"\bmesagoza\b",
    r"\bcollapsed stadium\b", r"\bexplorer['’]s guidance\b", r"\blana['’]s aid\b",
    r"\btechnical machine\b", r"\bsurvival brace\b", r"\brescue board\b",
    r"\bair balloon\b", r"\broto stick\b", r"\benergy search\b", r"\benergy switch\b",
    r"博士", r"老大", r"裁判", r"研究", r"球", r"交替", r"糖果", r"抓捕器", r"捕捉器", r"担架",
    r"能量回收", r"能量转移", r"能量搜索", r"能量再利用", r"能量输送", r"钓竿",
    r"宝芬", r"腰带", r"头盔", r"斗篷", r"石碑", r"机器",
    r"吸尘器", r"哨子", r"笛", r"信封", r"扇子", r"竞技场", r"场地", r"神庙",
    r"道路", r"城市", r"公会", r"基地", r"装置", r"导航", r"捕捉", r"干扰塔",
    r"派帕", r"奇树", r"妮莫", r"牡丹", r"克拉韦尔", r"也慈", r"丹瑜", r"乌栗",
    r"紫竽", r"赤松", r"沙俪", r"青木", r"古鲁夏", r"奇巴纳", r"丹帝", r"竹兰",
    r"希罗娜", r"大吾", r"米可利", r"阿戴克", r"艾莉丝", r"卡露乃", r"小霞", r"小刚",
    r"小遥", r"小光", r"琴音", r"阿响", r"斗也", r"斗子", r"共平", r"阿驯",
]
_TRAINER_RE = re.compile("|".join(_TRAINER_PATTERNS), re.IGNORECASE)


@dataclass
class ParsedCard:
    line_number: int
    raw_line: str
    quantity: int
    name: str
    set_code: str = ""
    number: str = ""
    category: str = CATEGORY_POKEMON
    needs_confirmation: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParseError:
    line_number: int
    raw_line: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DeckParseResult:
    cards: list[ParsedCard] = field(default_factory=list)
    errors: list[ParseError] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(
        default_factory=lambda: {c: 0 for c in CATEGORIES}
    )
    total_cards: int = 0
    entry_count: int = 0
    heading_counts: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors and bool(self.cards)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "cards": [c.to_dict() for c in self.cards],
            "errors": [e.to_dict() for e in self.errors],
            "warnings": list(self.warnings),
            "counts": dict(self.counts),
            "total_cards": self.total_cards,
            "entry_count": self.entry_count,
            "heading_counts": dict(self.heading_counts),
            "deck_size_ok": self.total_cards == 60,
        }


def guess_category(name: str) -> str:
    """Best-effort category guess when no section heading applies.

    Trainer keywords are checked before the Energy keyword so that Trainer
    cards with "Energy"/"能量" in their names (Energy Retrieval / 能量回收,
    Energy Switch, ...) are classified as Trainers while real Energy cards
    (Luminous Energy / 发光能量, Basic Psychic Energy / 基本超能量) stay Energy.
    The online card supertype replaces this guess once a card is matched.
    """
    if _TRAINER_RE.search(name):
        return CATEGORY_TRAINER
    if _ENERGY_RE.search(name):
        return CATEGORY_ENERGY
    return CATEGORY_POKEMON


def detect_heading(stripped: str) -> tuple[str | None, int | None, bool] | None:
    """Return (category|None, declared_count, is_total_heading) or None."""
    match = _HEADING_RE.match(stripped)
    if not match:
        return None
    label = " ".join(match.group("label").strip().lower().split())
    count = int(match.group("count")) if match.group("count") else None
    if label in _HEADING_LABELS:
        return _HEADING_LABELS[label], count, False
    if label in _TOTAL_LABELS:
        return None, count, True
    return None


class DeckParser:
    """Parse deck lists into individual card entries."""

    def parse(self, text: str) -> DeckParseResult:
        if not isinstance(text, str):
            raise TypeError("Deck text must be a string")

        result = DeckParseResult()
        cleaned = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")

        if not cleaned.strip():
            result.errors.append(ParseError(0, "", "卡组文本为空，请粘贴卡组列表。"))
            return result

        current_section: str | None = None

        for index, raw_line in enumerate(cleaned.split("\n"), start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            if stripped.startswith("#") or stripped.startswith("//"):
                continue
            if _SEPARATOR_RE.match(stripped):
                continue

            heading = detect_heading(stripped)
            if heading is not None:
                category, declared, is_total = heading
                if is_total:
                    if declared is not None and declared != 0:
                        # Remember the declared total so a mismatch can be reported.
                        result.heading_counts["_total"] = declared
                    continue
                current_section = category
                if declared is not None:
                    if category in result.heading_counts:
                        # Multiple headings of the same kind: keep the first
                        # one for mismatch reporting.
                        result.heading_counts[category] += 0
                    else:
                        result.heading_counts[category] = declared
                continue

            card, error = self._parse_card_line(index, raw_line, stripped, current_section)
            if error is not None:
                result.errors.append(error)
            elif card is not None:
                result.cards.append(card)

        self._finalize(result)
        return result

    # ------------------------------------------------------------------ helpers
    def _parse_card_line(
        self, line_number: int, raw_line: str, stripped: str, section: str | None
    ) -> tuple[ParsedCard | None, ParseError | None]:
        tokens = stripped.split()
        if len(tokens) < 2:
            return None, ParseError(
                line_number, raw_line, "无法解析：每行至少需要“数量 卡牌名称”。"
            )

        qty_match = _QUANTITY_RE.match(tokens[0])
        if not qty_match:
            return None, ParseError(
                line_number, raw_line, f"无法解析数量“{tokens[0]}”：第一列必须是正整数。"
            )
        quantity = int(qty_match.group("qty"))
        if quantity < 1 or quantity > 999:
            return None, ParseError(
                line_number, raw_line, "卡牌数量必须在 1 到 999 之间。"
            )

        rest = tokens[1:]
        if not rest:
            return None, ParseError(line_number, raw_line, "缺少卡牌名称。")

        set_code = ""
        number = ""
        name_tokens = rest
        if (
            len(rest) >= 3
            and _SET_CODE_RE.match(rest[-2])
            and _NUMBER_RE.match(rest[-1])
        ):
            set_code = rest[-2]
            number = rest[-1]
            name_tokens = rest[:-2]

        name = " ".join(name_tokens).strip()
        if not name:
            return None, ParseError(line_number, raw_line, "缺少卡牌名称。")

        needs_confirmation = not (set_code and number)
        category = section or guess_category(name)
        card = ParsedCard(
            line_number=line_number,
            raw_line=raw_line,
            quantity=quantity,
            name=name,
            set_code=set_code,
            number=number,
            category=category,
            needs_confirmation=needs_confirmation,
        )
        return card, None

    def _finalize(self, result: DeckParseResult) -> None:
        for card in result.cards:
            result.counts[card.category] = result.counts.get(card.category, 0) + card.quantity
        result.total_cards = sum(card.quantity for card in result.cards)
        result.entry_count = len(result.cards)

        if result.cards and result.total_cards != 60:
            result.warnings.append(
                f"卡组总数为 {result.total_cards} 张，不是标准的 60 张（仍可继续打印）。"
            )

        for category in CATEGORIES:
            declared = result.heading_counts.get(category)
            if declared is not None:
                actual = result.counts.get(category, 0)
                if declared != actual:
                    result.warnings.append(
                        f"分类标题“{CATEGORY_LABELS[category]}: {declared}”与实际解析数量 "
                        f"{actual} 张不一致。"
                    )

        declared_total = result.heading_counts.get("_total")
        if declared_total is not None and declared_total != result.total_cards:
            result.warnings.append(
                f"卡组标注的总数 {declared_total} 与实际解析总数 {result.total_cards} 张不一致。"
            )

        if not result.cards and not result.errors:
            result.errors.append(ParseError(0, "", "未在文本中找到任何卡牌条目。"))
