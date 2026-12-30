"""重新生成时的草稿：先写到 data/.next/，全部查过再一次换上去。中途停在哪一步，看板读到的都是完整的一版。

怎么换（共享盘上、有人正开着看板时也成立）：
1. 新的文件都写进 data/.next/，相对路径和 data/ 里一样；和现在逐字节相同的不留。这时停下，看板照旧读 data/，下次开跑先把草稿清掉。
2. 都查过了，写 data/.next/commit.json（先写临时文件再改名，一步到位）。从这一刻起算换上了：
   读的人（see）先看 .next/ 里有没有这个文件，有就读它，没有才读 data/ 里的；drop 里列的当它不存在。
3. 再把文件一个一个搬进 data/，搬完删掉 commit.json。搬到一半断了、或有文件正被看板占着搬不动，读到的仍然是完整的新一版，
   下次 refresh 先接着搬完。
不给整个文件夹改名：Windows 上只要有人开着里面的一个文件，文件夹就改不了名；改到一半断了，看板会一个文件都读不到。
"""
import contextlib
import json
import os
from pathlib import Path
import shutil
import time
import uuid

NEXT, MARK = ".next", "commit.json"
_mine, _read = {}, {}     # 这个进程正在写的草稿；读过的 commit.json（按文件时间记着，不每次重读）


class Stuck(RuntimeError):
    """上一次换到一半，还有文件搬不动。"""


def _marked(root):
    """已经换上、还没搬完的那一版：{"files": {相对路径: 大小}, "drop": [...]}；没有就是 None。"""
    path = Path(root) / NEXT / MARK
    try:
        at = path.stat()
        tag = at.st_mtime_ns, at.st_size
        if _read.get(path, (None,))[0] != tag:
            _read[path] = tag, _sets(json.loads(path.read_text(encoding="utf-8")))
        return _read[path][1]
    except FileNotFoundError:
        _read.pop(path, None)
        return None


def _sets(mark):
    return dict(files=mark["files"], drop=set(mark["drop"]))


def see(root, rel):
    """data/ 里的相对路径 → 现在该读的那个文件（可能不存在）。正在生成的这个进程看得到自己的草稿，别人只看得到换上了的。"""
    root = Path(root)
    if draft := _mine.get(root):
        return draft.home / rel if rel in draft.files or rel in draft.drop else root / rel
    if mark := _marked(root):
        at = root / NEXT / rel
        if rel in mark["drop"] or rel in mark["files"] and at.is_file():
            return at
    return root / rel


def names(root, folder):
    """一个文件夹里现在有哪些文件名（不含子文件夹、不含点开头的），算上草稿。"""
    root = Path(root)
    here = root / folder
    out = {p.name for p in here.iterdir() if not p.name.startswith(".")} if here.is_dir() else set()
    now = _mine.get(root) and dict(files=_mine[root].files, drop=_mine[root].drop) or _marked(root)
    if now:
        inside = lambda rels: {r.rsplit("/", 1)[1] for r in rels if r.rsplit("/", 1)[0] == folder}
        out = (out | inside(now["files"])) - inside(now["drop"])
    return sorted(out)


def _move(a, b, tries=40):
    """改名盖过去。正被别的程序开着时 Windows 不让盖，等一会儿再试；一直不行就返回 False。"""
    b.parent.mkdir(parents=True, exist_ok=True)
    for n in range(tries):
        try:
            os.replace(a, b)
            return True
        except FileNotFoundError:
            raise
        except OSError:
            time.sleep(min(.05 * (n + 1), .5))
    return False


def _same(a, b):
    if not b.is_file() or a.stat().st_size != b.stat().st_size:
        return False
    with a.open("rb") as x, b.open("rb") as y:
        while True:
            p, q = x.read(1 << 20), y.read(1 << 20)
            if p != q:
                return False
            if not p:
                return True


