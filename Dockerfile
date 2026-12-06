# Stage 1: install dev+test dependencies and run the full test suite. The
# runtime stage below depends on this stage's /tested.ok marker, which forces
# BuildKit to actually execute these tests on every build rather than pruning
# this stage as unreferenced -- a broken test suite fails the whole build.
FROM python:3.11-slim AS test
WORKDIR /app
COPY pyproject.toml requirements-dev.txt ./
COPY src/ ./src/
COPY tests/ ./tests/
COPY examples/ ./examples/
RUN pip install --no-cache-dir --no-build-isolation -r requirements-dev.txt -e . \
    && mypy src/ \
    && pytest tests/ -q --cov=bond_engine --cov-report=term-missing \
    && touch /tested.ok

# Stage 2: a clean install with only the pinned web runtime dependencies
# (fastapi/uvicorn) -- pytest/hypothesis/mypy from the test stage are never
# copied in. The pricing/scheduling/yield/analytics core remains stdlib-only;
# these two packages exist solely for the web UI's presentation layer.
FROM python:3.11-slim AS runtime
WORKDIR /app
COPY --from=test /tested.ok /tested.ok
COPY pyproject.toml requirements.txt ./
COPY src/ ./src/
COPY examples/ ./examples/
RUN pip install --no-cache-dir --no-build-isolation -r requirements.txt -e .

EXPOSE 8000
CMD ["uvicorn", "bond_engine.api.web:app", "--host", "0.0.0.0", "--port", "8000"]
