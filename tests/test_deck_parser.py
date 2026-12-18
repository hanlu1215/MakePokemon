from app.deck_parser import (
    CATEGORY_ENERGY,
    CATEGORY_POKEMON,
    CATEGORY_TRAINER,
    DeckParser,
)

SAMPLE = """Pokémon: 12
1 Latias ex SSP 76
1 Bloodmoon Ursaluna ex PRE 168
3 Dragapult ex PRE 165
1 Hawlucha PAF 175
2 Duskull SFA 18
1 Fezandipiti ex SFA 38
4 Drakloak PRE 72
2 Budew PRE 4
1 Munkidori PRE 44
4 Dreepy PRE 71
2 Dusclops SFA 19
1 Dusknoir SFA 20

Trainer: 36
2 Jamming Tower DRI 243
3 Counter Catcher CIN 91
2 Night Stretcher SFA 61

Energy: 12
3 Luminous Energy PAL 191
2 Basic Psychic Energy MEE 5
"""


def test_english_sample_with_headings():
    result = DeckParser().parse(SAMPLE)
    assert result.ok
    assert result.entry_count == 17
    assert result.total_cards == 35
    assert result.counts[CATEGORY_POKEMON] == 23
    assert result.counts[CATEGORY_TRAINER] == 7
    assert result.counts[CATEGORY_ENERGY] == 5

    first = result.cards[0]
    assert (first.quantity, first.name, first.set_code, first.number) == (
        1, "Latias ex", "SSP", "76",
    )
    assert first.raw_line == "1 Latias ex SSP 76"
    assert first.line_number == 2
    assert first.needs_confirmation is False
    assert first.category == CATEGORY_POKEMON

    # Section headings override heuristics ("Jamming Tower" is a Trainer).
    assert result.cards[12].name == "Jamming Tower"
    assert result.cards[12].category == CATEGORY_TRAINER
    assert result.cards[15].category == CATEGORY_ENERGY

    # Warnings: not 60 cards and heading counts disagree with actual counts.
    assert any("35" in w and "60" in w for w in result.warnings)
    assert any("宝可梦" in w and "12" in w for w in result.warnings)


def test_chinese_deck_with_fullwidth_colons():
    text = """宝可梦：6
2 多龙梅西亚 PRE 71
1 多龙奇 PRE 72
1 多龙巴鲁托 ex PRE 165
1 含羞苞 PRE 4
1 愿增猿 PRE 44

训练家：4
2 夜间担架 SFA 61
1 反击捕捉器 CIN 91
1 放逐吸尘器 SFA 61

能量：2
1 发光能量 PAL 191
1 基本超能量 MEE 5
"""
    result = DeckParser().parse(text)
    assert result.ok
    assert result.total_cards == 12
    assert result.counts == {CATEGORY_POKEMON: 6, CATEGORY_TRAINER: 4, CATEGORY_ENERGY: 2}
    names = [c.name for c in result.cards]
    assert "多龙巴鲁托 ex" in names
    assert result.cards[0].set_code == "PRE"
    assert result.cards[0].number == "71"


def test_empty_lines_crlf_and_bom_are_tolerated():
    text = "\ufeff\r\n\r\n4 Dreepy PRE 71\r\n\r\n\r\n2 Budew PRE 4\r\n"
    result = DeckParser().parse(text)
    assert result.ok
    assert result.entry_count == 2
    assert result.total_cards == 6
    assert result.cards[0].raw_line == "4 Dreepy PRE 71"
    assert result.cards[0].line_number == 3


