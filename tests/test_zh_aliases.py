from app.zh_aliases import contains_cjk, english_aliases_for, normalize_alias_key


def test_contains_cjk():
    assert contains_cjk("友好宝芬") is True
    assert contains_cjk("多龙巴鲁托ex") is True
    assert contains_cjk("Buddy-Buddy Poffin") is False
    assert contains_cjk("") is False
    assert contains_cjk(None) is False


def test_buddy_buddy_poffin_aliases_and_variants():
    assert english_aliases_for("友好宝芬") == ["Buddy-Buddy Poffin"]
    assert english_aliases_for("友友宝芬") == ["Buddy-Buddy Poffin"]
    assert english_aliases_for("  友 好 宝 芬  ") == ["Buddy-Buddy Poffin"]
    assert english_aliases_for("友好宝芬") is not english_aliases_for("友好宝芬")  # copies


def test_common_trainers_pokemon_and_energy_aliases():
    assert english_aliases_for("老大的指令") == ["Boss's Orders"]
    assert english_aliases_for("博士的研究") == ["Professor's Research"]
    assert english_aliases_for("派帕") == ["Arven"]
    assert english_aliases_for("奇树") == ["Iono"]
    assert english_aliases_for("高级球") == ["Ultra Ball"]
    assert english_aliases_for("夜间担架") == ["Night Stretcher"]
    assert english_aliases_for("多龙梅西亚") == ["Dreepy"]
    assert english_aliases_for("多龙巴鲁托ex") == ["Dragapult ex"]
    assert english_aliases_for("多龙巴鲁托 ex") == ["Dragapult ex"]
    assert english_aliases_for("多龙巴鲁托") == ["Dragapult"]
    assert english_aliases_for("皮卡丘") == ["Pikachu"]
    assert english_aliases_for("拉帝亚斯ex") == ["Latias ex"]
    assert english_aliases_for("基本超能量") == ["Basic Psychic Energy"]
    assert english_aliases_for("发光能量") == ["Luminous Energy"]


def test_unknown_or_non_chinese_names_have_no_aliases():
    assert english_aliases_for("完全不存在的卡牌") == []
    assert english_aliases_for("Pikachu") == []
    assert english_aliases_for("") == []
    assert english_aliases_for(None) == []
    # Traditional-only or unlisted names are simply not in the reference table.
    assert english_aliases_for("友好寶芬") == []


def test_normalize_alias_key():
    assert normalize_alias_key(" 多龙巴鲁托 EX ") == "多龙巴鲁托ex"
    assert normalize_alias_key("卡璞・鸣鸣") == "卡璞鸣鸣"
    assert normalize_alias_key("Boss's Orders") == "bosssorders"
