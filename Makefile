.PHONY: install lint format test demo ask serve docker clean

install:
	pip install -e ".[dev]"

lint:
	ruff check .
	ruff format --check .

format:
	ruff format .
	ruff check --fix .

test:
	pytest --cov

# Synthetic end-to-end demo (report-only so the defect-laden run still produces a page)
demo:
	ojdq synth --out data/raw/activity.csv --ref-dir data/reference_demo
	ojdq run --input data/raw/activity.csv --ref-dir data/reference_demo --label "synthetic demo" --gate report-only

ask:
	ojdq ask "Which counties have incomplete monthly reports?"

serve:
	python -m http.server 8080 --directory site

docker:
	docker build -t ojdq .

clean:
	rm -rf out site data/raw .pytest_cache .ruff_cache .coverage coverage.xml
