# Challenge A — NYTimes data loader

This repository contains the implementation for the Squirro Delivery Coding
Challenge A. `nytimes_source.py` now loads the configured environment values,
creates a reusable HTTP session, provides an authenticated Article Search
request helper, recursively flattens nested dictionaries and lists, and
fetches paginated results in incremental output batches.

## Setup

Use Python 3.11 or newer, create a virtual environment, and install the
dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` if needed, then set `NYTIMES_API_KEY` to an API
key from the New York Times Developer Portal and set `NYTIMES_MAX_PAGES` to
the maximum number of pages you want to request. The other values are starter
defaults and may be changed as the implementation develops. Article Search
uses the API key; the app ID and API secret are retained as template fields
but are not needed by this endpoint. Real credentials must not be committed.

The source module can be run directly with:

```bash
python nytimes_source.py
```

For a user-friendly command-line interface, use `main.py` as described below.

## Query real NYTimes results

Use `main.py` to call the Article Search API. It reads the API key and default
query from `.env`:

```bash
python main.py --query "Silicon Valley" --max-batches 1
```

Results are saved as a JSON array. To choose the output file:

```bash
python main.py \
  --query "Silicon Valley" \
  --batch-size 5 \
  --max-batches 1 \
  --output output/nytimes_results.json
```

`--max-batches` defaults to `1` to limit API usage. Use a larger value to
fetch more pages/batches. The program prints only metadata: article count,
elapsed time, output path, and error status. The API key and article contents
are never printed.

Set `NYTIMES_MAX_PAGES` in `.env` to configure the maximum number of API pages
the loader may request. There is no hard-coded page limit. If the limit is
reached before `hits` and `offset` confirm completion, the loader raises an
error instead of silently returning partial results.

Run the unit tests with:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

## Implementation plan

1. ~~Confirm the Article Search API contract and configure the API key, query,
   request timeout, and optional date filters from environment variables.~~
2. ~~Implement `connect` and `disconnect` with a reusable HTTP session and
   clear configuration/error logging.~~
3. ~~Add a small, local recursive flattening function. Nested dictionaries use
   dot-separated keys such as `headline.main`; list values use indexed keys so
   no retrieved document fields are lost.~~
4. ~~Implement `getDataBatch(batch_size)` as a generator that requests Article
   Search pages incrementally, flattens every document, preserves `_id`, and
   yields lists of at most `batch_size` records. Stop when the API returns no
   more documents and handle the API's pagination limits explicitly.~~
5. ~~Implement a dynamic `getSchema` based on the flattened fields observed by
   the source, documenting the schema behavior for an empty result set.~~
6. ~~Add tests using mocked HTTP responses for flattening, pagination, batching,
   dynamic schemas, malformed responses, HTTP failures, and an empty result.~~
7. ~~Run the tests and a small live smoke test with a valid API key, then update
   this README with assumptions, usage, and verification results.~~

## Verification

- Mocked unit tests: 42 passing, including the dedicated error-handling suite
  in `tests/test_nytimes_error_handling.py`.
- Live CLI smoke test: 10 records saved as valid JSON; stdout contained only
  article count, elapsed time, output path, and error status.

## Error handling

Configuration and argument errors fail with a clear `ValueError`. Network,
HTTP, invalid-JSON, malformed-response, and invalid-document failures are
wrapped in `NYTimesSourceError` with page context where applicable. Error
messages do not include API keys or response bodies. Empty API results are
handled as a successful run with zero records.

## Provided wheel

`resources/squirro_toolbox-3.15.5-py3-none-any (1) (1).whl` is the
`squirro.toolbox` Python package supplied for the later GenAI/custom-tool
exercise (Challenge C). It contains Squirro internal helpers and a long list
of dependencies; it is not required for the NYTimes Article Search loader in
Challenge A, so it is intentionally not included in `requirements.txt`.

## Assumptions to document in the final submission

- The NYTimes API key is supplied through the environment and is never stored
  in source code.
- `NYTIMES_QUERY` must be non-empty, and `.env` is loaded relative to the
  source module rather than the current working directory.
- Article Search results are read from the API's `response.docs` collection.
- Each record preserves all flattened fields and has `_id`; if the API record
  lacks `_id`, `uri` or `web_url` is used as a stable fallback.
- Flattening collisions are treated as errors instead of silently overwriting
  one source field with another.
- `getSchema()` returns the sorted union of flattened fields observed so far;
  it resets when a new `getDataBatch()` load starts and returns an empty list
  before any documents are processed.
- Flattening is deterministic, uses dot-separated paths, and includes nested
  dictionary and list elements without a third-party flattening package.
- The loader is incremental at the API-page and output-batch level; it does
  not load all available articles before yielding the first batch.
- Pagination uses valid API `meta.hits` and `meta.offset` values to determine
  completion. Missing metadata falls back to an empty-page check and the
  configured `NYTIMES_MAX_PAGES` safety limit; it does not rely on
  `NYTIMES_PAGE_SIZE`.
