.PHONY: run

# Single-command build+run: builds the image (which runs mypy + the full
# test suite as a build step -- a broken test suite fails the build) then
# starts the web UI on http://localhost:8000.
run:
	docker build -t bond-engine . && docker run --rm -p 8000:8000 bond-engine
