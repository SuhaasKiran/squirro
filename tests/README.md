# Test suite

The tests use Python's standard-library `unittest` framework. API calls are
mocked, so the test suite does not require a NYTimes API key, network access,
or a populated `.env` file.

## Run all tests

From the project root:

```bash
source .venv/bin/activate
python -m unittest discover -s tests -v
```

The suite currently contains tests for:

- Flattening nested dictionaries and lists.
- API pagination and incremental batching.
- Document field preservation, `_id` fallback, and dynamic schemas.
- Configuration and reusable HTTP session behavior.
- Empty results and malformed responses.
- Network, HTTP, invalid JSON, invalid document, and missing-ID errors.
- CLI JSON output and metadata-only console output.

## Run individual test files

```bash
python -m unittest tests/test_nytimes_source.py -v
python -m unittest tests/test_nytimes_error_handling.py -v
python -m unittest tests/test_main.py -v
```

Live API smoke tests are intentionally separate from this suite. Run the CLI
with a configured `.env` when you want to verify the real NYTimes API:

```bash
python main.py --query "Silicon Valley" --max-batches 1
```
