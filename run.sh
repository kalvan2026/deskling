#!/bin/sh
# 开发时启动桌宠：直接跑源码，不需要先安装包。
#
#   ./run.sh                      启动
#   ./run.sh --preview            渲染全部动画帧到 build/preview.png
#   ./run.sh --check              环境诊断
#   DESKLING_HOME=/tmp/x ./run.sh   用别的主目录启动（和正式版并存）
#
# Python 解释器按这个顺序找：环境变量 PYTHON、.venv、系统 python3。
set -eu
cd "$(dirname "$0")"

if [ -n "${PYTHON:-}" ]; then
    PY="$PYTHON"
elif [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
else
    PY=python3
fi

if ! "$PY" -c "import PySide6" 2>/dev/null; then
    echo "还没装依赖。先建虚拟环境并安装：" >&2
    echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi

PYTHONPATH=src${PYTHONPATH:+:$PYTHONPATH} exec "$PY" -m deskling "$@"
