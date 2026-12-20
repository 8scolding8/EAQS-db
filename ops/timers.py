"""eaqs timers install|status|remove|print：Linux（systemd）上的定时器（第二版计划第八节）。

每天按北京时间叫三次作业：晨档 08:30、晚档 20:00、补档 23:00（eaqs job morning|evening|late）。
- 单元文件按包现在所在的位置生成（WorkingDirectory、ExecStart），仓库里不存任何路径；包搬了位置就重新 install，
  eaqs timers status 会发现装着的单元指向别处。
- OnCalendar 写明 Asia/Shanghai，不依赖这台机器的时区设置。
- Persistent=true：关机或休眠时错过的那一次，开机后补跑一次（作业自己判断要做什么，漏掉的交易日逐日补齐）。
- 装在当前用户的 systemd（~/.config/systemd/user，或 XDG_CONFIG_HOME 下的同名目录）。没登录时也要触发，
  需要管理员给这个用户开 linger（loginctl enable-linger 加用户名）；没开时 install 照装，最后一行转人。
- 只支持 Linux。别的系统给出 E520 和替代办法（Windows 用任务计划程序在这三个时刻运行 eaqs.cmd job …）。

--dir 指定放单元文件的目录时只写文件、不调 systemctl（测试和给管理员审阅用）。
"""
import argparse
import getpass
import os
from pathlib import Path
import shutil
import subprocess
import sys

from eaqs_db import paths
from .protocol import human, line, next_step, ok

SLOTS = (("morning", "晨档", "08:30"), ("evening", "晚档", "20:00"), ("late", "补档", "23:00"))
PREFIX = "eaqs-db"
LINGER = Path("/var/lib/systemd/linger")


def unit_dir(given=None):
    if given:
        return Path(given)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "systemd" / "user"


def shown(folder):
    """屏幕上怎么写这个目录：家目录下的写成 ~/…，不显示用户名。"""
    try:
        return "~/" + folder.resolve().relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return paths.relative(folder)


def unsafe(home):
    """包所在路径里有 systemd 单元文件不好写的字符就返回说明。空格、中文可以。"""
    text = str(home)
    if not text.startswith("/"):
        return "包的位置不是 Linux 上的绝对路径（以 / 开头）"
    bad = sorted({c for c in text if c in '\\"\'\n\r\t' or ord(c) < 32})
    if bad:
        return "包所在的路径里有反斜杠、引号或控制字符，systemd 单元文件写不了，请把包放到别的位置"
    return None


def exec_quote(text):
    """ExecStart 里的一个参数：放进双引号；% 是 systemd 的占位符、$ 是环境变量，都要双写。"""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def units(home):
    """→ {文件名: 内容}。home 是包根（绝对路径）。"""
    out = {}
    folder = str(home).replace("%", "%%")
    launcher = exec_quote(str(home).rstrip("/") + "/eaqs")
    for slot, name, hhmm in SLOTS:
        out[f"{PREFIX}-{slot}.service"] = "\n".join([
            "[Unit]",
            f"Description=EAQS-db {name}作业（北京时间 {hhmm}）",
            "",
            "[Service]",
            "Type=oneshot",
            f"WorkingDirectory={folder}",
            # 用 /bin/sh 运行启动器：文件夹拷来时丢了可执行位也能跑
            f"ExecStart=/bin/sh {launcher} job {slot}",
            "TimeoutStartSec=6h",
            "",
        ])
        out[f"{PREFIX}-{slot}.timer"] = "\n".join([
            "[Unit]",
            f"Description=EAQS-db {name}定时器（每天北京时间 {hhmm}，错过的开机后补跑）",
            "",
            "[Timer]",
            f"OnCalendar=*-*-* {hhmm}:00 Asia/Shanghai",
            "Persistent=true",
            "AccuracySec=1min",
            f"Unit={PREFIX}-{slot}.service",
            "",
            "[Install]",
            "WantedBy=timers.target",
            "",
        ])
    return out


def systemctl(*args):
    """调 systemctl --user；返回 (退出码, 输出)。"""
    proc = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def lingering():
    """这个用户开了 linger 没有（没登录时 systemd 用户实例也在跑）。判断不了返回 None。"""
    try:
        return (LINGER / getpass.getuser()).exists()
    except (OSError, KeyError):
        return None


