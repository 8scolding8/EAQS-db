"""重做大字用的字体子集：python tools/title_font.py <ZhuqueFangsong-Regular.ttf>

看板上只有几处大字用朱雀仿宋（SIL OFL 1.1，github.com/TrionesType/zhuque 的发布包，0.212）：搜索框里的「找一个数」、
空状态的大字（没找到、现在取不到）、「接到 AI」的步骤数字。整套字体几 MB，网页只带这几处用得到的字。
改了这几处的字就照上面的命令重做一次；tests/site/test_static.py 会报出缺哪些字。要先装 fonttools 和 brotli（不在 requirements.lock 里，运行时用不到）。
"""
from pathlib import Path
import re
import sys

HOME = Path(__file__).resolve().parents[1]
FONTS = HOME / "site/vendor/fonts"
OUT, CHARS = FONTS / "zhuque-fangsong-subset-0.212.woff2", FONTS / "zhuque-chars.txt"
WIDE = re.compile(r"[\u2e80-\u9fff\uff00-\uffef\u3000-\u303f·–—]")
# 用这个字体的几处：样式里写着 var(--song) 的选择器，在页面上对应 class: 'none' 的大字和搜索框的占位字
BIG = re.compile(r"""class: 'none'[^}]*\}, '([^']+)'""")
HINT = re.compile(r'id="q"[^>]*placeholder="([^"]+)"')


def needed():
    """这几处会出现的字，加上数字和西文。"""
    text = "".join(HINT.findall((HOME / "site/index.html").read_text("utf-8")))
    for p in sorted((HOME / "site/js").rglob("*.js")):
        text += "".join(BIG.findall(p.read_text("utf-8")))
    return "".join(sorted(set(WIDE.findall(text)))) + "".join(chr(c) for c in range(0x20, 0x7f))


if __name__ == "__main__":
    from fontTools import subset
    chars = "".join(sorted(set(needed())))
    options = subset.Options(flavor="woff2", layout_features=["kern", "lnum", "tnum", "locl"], hinting=False)
    font = subset.load_font(sys.argv[1], options)
    s = subset.Subsetter(options)
    s.populate(text=chars)
    s.subset(font)
    subset.save_font(font, str(OUT), options)
    CHARS.write_text(chars + "\n", encoding="utf-8")
    print(f"{len(chars)} 个字，{OUT.stat().st_size / 1000:.0f} KB")
