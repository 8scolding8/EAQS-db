"""数据集编号和落盘位置（第二版计划 3.1、3.4；S2）。

- 编号：tushare 的表沿用接口名（daily）；其他来源一律写成「来源.名称」（eastmoney.cn_bond_10y、user.demo_index）。
- 在用数据：raw/<来源>/<名称>/<名称>[_YYYY].parquet。tushare 目录里只有 tushare 的行。
- 备用源：standby/<来源>/<名称>/…（平时不对外读，只在批准的换源期间顶上）。
- 原文件留档：files/<来源>/<名称>/<原文件名>（文件型来源）。
- 每行的 _src 是「来源/名称」，tushare 为「tushare/接口名」（与原来一致）。
"""
from sources.base import dataset_id, split

RAW, STANDBY, FILES = "raw", "standby", "files"


def src_tag(dataset):
    source, name = split(dataset)
    return f"{source}/{name}"


def folder(root, dataset, standby=False):
    source, name = split(dataset)
    return root / (STANDBY if standby else RAW) / source / name


def archive(root, dataset):
    source, name = split(dataset)
    return root / FILES / source / name


def data_files(root):
    """数据根里所有数据文件：[(路径, 数据集编号, 是否备用源)]，按路径排序。
    只认三层目录 raw|standby/<来源>/<名称>/*.parquet；目录名不合规的也列出来（编号记 None），交给纯度校验报错。"""
    out = []
    for area in (RAW, STANDBY):
        for f in sorted((root / area).glob("*/*/*.parquet")):
            source, name = f.parent.parent.name, f.parent.name
            try:
                ident = dataset_id(source, name)
                if split(ident) != (source, name):
                    ident = None
            except ValueError:
                ident = None
            out.append((f, ident, area == STANDBY))
    return out


def stray_files(root):
    """不在三层目录结构里的 parquet（例如直接放在 raw/ 或 raw/<来源>/ 下的），纯度校验算作不合规。"""
    out = []
    for area in (RAW, STANDBY):
        base = root / area
        for f in sorted(base.rglob("*.parquet")):
            if len(f.relative_to(base).parts) != 3:
                out.append(f)
    return out
