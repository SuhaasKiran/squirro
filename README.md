# Challenge A — NYTimes Article Search Loader

This project implements the Squirro Delivery Coding Challenge A. It retrieves
articles from the New York Times Article Search API and returns flattened
Python dictionaries in incremental batches.

## Clone

```bash
git clone https://github.com/SuhaasKiran/squirro.git
cd squirro
```

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` if needed and configure:

```env
NYTIMES_API_KEY=your_api_key
NYTIMES_QUERY=Silicon Valley
NYTIMES_MAX_PAGES=100
```

Optional settings include `NYTIMES_BATCH_SIZE`, `NYTIMES_REQUEST_TIMEOUT`,
`NYTIMES_MAX_RETRIES`, and `NYTIMES_RETRY_BACKOFF`. Real credentials must not
be committed.

## Run

Run the loader with the query from `.env`. Without `--output`, the result is
saved under `output/` using the query and a timestamp in the filename:

```bash
python main.py
```

Override the query, limit the number of output batches, and choose an output
file explicitly:

```bash
python main.py \
  --query "Silicon Valley" \
  --batch-size 10 \
  --max-batches 1 \
  --output output/nytimes_results.json
```

Results are saved as a JSON array. The console prints only process metadata:
article count, elapsed time, output path, and error status.

`max-batches` limits output batches; it is not an API page limit.
`NYTIMES_MAX_PAGES` limits the number of API pages the loader may request.

## Implementation notes

- Uses a reusable `requests.Session` with a configurable timeout.
- Retries connection errors, timeouts, HTTP 429, and HTTP 5xx responses using
  the configured retry count and backoff.
- Fetches pages incrementally using the API's `hits` and `offset` metadata.
- Uses an environment-configured maximum page limit and raises an error rather
  than silently returning incomplete results.
- Recursively flattens nested dictionaries and lists using dot-separated keys,
  for example `headline.main` and `keywords.0.value`.
- Detects flattened-key collisions instead of overwriting data.
- Ensures every record has `_id`, using `uri` or `web_url` as fallbacks.
- Skips duplicate document IDs within a load.
- `getSchema()` returns the sorted fields observed in the current load and is
  reset when a new load starts.
- Handles missing configuration, network and HTTP failures, invalid JSON,
  malformed responses, empty results, and invalid documents.

## Tests

Run the mocked test suite with:

```bash
python -m unittest discover -s tests -v
```

The tests do not require network access or a real API key. They cover
flattening, pagination, batching, schemas, duplicate IDs, configuration,
empty results, malformed responses, and error handling.

The supplied `squirro_toolbox` wheel is intended for Challenge C and is not
required for this Challenge A implementation.

## Transparency

ChatGPT was used as a helper during development. The implementation,
assumptions, tests, and API behavior were reviewed and verified locally,
including a live API smoke test.
