"""eaqs setup：按 requirements.lock 准备 Python 环境（只用标准库，装依赖之前也能跑）。

- 当前解释器已满足锁定版本：记下它（runtime/python.txt，给启动器用），不装任何东西。
  包里已有 .venv 时启动器先用它，不用记；设了 EAQS_PYTHON 也照记（只在第一次 setup 时设，以后不设也能用）。
  Windows 上路径含非 ASCII 字符时记 8.3 短路径；仍记不了，最后一行给 EAQS NEXT: … setup --venv（在包里建环境）。
- 不满足：在包里建 .venv，按锁定版本联网安装（需要能访问 Python 包索引），装完再复查一遍。
- --check：只检查，不改任何东西。
Python 环境不跟着文件夹搬，每台机器各自跑一次 setup。
"""
import argparse
from importlib import metadata
import os
import re
import subprocess
import sys

from eaqs_db.paths import HOME, runtime
from .protocol import human, line, next_step, ok

LOCK = HOME / "requirements.lock"
PYTHON = (3, 13)
VENV = HOME / ".venv"


def _applies(marker):
    m = re.fullmatch(r'sys_platform\s*(==|!=)\s*"([^"]+)"', marker.strip())
    if not m:
        raise ValueError(f"requirements.lock 里有不认识的条件：{marker.strip()}")
    return (sys.platform == m.group(2)) == (m.group(1) == "==")


def requirements():
    """[(包名, 版本)]，只含本平台需要的。"""
    out = []
    for raw in LOCK.read_text("utf-8").splitlines():
        text = raw.split("#", 1)[0].strip()
        if not text:
            continue
        spec, _, marker = text.partition(";")
        name, sep, version = spec.strip().partition("==")
        if not sep or not name.strip() or not version.strip():
            raise ValueError(f"requirements.lock 这一行看不懂：{raw.strip()}")
        if marker.strip() and not _applies(marker):
            continue
        out.append((name.strip(), version.strip()))
    return out


def problems():
    """当前解释器与锁定版本的差异；空列表表示全部符合。"""
    bad = []
    if sys.version_info[:2] != PYTHON:
        bad.append(f"Python 是 {sys.version.split()[0]}，需要 {PYTHON[0]}.{PYTHON[1]}")
    for name, version in requirements():
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            bad.append(f"缺 {name}（需要 {version}）")
            continue
        if have != version:
            bad.append(f"{name} 是 {have}，需要 {version}")
    return bad


def _launcher_path(python):
    """记给启动器的解释器路径。Windows 的 eaqs.cmd 按控制台代码页读 runtime/python.txt，
    路径里有非 ASCII 字符（例如中文用户名）会读错，所以改记 8.3 短路径；短路径仍不是 ASCII 时返回 None。
    Linux、macOS 的启动器按字节读，不用改。"""
    text = str(python)
    if os.name != "nt" or text.isascii():
        return text
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetShortPathNameW(text, buf, len(buf))
    short = buf.value if 0 < n < len(buf) else ""
    return short if short.isascii() and short else None


def _venv_python():
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _record(python):
    """记下给启动器用的解释器（runtime/python.txt）。包里有 .venv 时启动器先用它，不用记。
    设了 EAQS_PYTHON 也照记：交接文档让人只在第一次 setup 时设，以后不设，启动器就靠这个记录。
    （S9 搬迁演练发现：原来设了就不记，解释器又已满足锁定版本、不建 .venv，变量一去掉启动器就找不到 3.13。）
    返回 False 表示记不了（eaqs.cmd 读不了这个路径）。"""
    if _venv_python().exists():
        return True
    target = runtime("python.txt")
    value = _launcher_path(python)
    if value is None:
        target.unlink(missing_ok=True)
        line("提醒", "当前解释器的路径含非 ASCII 字符，eaqs.cmd 读不了这个记录；改在包里建 .venv")
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(value + "\n", encoding="utf-8")
    return True


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs setup")
    p.add_argument("--check", action="store_true", help="只检查，不安装、不记录")
    p.add_argument("--venv", action="store_true", help="不用当前解释器，一律在包里建 .venv 并安装")
    a = p.parse_args(argv)
    try:
        bad = problems()
        count = len(requirements())
    except (OSError, ValueError) as exc:
        return human("E401", f"读不了 requirements.lock：{exc}")
    if not bad and not a.venv:
        if not a.check and not _record(sys.executable):
            return next_step("setup --venv")
        return ok(f"setup 当前 Python 满足 requirements.lock（{count} 个包）")
    for b in bad:
        line("不符", b)
    if a.check:
        return next_step("setup")
    if sys.version_info[:2] != PYTHON:
        return human("E400", f"需要 Python {PYTHON[0]}.{PYTHON[1]}：请先装好，再用它运行 eaqs.py setup")
    python = _venv_python()
    if not python.exists():
        line("进行", "在包里建 .venv")
        import venv
        venv.create(VENV, with_pip=True)
    line("进行", "按 requirements.lock 安装依赖（需要联网）")
    r = subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                        "-r", str(LOCK)], cwd=HOME)
    if r.returncode:
        return human("E400", "按 requirements.lock 安装依赖失败，见上面 pip 的输出")
    r = subprocess.run([str(python), "-I", "-B", "-X", "utf8", str(HOME / "eaqs.py"), "setup", "--check"],
                       cwd=HOME, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode:
        print(r.stdout, end="")
        return human("E400", "装完后版本仍与 requirements.lock 不符")
    return ok(f"setup 已在 .venv 装好依赖（{count} 个包）")
