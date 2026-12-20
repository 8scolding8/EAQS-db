"""看板页面底纹网格的 PNG 图块：按样式里的颜色变量算出该是什么样，生成和解开都在这里（不靠图像库）。

底纹是 32px 的网格，线是 --grid（--main 按比例叠在透明上），铺在 --bg 上；横竖两条线的交点叠两次。
样式里不用两层渐变画它，改用不透明的小图块平铺（1x 32×32，2x 64×64，线宽 1、2 个设备像素）：
渐变每个点都要现算，没有显卡的机器上滚到哪里、哪里的图块就要整块重画（S5 第九轮复测，问题清单 4-17）。

改了 --bg、--main 或 --grid 以后，运行 python tests/site/grid_tile.py，把打印出来的两行换进 site/css/app.css 的 body 规则。
tests/site/test_static.py 会解开样式里的图块逐点核对。
"""
import base64
import re
import struct
import zlib
from pathlib import Path

CSS = Path(__file__).resolve().parents[2] / "site" / "css" / "app.css"


def _hex(s):
    return tuple(int(s[i:i + 2], 16) for i in (1, 3, 5))


def colors(css):
    """(底, 线, 交点) 三个 RGB。按浏览器叠半透明色的算法：上色 × 比例 + 下色 × (1 − 比例)，最后四舍五入。"""
    bg = _hex(re.search(r"--bg:\s*(#[0-9a-fA-F]{6})", css).group(1))
    main = _hex(re.search(r"--main:\s*(#[0-9a-fA-F]{6})", css).group(1))
    a = float(re.search(r"--grid:\s*color-mix\(in srgb, var\(--main\) ([\d.]+)%, transparent\)", css).group(1)) / 100
    line = tuple(m * a + b * (1 - a) for m, b in zip(main, bg))
    corner = tuple(m * a + l * (1 - a) for m, l in zip(main, line))
    r = lambda c: tuple(int(v + 0.5) for v in c)
    return r(bg), r(line), r(corner)


def expected(scale, bg, line, corner):
    """scale 倍的图块（边长 32 × scale）：上边、左边各一条宽 scale 的线，左上角是交点。"""
    n = 32 * scale
    return [[corner if x < scale and y < scale else line if x < scale or y < scale else bg for x in range(n)] for y in range(n)]


def encode(pixels):
    """RGB 8 位、每行过滤类型 0、不隔行的 PNG，写成 data URI。"""
    n = len(pixels)
    raw = b"".join(b"\x00" + b"".join(bytes(c) for c in row) for row in pixels)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode()


def decode(uri):
    """解开 encode 写出的那种 PNG，返回逐行的 RGB 列表；不是那种写法就报错。"""
    png = base64.b64decode(uri.split(",", 1)[1])
    assert png[:8] == b"\x89PNG\r\n\x1a\n", "不是 PNG"
    pos, idat, head = 8, b"", None
    while pos < len(png):
        size, kind = struct.unpack(">I4s", png[pos:pos + 8])
        data = png[pos + 8:pos + 8 + size]
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", data)
        elif kind == b"IDAT":
            idat += data
        pos += 12 + size
    w, h, depth, ctype, _, _, interlace = head
    assert (depth, ctype, interlace) == (8, 2, 0), "只认 RGB 8 位、不隔行"
    raw = zlib.decompress(idat)
    rows, stride = [], 1 + 3 * w
    for y in range(h):
        line = raw[y * stride:(y + 1) * stride]
        assert line[0] == 0, "只认过滤类型 0"
        rows.append([tuple(line[1 + 3 * x:4 + 3 * x]) for x in range(w)])
    return rows


if __name__ == "__main__":
    c = colors(CSS.read_text("utf-8"))
    one, two = encode(expected(1, *c)), encode(expected(2, *c))
    print(f'  background-image: url("{one}");')
    print(f'  background-image: image-set(url("{one}") 1x, url("{two}") 2x); background-size: 32px 32px;')
