"""EAQS-db 唯一算路径的地方（纯标准库，装依赖之前也能用）。

- 包根（HOME）= 本文件所在文件夹的上一级，也就是 eaqs.py 所在的文件夹。
  整个文件夹可以改名、搬到任何位置，程序从自己的位置推出包根。
- 配置：config/eaqs.toml（进仓库，只写相对路径）+ config/local.toml（本机，不进仓库）。
  同名项以 local.toml 为准。配置里的相对路径一律相对于包根。
- 环境变量可以覆盖（现有测试靠它），但必须写绝对路径（我定，沿用原来的严格检查）。
- 写进数据、日志、目录、看板、报告的路径一律是相对路径；本模块只在内存里用绝对路径。
"""
from functools import lru_cache
import os
from pathlib import Path
import tomllib

HOME = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "paths": {"db": "data", "runtime": "runtime"},
    "tushare": {"token_file": "secrets/tushare_token.txt"},
    "update": {"legacy_root": ""},
    "disk": {"stop_gb": 20},
    "publish": {"max_span_days": 31},
}
MAX_SPAN_DAYS = 92  # publish.max_span_days 最多只能设到这么多天（第二版计划 6.1：正式库永不进公开仓库）


def _read(path):
    if not path.is_file():
        return {}
    with path.open("rb") as h:
        return tomllib.load(h)


@lru_cache(maxsize=1)
def config():
    """合并后的配置：默认值 ← eaqs.toml ← local.toml。"""
    merged = {k: dict(v) for k, v in DEFAULTS.items()}
    for name in ("eaqs.toml", "local.toml"):
        for section, values in _read(HOME / "config" / name).items():
            if not isinstance(values, dict):
                raise ValueError(f"config/{name} 的 {section} 应写成一节 [{section}]")
            merged.setdefault(section, {}).update(values)
    return merged


def setting(section, key):
    return config()[section][key]


def resolve(value):
    """配置里的路径 → 绝对路径。相对路径按包根算；只做字面上的 .. 合并，不跟随链接，
    这样调用方原有的「拒绝重定向」检查仍然有效。"""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("配置里的路径不能为空")
    path = Path(value)
    if not path.is_absolute():
        path = HOME / path
    return Path(os.path.normpath(path))


def relative(path):
    """给人看的路径：在包根里的写成相对路径，否则只写最后一段。"""
    path = Path(path)
    try:
        return path.relative_to(HOME).as_posix() or "."
    except ValueError:
        return "…/" + path.name


def data_root():
    """数据根：环境变量 EAQS_DB_DIR（须为绝对路径，由调用方检查）← 配置 paths.db。"""
    value = os.environ.get("EAQS_DB_DIR")
    if value is not None:
        return Path(value)
    root = resolve(setting("paths", "db"))
    if HOME.is_relative_to(root):
        raise ValueError("数据根不能是包根或它的上级目录")
    return root


def runtime(*parts):
    """运行目录（日志、导出、临时文件，可丢弃）下的路径。"""
    return resolve(setting("paths", "runtime")).joinpath(*parts)


def token_file():
    """tushare 令牌文件；配置的文件不存在时返回 None（不读内容）。"""
    value = setting("tushare", "token_file")
    if not value:
        return None
    path = resolve(value)
    return path if path.is_file() else None


def legacy_root():
    """旧原始库目录（全量下载时复用旧数据用）；默认不用，返回 None。"""
    value = setting("update", "legacy_root")
    return resolve(value) if value else None


def stop_gb():
    """磁盘停线（GB）：环境变量 EAQS_STOP_GB ← 配置 disk.stop_gb。
    环境变量给测试和 eaqs ci-local 用：它们只写临时目录，按 GitHub 上那台机器的设定用 1 GB（ops/testrun.py）。"""
    value = os.environ.get("EAQS_STOP_GB")
    if value is not None:
        try:
            value = float(value)
        except ValueError:
            raise ValueError("环境变量 EAQS_STOP_GB 应是正数（单位 GB）") from None
    else:
        value = setting("disk", "stop_gb")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 100000:
        raise ValueError("config 的 disk.stop_gb（或环境变量 EAQS_STOP_GB）应是正数（单位 GB）")
    return value


def stop_bytes():
    """数据根所在磁盘的停线：可用空间低于它就停止写入。1 GB 按 10^9 字节算（与原程序一致）。"""
    return int(stop_gb() * 1_000_000_000)


def max_span_days():
    """eaqs publish 允许的日期跨度（天，按交易日历和 A 股日线算）。"""
    value = setting("publish", "max_span_days")
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_SPAN_DAYS:
        raise ValueError(f"config 的 publish.max_span_days 应是 1～{MAX_SPAN_DAYS} 的整数（天）")
    return value
