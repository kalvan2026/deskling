# 常用命令。直接敲 make 会列出下面这些目标。
# Windows 上没有 make：把目标对应的命令照着敲一遍就行，或者用 WSL / Git Bash。

ifneq ($(wildcard .venv/bin/python),)
PYTHON := .venv/bin/python
else
PYTHON := python3
endif

export PYTHONPATH := src$(if $(PYTHONPATH),:$(PYTHONPATH),)

.PHONY: help dev run test test-fast lint format check secrets preview icons assets demo build clean trace

help:  ## 列出所有命令
	@echo "Deskling 的开发命令（Python: $(PYTHON)）"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

dev:  ## 建虚拟环境并装好开发依赖
	python3 -m venv .venv && .venv/bin/pip install --upgrade pip
	.venv/bin/pip install -r requirements-dev.txt
	.venv/bin/pip install -e . --no-deps
	@echo "装好了。./run.sh 启动，make test 跑测试。"

run:  ## 启动桌宠（源码运行）
	$(PYTHON) -m deskling

test:  ## 跑全部测试
	$(PYTHON) -m pytest

test-fast:  ## 只跑不依赖 Qt 的那部分测试，最快
	$(PYTHON) -m pytest tests/test_config.py tests/test_paths.py tests/test_events.py \
		tests/test_sim.py tests/test_companion_sim.py tests/test_festival_scene.py \
		tests/test_respond.py tests/test_signals.py tests/test_pomodoro.py \
		tests/test_memory.py tests/test_story.py tests/test_story_tools.py tests/test_state.py

lint:  ## 静态检查 + 敏感信息扫描 + 剧情校验（CI 的标准）
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
	$(PYTHON) scripts/check_secrets.py --all
	$(PYTHON) scripts/story_check.py

secrets:  ## 只跑敏感信息扫描（密钥/个人邮箱/本地路径）
	$(PYTHON) scripts/check_secrets.py --all

format:  ## 自动修掉能修的，并格式化
	$(PYTHON) -m ruff check . --fix
	$(PYTHON) -m ruff format .

check:  ## 环境诊断：配置、存档、叫声、平台后端
	$(PYTHON) -m deskling --check

preview:  ## 把全部动画帧渲染成对照图 build/preview.png
	$(PYTHON) -m deskling --preview build/preview.png
	@echo "对照图在 build/preview.png"

icons:  ## 重新生成应用图标（改了造型之后跑）
	$(PYTHON) scripts/make_icon.py

assets:  ## 重新生成 README 用的图：主图和动画对照图
	$(PYTHON) scripts/make_assets.py

demo:  ## 重新录 README 的演示 GIF（需要 ffmpeg）
	$(PYTHON) scripts/make_demo.py

build:  ## 打包当前平台的安装包到 dist/<版本>/
	$(PYTHON) scripts/build.py

trace:  ## 记录一份行为轨迹到 build/behavior-trace.json（重构行为逻辑前后各跑一次再比对）
	$(PYTHON) scripts/behavior_trace.py record build/behavior-trace.json

clean:  ## 清掉构建产物和缓存
	rm -rf build dist .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -not -path "./.venv/*" -prune -exec rm -rf {} +
