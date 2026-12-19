.PHONY: demo

# Needs the API and worker running and DEMO_EMAIL / DEMO_PASSWORD set.
# Pass ARGS=--yes to skip the cost confirmation.
demo:
	python scripts/demo.py $(ARGS)
