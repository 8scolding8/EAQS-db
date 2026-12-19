"""最后一行约定（给接手的 agent 看；eaqs 的准备、自检类命令都遵守）：

  EAQS OK …                      成功，做下一步
  EAQS NEXT: <一条命令>          原样执行这条命令，再重做当前步骤
  EAQS HUMAN: <故障码> <一句话>  把这一行原样发给负责人，然后停下
"""
import os

OK, NEXT, HUMAN = 0, 3, 4  # 退出码


def launcher():
    return "eaqs.cmd" if os.name == "nt" else "./eaqs"


def line(level, text):
    print(f"  [{level}] {text}", flush=True)


def ok(message):
    print(f"EAQS OK {message}", flush=True)
    return OK


def next_step(command):
    print(f"EAQS NEXT: {launcher()} {command}", flush=True)
    return NEXT


def human(code, message):
    print(f"EAQS HUMAN: {code} {message}", flush=True)
    return HUMAN
