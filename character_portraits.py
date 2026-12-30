"""Resolve the character names in a rotation title and load bundled portraits."""

from functools import lru_cache
import json
from pathlib import Path
import re
from unicodedata import normalize

from PIL import Image, ImageDraw


DIRECTORY = Path(__file__).resolve().parent / "assets" / "character-portraits"
ALIASES = {
    "露": "露西", "丽": "丽贝卡", "洛": "洛瑟菈", "仇": "仇远", "莉": "莉莉",
    "安": "安可", "爱": "爱弥斯", "爱弥": "爱弥斯", "奥": "奥古斯塔",
    "白": "白芷", "卜": "卜灵", "布": "布兰特", "炽": "炽霞",
    "达": "达妮娅", "丹": "丹瑾", "灯": "灯灯", "绯": "绯雪", "菲": "菲比",
    "弗": "弗洛洛", "忌": "忌炎", "鉴": "鉴心", "今": "今汐", "景": "景燃",
    "卡": "卡提希娅", "卡提": "卡提希娅", "坎": "坎特蕾拉", "珂": "珂莱塔",
    "琳": "琳奈", "洛可": "洛可可", "洛瑟": "洛瑟菈", "露帕": "露帕",
    "莫": "莫宁", "莫特": "莫特斐", "千": "千咲", "清": "清宵", "散": "散华",
    "守": "守岸人", "守岸": "守岸人", "穗": "穗穗", "锁": "锁暝",
    "维": "维里奈", "维里": "维里奈", "维神": "维里奈", "西": "西格莉卡", "夏": "夏空",
    "吟": "吟霖", "尤": "尤诺", "月": "尤诺", "赞": "赞妮", "长": "长离",
    "折": "折枝", "暗": "漂泊者·湮灭", "暗主": "漂泊者·湮灭",
    "光主": "漂泊者·衍射", "风主": "漂泊者·气动",
    "电": "漂泊者·导电", "电主": "漂泊者·导电", "导电主": "漂泊者·导电",
}
TRADITIONAL = str.maketrans("緋維愛彌達婭諾蘭電鎖暝滅氣華長吟讚鑒奧燈羅貝", "绯维爱弥达娅诺兰电锁暝灭气华长吟赞鉴奥灯罗贝")
SUFFIX = re.compile(r"\s*[\d(\[【（]|\s*(?:战歌|高链|低链|单人|双人|进阶|测试|毕业|低配|满链|充能|循环|导入|排轴|速刷|轴|草稿|高练度|低练度|专用|自用|刷)")
INLINE_CHAIN = re.compile(r"(?:\d+(?:[/+＋]\d+)*\s*链|\d+(?:[/+＋]\d+)*)")
SEPARATORS = re.compile(r"[\s+＋/、,，]+")


@lru_cache(maxsize=1)
def _catalog():
    return json.loads((DIRECTORY / "catalog.json").read_text(encoding="utf-8"))["portraits"]


@lru_cache(maxsize=1)
def _tokens():
    names = dict(ALIASES)
    names.update((name, name) for name in _catalog())
    return names, re.compile("|".join(map(re.escape, sorted(names, key=len, reverse=True))))


def _match_squad(text, names, tokens):
    squad = []
    while text and len(squad) < 3:
        match = tokens.match(text)
        if not match:
            return ()
        squad.append(names[match[0]])
        text = text[match.end():]
    return tuple(squad) if not text and len(set(squad)) == len(squad) else ()


@lru_cache(maxsize=256)
def rotation_characters(title):
    """The title lists party positions 1–3, independently of the turn order."""
    normalized = normalize("NFKC", title).translate(TRADITIONAL).strip()
    names, tokens = _tokens()
    strict = SEPARATORS.sub("", SUFFIX.split(normalized, maxsplit=1)[0])
    squad = _match_squad(strict, names, tokens)
    if squad:
        return squad
    # Support titles with leading/inline constellation numbers (e.g. "6清3莫刷4C", "21弗维4c", "4/6链绯雪刷4C").
    cleaned = re.split(r"[\(\[【（]", normalized, maxsplit=1)[0]
    cleaned = re.split(
        r"(?:刷\s*\d*\s*[cC]?|\d+\s*[cC]|草稿|高练度|低练度|专用|自用|战歌|高链|低链|单人|双人|进阶|测试|毕业|低配|满链|充能|循环|导入|排轴|速刷|轴)",
        cleaned,
        maxsplit=1,
    )[0]
    cleaned = INLINE_CHAIN.sub("", cleaned)
    cleaned = SEPARATORS.sub("", cleaned)
    return _match_squad(cleaned, names, tokens)


@lru_cache(maxsize=256)
def portrait(name, size):
    filename = _catalog().get(name)
    if not filename:
        return None
    with Image.open(DIRECTORY / filename) as source:
        image = source.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    backing = Image.new("RGBA", (size, size), "#294256")
    backing.alpha_composite(image)
    mask = Image.new("L", (size * 3, size * 3))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size * 3 - 1, size * 3 - 1),
                                           radius=max(5, size // 5) * 3, fill=255)
    backing.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
    return backing
