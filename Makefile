CODE := src tests tools deploy/verify.py sway.py launcher.py
RUN := uv run --no-sync

.PHONY: install format lint test check smoke build launcher server
install:
	uv sync --locked --all-extras --python 3.12

format:
	$(RUN) ruff check --fix $(CODE)
	$(RUN) ruff format $(CODE) launcher.spec sway.spec

lint:
	uv lock --check
	$(RUN) ruff check $(CODE)
	$(RUN) ruff format --check $(CODE) launcher.spec sway.spec
	$(RUN) mypy src

test:
	$(RUN) pytest -q

check: lint test

smoke:
	$(RUN) python tools/smoke.py

build:
	$(RUN) pyinstaller --noconfirm --distpath artifacts/windows --workpath artifacts/pack sway.spec
	$(RUN) python tools/package.py

launcher:
	$(RUN) pyinstaller --noconfirm --distpath artifacts --workpath artifacts/pack launcher.spec
	$(RUN) python tools/package_launcher.py

server:
	docker build -f deploy/Dockerfile -t sway:local .
