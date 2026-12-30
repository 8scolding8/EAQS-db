"""tushare 主源。取数、入库仍由 eaqs_db 的采集程序做（合同 eaqs_db/contracts.json）；
这里只放 12-15 权限总表的实测结论 permissions.csv（四列：接口名、中文名、结论、实测时间 UTC），
登记闸门按它判断「tushare 能不能取」。结论为「能取」或「能调通，0 行」的共 249 个接口。"""
from ..base import PERMISSIONS, available, permissions

__all__ = ["PERMISSIONS", "available", "permissions"]
