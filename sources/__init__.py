"""EAQS-db 的来源：tushare 为准，可替换，不可混用（第二版计划第三节）。

- registry.toml：来源登记表。tushare 的 190 张表不在这里写，在用来源固定是 tushare；
  其他来源的数据集写成「来源.名称」，每个只有一个在用来源。这里只放公开的数据集。
- 数据根里的 registry.local.toml：本机登记表，写法相同，放可见范围为 internal、restricted 的数据集
  （如用户给的文件）。跟着数据走，不进代码仓库；程序按数据根把两份合并后核对。
- base.py：读登记表和闸门（自检、测试、每次 update、backfill、ingest、failover 开头都核对）。
- tushare/permissions.csv：12-15 权限总表的实测结论（接口名、中文名、结论、实测时间），闸门按它判断 tushare 能不能取。
- localfile/：文件型来源，按登记把原文件（parquet、csv、xlsx）整理成入库约定的表。
"""
from .base import (ACTIVE_ROLES, LOCAL, MAIN, STANDBY, SUBSTITUTE, UPLOAD, Registry, RegistryError, available,
                   check, contracts, dataset_id, load, permissions, spec_hash, split)

__all__ = ["ACTIVE_ROLES", "LOCAL", "MAIN", "STANDBY", "SUBSTITUTE", "UPLOAD", "Registry", "RegistryError",
           "available", "check", "contracts", "dataset_id", "load", "permissions", "spec_hash", "split"]
