#!/bin/sh
# 在本机打开看板；Ctrl+C 停。要 Python 3.10 以上，不用装别的。
exec "${EAQS_PYTHON:-python3}" -B "$(dirname "$0")/board.py" "$@"
