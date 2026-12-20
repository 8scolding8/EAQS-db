# 环境

- 系统：Ubuntu（任务书定的）或 Windows。定时器只在 Linux 上由 `./eaqs timers install` 装；Windows 上由人在任务计划程序里装。
- Python 3.13。依赖的确切版本在 `requirements.lock`，由 `./eaqs setup` 准备。
- 网络：每日更新只连 tushare 的接口地址 `https://api.tushare.pro`；装依赖时连 Python 包索引。看板网页不连任何外部地址。
- 磁盘：数据根所在磁盘的可用空间低于停线（默认 20 GB）就停止写入，报 E310。
- 令牌：在 `secrets/tushare_token.txt` 或环境变量 `TUSHARE_TOKEN` 里。你不要读、不要显示、不要发出去；`./eaqs doctor` 只说在不在、能不能用。
- 时间：程序自己按北京时间算，不看机器的时区设置。

完整的环境清单在包里的 `docs/ENVIRONMENT.md`。
