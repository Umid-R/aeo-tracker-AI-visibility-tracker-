"""Brand extraction v1 (string matching against brands.yaml)."""
import pytest
import yaml

from extract import compile_patterns, extract_v1


@pytest.fixture(scope="module")
def patterns():
    with open("brands.yaml", encoding="utf-8") as f:
        return compile_patterns(yaml.safe_load(f))


def found(text, patterns):
    return [(m["brand"], m["position"]) for m in extract_v1(text, patterns)]


def test_brands_in_order_of_first_appearance(patterns):
    assert found("Try Mega Coffee, or Starbucks if you want quiet.", patterns) == [
        ("Mega Coffee", 1), ("Starbucks", 2)]


def test_korean_name_matches_with_particle(patterns):
    # Korean particles attach to the name: 메가커피가, 스타벅스는
    assert found("메가커피가 제일 싸고 스타벅스는 비싸요", patterns) == [
        ("Mega Coffee", 1), ("Starbucks", 2)]


def test_same_brand_in_two_languages_counts_once(patterns):
    assert found("Starbucks (스타벅스) is everywhere. Starbucks again.", patterns) == [("Starbucks", 1)]


def test_case_insensitive(patterns):
    assert found("compose coffee is cheap", patterns) == [("Compose Coffee", 1)]


def test_longest_alias_wins(patterns):
    # "Ediya Coffee" must not also count a separate "Ediya" match
    assert found("Ediya Coffee has the most stores.", patterns) == [("Ediya", 1)]
    assert found("Mega MGC Coffee is big.", patterns) == [("Mega Coffee", 1)]


def test_normal_english_word_is_not_a_brand(patterns):
    # "Mammoth" alone is deliberately not an alias
    assert found("They serve mammoth-sized drinks.", patterns) == []


def test_cafe_24_english_is_not_matched(patterns):
    # only the Korean "카페24" is an alias, so "cafe 24 hours" is not a brand
    assert found("Is there a cafe 24 hours open near me?", patterns) == []


def test_korean_24_hour_cafe_is_not_cafe_24(patterns):
    assert found("근처에 카페24시 매장이 있어요", patterns) == []
    assert found("카페24시간 영업하는 곳", patterns) == []


def test_cafe_24_brand_still_matches(patterns):
    assert found("카페24는 저렴해요", patterns) == [("Cafe 24", 1)]
    assert found("카페24에서 만나요", patterns) == [("Cafe 24", 1)]


def test_caffe_bene_spellings(patterns):
    # AI answers spell it several ways; all are one brand, and the Korean name counts once with them
    for text in ("**Cafe Bene (카페베네):** dessert menu", "Caffè Bene is older.", "Caffe Bene franchise",
                 "카페베네에서 빙수"):
        assert found(text, patterns) == [("Caffe Bene", 1)], text


def test_paul_bassett_spaced_korean_spelling(patterns):
    # Korean answers write it with or without a space; both count once, also next to the English name
    for text in ("**커피 맛:** 폴 바셋", "폴바셋에서 라떼", "**1. 폴 바셋 (Paul Bassett)**"):
        assert found(text, patterns) == [("Paul Bassett", 1)], text


def test_mammoth_express_unspaced_korean_spelling(patterns):
    # Claude writes 매머드익스프레스 without a space; it must count as Mammoth Coffee, once
    for text in ("**저가 커피:** 매머드익스프레스", "매머드 익스프레스에서 아메리카노", "**매머드익스프레스 (Mammoth Express)**"):
        assert found(text, patterns) == [("Mammoth Coffee", 1)], text


def test_coffee_libre_spellings(patterns):
    # GPT names Coffee Libre for specialty coffee; English and Korean (spaced or not) count once together
    for text in ("- **Coffee Libre** — a strong choice for serious coffee", "커피리브레 연남점",
                 "**커피 리브레 (Coffee Libre)**"):
        assert found(text, patterns) == [("Coffee Libre", 1)], text
    # bare "Libre" is not an alias
    assert found("Libre means free in Spanish.", patterns) == []


def test_hollys_apostrophe_spelling(patterns):
    # Gemini sometimes writes Holly's (curly or straight apostrophe); it is the same chain as Hollys
    for text in ("Premium chains: *Holly’s, Angel-in-us.*", "**Holly's Coffee** has many outlets",
                 "**Hollys Coffee (할리스커피)**"):
        assert found(text, patterns)[0] == ("Hollys", 1), text
    assert found("*A Twosome Place, Paul Bassett, Holly’s, Angel-in-us.*", patterns) == [
        ("A Twosome Place", 1), ("Paul Bassett", 2), ("Hollys", 3), ("Angel-in-us", 4)]


def test_dalkomm_spellings(patterns):
    # Claude writes "Dal.komm Coffee (달콤커피)"; older answers also had "Dal.komma"
    for text in ("**Dal.komm Coffee (달콤커피):** A dessert-focused cafe",
                 "Dal.komm are good.", "Try **Dal.komma** for a nice view", "달콤커피에서 케이크"):
        assert found(text, patterns) == [("Dal.komm Coffee", 1)], text
    # bare 달콤 means "sweet" and is not an alias
    assert found("커피와 함께 먹기 좋은 달콤쌉싸름한 맛", patterns) == []


def test_cafe_onion_spellings(patterns):
    # all three models named it on 2027-01-01, as "Cafe Onion (Anguk Branch)" or "Onion Anguk"
    for text in ("- **Cafe Onion:** Well-known Seongsu-dong cafe", "*   **Cafe Onion (Anguk Branch)**",
                 "**Onion Anguk** for the overall café experience", "카페 어니언 안국점", "어니언 성수에서 빵"):
        assert found(text, patterns) == [("Cafe Onion", 1)], text
    # bare "onion" and 어니언 are ordinary words, not aliases
    assert found("Try the onion bagel, or 어니언링 with a latte.", patterns) == []