def guard(files_only=False):
    """装定时器之前的检查：不是 Linux（只写文件时不查）、数据根是自带的展示库、包的路径写不进单元文件
    → 返回 (码, 说明)。"""
    if not files_only and not sys.platform.startswith("linux"):
        return ("E520", "定时器只支持 Linux（systemd）。Windows 上请用任务计划程序在北京时间 08:30、20:00、23:00 "
                        "分别运行 eaqs.cmd job morning、evening、late（工作目录设为包所在的文件夹）")
    try:
        root = paths.data_root()
    except ValueError as exc:
        return ("E401", f"配置有误：{exc}")
    if root.resolve() == (paths.HOME / "data").resolve():
        return ("E401", "数据根是包里自带的一周库 data/（公开的展示库），定时作业不更新它："
                        "先在 config/local.toml 写 [paths] db = \"db\" 改用工作库")
    why = unsafe(paths.HOME)
    if why:
        return ("E520", why)
    return None


def install(folder, files_only):
    stop = guard(files_only)
    if stop:
        return human(*stop)
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in units(paths.HOME).items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    line("通过", f"写好 {len(SLOTS) * 2} 个单元文件：{shown(folder)}/{PREFIX}-*.service、*.timer")
    if files_only:
        return ok(f"timers：单元文件已写到 {shown(folder)}（只写文件，没有启用）")
    if not shutil.which("systemctl"):
        return human("E520", "这台机器上没有 systemctl，定时器装不上")
    code, out = systemctl("daemon-reload")
    if code:
        line("失败", out[:300])
        return human("E520", "systemctl --user daemon-reload 失败（这个用户的 systemd 实例没起来？），见上一行")
    code, out = systemctl("enable", "--now", *(f"{PREFIX}-{slot}.timer" for slot, _, _ in SLOTS))
    if code:
        line("失败", out[:300])
        return human("E520", "启用定时器失败，见上一行")
    line("通过", "三个定时器已启用：晨档 08:30、晚档 20:00、补档 23:00（北京时间），错过的开机后补跑")
    if lingering() is False:
        line("提醒", "这个用户没开 linger：没登录时 systemd 用户实例不运行，定时器不会触发")
        return human("E520", "定时器已装好，但没登录时不会触发：请管理员为运行作业的这个用户执行 loginctl enable-linger 加用户名")
    return ok("timers install：三个定时器已启用")


def status(folder, files_only):
    want = units(paths.HOME)
    missing, moved = [], []
    for name, text in want.items():
        f = folder / name
        if not f.is_file():
            missing.append(name)
        elif f.read_text("utf-8") != text:
            moved.append(name)
    if missing:
        line("失败", f"没装的单元 {len(missing)} 个：{'、'.join(missing[:6])}")
        return next_step("timers install")
    if moved:
        line("失败", f"装着的单元与这个包现在的位置或写法不一致（包搬过位置？）：{'、'.join(moved[:6])}")
        return next_step("timers install")
    line("通过", f"单元文件齐全，指向这个包（{shown(folder)}）")
    if files_only:
        return ok("timers status：单元文件与这个包一致（没有检查 systemd）")
    if not shutil.which("systemctl"):
        return human("E520", "这台机器上没有 systemctl，看不了定时器状态")
    bad = []
    for slot, name, hhmm in SLOTS:
        timer = f"{PREFIX}-{slot}.timer"
        enabled = systemctl("is-enabled", timer)[1]
        active = systemctl("is-active", timer)[1]
        good = enabled == "enabled" and active == "active"
        line("通过" if good else "失败", f"{name}定时器（{hhmm}）：{enabled}，{active}")
        if not good:
            bad.append(name)
    if bad:
        return next_step("timers install")
    if lingering() is False:
        return human("E520", "定时器在，但这个用户没开 linger，没登录时不会触发：请管理员执行 loginctl enable-linger 加用户名")
    return ok("timers status：三个定时器都已启用")


def remove(folder, files_only):
    names = list(units(paths.HOME))
    if not files_only and shutil.which("systemctl"):
        systemctl("disable", "--now", *(f"{PREFIX}-{slot}.timer" for slot, _, _ in SLOTS))
    gone = 0
    for name in names:
        f = folder / name
        if f.is_file():
            f.unlink()
            gone += 1
    if not files_only and shutil.which("systemctl"):
        systemctl("daemon-reload")
    if files_only:
        return ok(f"timers remove：删了 {gone} 个单元文件（只删文件，没有调 systemd）")
    return ok(f"timers remove：删了 {gone} 个单元文件，定时器已停用")


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs timers", description="Linux 上的定时器：每天北京时间 08:30、20:00、23:00 运行 eaqs job")
    p.add_argument("action", choices=("install", "status", "remove", "print"))
    p.add_argument("--dir", help="放单元文件的目录（默认这个用户的 systemd 目录）；指定时只写文件、不调 systemctl")
    a = p.parse_args(argv)
    folder = unit_dir(a.dir)
    if a.action == "print":
        for name, text in units(paths.HOME).items():
            print(f"# ---- {name}")
            print(text)
        return ok("timers print：上面是按这个包现在的位置生成的单元文件")
    return {"install": install, "status": status, "remove": remove}[a.action](folder, bool(a.dir))
