# 数据库看板（规范层版，演示）

照「贴源层 → 规范层 → 应用层」做的看板。这里是样例：每张表只放最近一小段，数据不再更新，完整的库不在这个仓库里。

| 哪一层 | 几张表 | 说明 |
|---|---|---|
| 贴源层 | 191 | 来源给什么存什么，一个字不改 |
| 规范层 | 225 | 照万得的表名、列名和单位整理；7 张已经做成正式程序，其余 218 张是试算 |
| 应用层 | 6 | 从规范层再算一步（量比、股息率、申万行业涨跌幅、龙虎榜净买入、机构席位、现在的 ST 名单） |

## 打开

- 网站：<https://8scolding8.github.io/EAQS-db/>
- 本机：Windows 双击 `启动看板.cmd`，Linux 运行 `./启动看板.sh`。有 Python 3.10 以上就行，不用装别的。

## 用代码取数

```python
import eaqs_norm as db          # 在 norm 文件夹里运行，要装 duckdb、pandas

df = db.get("AShareEODPrices", codes=["600519.SH"], start="20261201", end="20261229",
            fields=["TRADE_DT", "S_INFO_WINDCODE", "S_DQ_CLOSE"])
df = db.sql("SELECT TRADE_DT, count(*) AS n FROM AShareEODPrices WHERE TRADE_DT >= '20261201' GROUP BY 1 ORDER BY 1")
```

每个数、每张表的页面上都有现成代码可以复制。

数据来自 tushare，版权归来源方。本仓库没有附开源许可证：公开可见，不等于授权使用。