def test_missing_section_headings_are_detected_automatically():
    text = """4 Dreepy PRE 71
2 Jamming Tower DRI 243
2 Night Stretcher SFA 61
3 Luminous Energy PAL 191
2 Basic Psychic Energy MEE 5
3 夜间担架 SFA 61
2 基本超能量 MEE 5
1 Latias ex SSP 76
"""
    result = DeckParser().parse(text)
    assert result.ok
    assert result.cards[0].category == CATEGORY_POKEMON
    assert result.cards[1].category == CATEGORY_TRAINER
    assert result.cards[2].category == CATEGORY_TRAINER
    assert result.cards[3].category == CATEGORY_ENERGY
    assert result.cards[4].category == CATEGORY_ENERGY
    assert result.cards[5].category == CATEGORY_TRAINER
    assert result.cards[6].category == CATEGORY_ENERGY
    assert result.cards[7].category == CATEGORY_POKEMON
    assert "heading_counts" in result.to_dict()
    assert result.heading_counts == {}


def test_multi_digit_quantities():
    text = "12 Dreepy PRE 71\n25 Basic Psychic Energy MEE 5\n100 Pikachu VMAX PR-SV 1\n"
    result = DeckParser().parse(text)
    assert result.ok
    assert [c.quantity for c in result.cards] == [12, 25, 100]
    assert result.total_cards == 137
    assert result.cards[2].set_code == "PR-SV"
    assert result.cards[2].number == "1"


def test_special_names_are_preserved():
    text = """1 Professor's Research SVI 189
1 Boss's Orders PAL 172
1 Porygon-Z CRZ 121
1 Pokémon Center Lady FLI 109
1 Team Yell's Cheer BRS 149
1 Iron Hands ex PAR 70
1 Rotom V LOR 58
1 Mew ex MEW 151
"""
    result = DeckParser().parse(text)
    assert result.ok
    names = [c.name for c in result.cards]
    assert names == [
        "Professor's Research",
        "Boss's Orders",
        "Porygon-Z",
        "Pokémon Center Lady",
        "Team Yell's Cheer",
        "Iron Hands ex",
        "Rotom V",
        "Mew ex",
    ]
    assert all(c.set_code and c.number for c in result.cards)
    assert result.cards[0].set_code == "SVI"
    assert result.cards[6].set_code == "LOR"


def test_duplicate_lines_are_not_merged_and_orders_are_kept():
    text = """2 Dreepy PRE 71
2 Dreepy PRE 71
1 Dreepy TWM 128
1 Latias ex SSP 76
1 Latias ex SSP 76
"""
    result = DeckParser().parse(text)
    assert result.ok
    assert result.entry_count == 5
    assert result.total_cards == 7
    assert [c.raw_line for c in result.cards] == [
        "2 Dreepy PRE 71",
        "2 Dreepy PRE 71",
        "1 Dreepy TWM 128",
        "1 Latias ex SSP 76",
        "1 Latias ex SSP 76",
    ]
    assert result.cards[1].set_code == "PRE" and result.cards[1].number == "71"
    assert result.cards[2].set_code == "TWM" and result.cards[2].number == "128"


def test_cards_without_set_code_or_number_need_confirmation():
    text = """4 Dreepy
2 Night Stretcher
1 Pikachu
2 Some Card With Many Words
"""
    result = DeckParser().parse(text)
    assert result.ok
    assert all(c.needs_confirmation for c in result.cards)
    assert all(c.set_code == "" and c.number == "" for c in result.cards)
    assert result.cards[3].name == "Some Card With Many Words"
    assert result.cards[0].category == CATEGORY_POKEMON
    assert result.cards[1].category == CATEGORY_TRAINER


def test_lowercase_ex_is_not_mistaken_for_a_set_code():
    result = DeckParser().parse("1 Mew ex 151\n")
    assert result.ok
    card = result.cards[0]
    assert card.needs_confirmation is True
    assert card.set_code == ""
    assert card.name == "Mew ex 151"


def test_illegal_lines_are_reported_with_line_numbers():
    text = """4 Dreepy PRE 71
Latias ex SSP 76
0 Budew PRE 4
abc def
1
"""
    result = DeckParser().parse(text)
    assert not result.ok
    assert result.entry_count == 1
    assert result.total_cards == 4
    assert [e.line_number for e in result.errors] == [2, 3, 4, 5]
    assert all(e.raw_line for e in result.errors)
    assert result.errors[0].line_number == 2


