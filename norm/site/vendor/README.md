# site/vendor：看板网页用到的第三方代码

除朱雀仿宋做了子集外，都是原样拷贝，没有改动；网页只从这里加载，不连任何外部地址。更新版本时整目录替换，并改这张表。

| 目录 | 内容 | 版本 | 许可 | 来源 |
|---|---|---|---|---|
| `hyparquet/` | 浏览器读 Parquet 的库（纯 JavaScript，无依赖，支持 HTTP 分段读）。拷的是 npm 包里 `src/` 下的全部 `.js`，只去掉了 `node.js`（它读本地文件，网页用不到）和类型声明 | 1.35.2 | MIT（`hyparquet/LICENSE`） | npm 包 hyparquet |
| `fzstd/` | zstd 解压（数据文件都用 zstd 压缩）。拷的是 npm 包里的 `esm/index.mjs` | 0.1.1 | MIT（`fzstd/LICENSE`） | npm 包 fzstd |
| `echarts/` | 图表库（折线、K 线、缩放） | 5.6.0 | Apache-2.0（`echarts/LICENSE`），版权归 The Apache Software Foundation | 项目里已有的本地副本（择时看板用的同一份） |
| `fonts/barlow-…` | 数字和西文字体 Barlow Semi Condensed（拉丁子集，400、500、600） | 5.3.1 | SIL OFL 1.1（`fonts/LICENSE-barlow.txt`） | npm 包 @fontsource/barlow-semi-condensed |
| `fonts/zhuque-…` | 朱雀仿宋，只用在搜索框的「找一个数」、空状态的大字和「接到 AI」的步骤数字，只留用得到的字（清单在 `fonts/zhuque-chars.txt`，用 `tools/title_font.py` 重做）。正文中文用系统字体 | 0.212（预览测试版） | SIL OFL 1.1，没有保留字体名（`fonts/LICENSE-zhuque.txt`） | github.com/TrionesType/zhuque 的发布包 |

hyparquet 的官方配套包 hyparquet-compressors 用的是裸包名导入（`import 'fzstd'`），网页里不能直接用，
所以没有拷它，而是照它的写法在 `../js/eaqs-data.js` 里把 ZSTD 接到 fzstd 上：`ZSTD: input => decompress(input)`。
数据文件只用 zstd 压缩（S4 摸底：224 个 Parquet 全部是 ZSTD），用不到 snappy、gzip、brotli、lz4。