class Draft:
    """一次生成的草稿。path(rel) 给一个可以写的位置，写完叫 done(rel)；JSON 直接 save(rel, obj)。"""

    def __init__(self, root):
        self.root = Path(root)
        self.home, self.files, self.drop = self.root / NEXT, {}, set()

    def path(self, rel):
        at = self.home / rel
        at.parent.mkdir(parents=True, exist_ok=True)
        return at

    def done(self, rel):
        """写好了一个文件；和现在的逐字节相同就不留。返回是不是真变了。"""
        at = self.home / rel
        self.drop.discard(rel)
        if _same(at, self.root / rel):
            at.unlink()
            self.files.pop(rel, None)
            return False
        self.files[rel] = at.stat().st_size
        return True

    def save(self, rel, obj):
        body = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        now = self.root / rel
        self.drop.discard(rel)
        if now.is_file() and now.stat().st_size == len(body) and now.read_bytes() == body:
            if self.files.pop(rel, None) is not None:
                (self.home / rel).unlink(missing_ok=True)
            return False
        at = self.path(rel)
        with at.open("wb") as h:
            h.write(body)
            h.flush()
            os.fsync(h.fileno())
        self.files[rel] = len(body)
        return True

    def gone(self, rel):
        """新的一版里没有这个文件了。"""
        if self.files.pop(rel, None) is not None:
            (self.home / rel).unlink(missing_ok=True)
        if (self.root / rel).is_file():
            self.drop.add(rel)

    def commit(self):
        """草稿齐不齐再看一遍，写下 commit.json，然后搬。返回换了几个文件。"""
        short = [r for r, size in self.files.items() if not (self.home / r).is_file() or (self.home / r).stat().st_size != size]
        if short:
            raise Stuck(f"草稿里有 {len(short)} 个文件不完整：{'、'.join(short[:10])}")
        if not self.files and not self.drop:
            return 0
        temp = self.home / f".{uuid.uuid4().hex}.tmp"
        with temp.open("w", encoding="utf-8") as h:
            json.dump({"files": self.files, "drop": sorted(self.drop)}, h, ensure_ascii=False)
            h.flush()
            os.fsync(h.fileno())
        if not _move(temp, self.home / MARK):
            raise Stuck("commit.json 写不下去")
        _mine.pop(self.root, None)
        return len(self.files) + len(self.drop)


def fold(root):
    """把已经换上的那一版搬进 data/。返回还有几个搬不动（正被占着）；0 就是搬完了。没有要搬的什么也不做。"""
    root = Path(root)
    mark, home, left = _marked(root), root / NEXT, 0
    if mark is None:
        return 0
    # 总目录最后搬：不走 see 直接读 data/ 的程序，也先看到新表再看到新目录
    for rel in sorted(mark["files"], key=lambda r: r == "_site/index.json"):
        at = home / rel
        if at.is_file():
            left += not _move(at, root / rel)
        elif not (root / rel).is_file() or (root / rel).stat().st_size != mark["files"][rel]:
            raise Stuck(f"换到一半的 {rel} 两边都找不到完整的")
    if left:
        return left
    for rel in mark["drop"]:
        with contextlib.suppress(FileNotFoundError):
            try:
                (root / rel).unlink()
            except PermissionError:
                left += 1
    if not left:
        (home / MARK).unlink()
        shutil.rmtree(home, ignore_errors=True)
    return left


@contextlib.contextmanager
def drafting(root):
    """开一份草稿。先把上一次换到一半的搬完，再清掉上一次没换上的草稿。里面出了错就整份不要。"""
    root = Path(root)
    if left := fold(root):
        raise Stuck(f"上一次换上的还有 {left} 个文件搬不动，多半是看板正开着读它们。关掉看板再跑一次")
    shutil.rmtree(root / NEXT, ignore_errors=True)
    draft = _mine[root] = Draft(root)
    try:
        yield draft
    finally:
        _mine.pop(root, None)
        if _marked(root) is None:
            shutil.rmtree(root / NEXT, ignore_errors=True)


def now(root):
    """这个进程正在写的草稿；没有就是 None。"""
    return _mine.get(Path(root))