def test_empty_input_and_non_string():
    result = DeckParser().parse("   \n\n  ")
    assert not result.ok
    assert result.errors[0].message
    result2 = DeckParser().parse("# only a comment\n")
    assert not result2.ok
    try:
        DeckParser().parse(None)  # type: ignore[arg-type]
    except TypeError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected TypeError")


def test_deck_size_warning_only_when_not_sixty():
    lines = []
    for i in range(15):
        lines.append("4 Dreepy PRE 71")
    text = "\n".join(lines)
    result = DeckParser().parse(text)
    assert result.ok and result.total_cards == 60
    assert not any("60" in w for w in result.warnings)

    result_short = DeckParser().parse("\n".join(lines[:14]))
    assert result_short.total_cards == 56
    assert any("56" in w and "60" in w for w in result_short.warnings)


def test_total_heading_mismatch_warns():
    text = "Pokémon: 1\n4 Dreepy PRE 71\nTotal: 60\n"
    result = DeckParser().parse(text)
    assert result.ok
    assert any("总数 60" in w for w in result.warnings)


def test_parse_result_serializes():
    data = DeckParser().parse("4 Dreepy PRE 71\n").to_dict()
    assert data["ok"] is True
    assert data["total_cards"] == 4
    assert data["cards"][0]["name"] == "Dreepy"
    assert data["cards"][0]["raw_line"] == "4 Dreepy PRE 71"
    assert set(data["counts"]) == {"pokemon", "trainer", "energy"}


def test_chinese_sample_deck_file_is_a_valid_sixty_card_list():
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "examples" / "deck_sample_zh.txt"
    result = DeckParser().parse(path.read_text(encoding="utf-8"))
    assert result.ok
    assert result.entry_count == 24
    assert result.total_cards == 60
    assert result.counts == {CATEGORY_POKEMON: 18, CATEGORY_TRAINER: 32, CATEGORY_ENERGY: 10}
    assert all(c.set_code and c.number and not c.needs_confirmation for c in result.cards)
    by_name = {c.name: c for c in result.cards}
    assert by_name["多龙巴鲁托ex"].set_code == "PRE" and by_name["多龙巴鲁托ex"].number == "165"
    assert by_name["多龙梅西亚"].quantity == 4 and by_name["多龙梅西亚"].category == CATEGORY_POKEMON
    assert by_name["派帕"].category == CATEGORY_TRAINER
    assert by_name["老大的指令"].category == CATEGORY_TRAINER
    assert by_name["基本火能量"].category == CATEGORY_ENERGY
    assert by_name["发光能量"].category == CATEGORY_ENERGY
    assert not any("60" in w for w in result.warnings)


def test_chinese_energy_names_do_not_misclassify_trainers_without_headings():
    text = """4 能量回收 SVI 171
2 能量转移 SVI 173
4 Energy Retrieval SVI 171
2 Energy Switch SVI 173
4 发光能量 PAL 191
4 基本超能量 MEE 5
3 派帕 OBF 186
3 奇树 PAL 185
4 多龙梅西亚 PRE 71
"""
    result = DeckParser().parse(text)
    assert result.ok
    cats = {c.name: c.category for c in result.cards}
    assert cats["能量回收"] == CATEGORY_TRAINER
    assert cats["能量转移"] == CATEGORY_TRAINER
    assert cats["Energy Retrieval"] == CATEGORY_TRAINER
    assert cats["Energy Switch"] == CATEGORY_TRAINER
    assert cats["发光能量"] == CATEGORY_ENERGY
    assert cats["基本超能量"] == CATEGORY_ENERGY
    assert cats["派帕"] == CATEGORY_TRAINER
    assert cats["奇树"] == CATEGORY_TRAINER
    assert cats["多龙梅西亚"] == CATEGORY_POKEMON
