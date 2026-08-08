"""Command-line entry point for querying the NYTimes Article Search API."""

import argparse
import json
import re
import time
from datetime import datetime
from pathlib import Path

from nytimes_source import NYTimesSource


def positive_int(value: str) -> int:
    """Parse a positive integer for argparse."""
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch and flatten NYTimes Article Search results."
    )
    parser.add_argument(
        "--query",
        help="Search query. Defaults to NYTIMES_QUERY from .env.",
    )
    parser.add_argument(
        "--batch-size",
        type=positive_int,
        help="Number of records per output batch. Defaults to 10.",
    )
    parser.add_argument(
        "--max-batches",
        type=positive_int,
        default=1,
        help="Maximum batches to fetch; defaults to 1 to limit API usage.",
    )
    parser.add_argument(
        "--api-key",
        help="Optional API-key override. Prefer NYTIMES_API_KEY in .env.",
    )
    parser.add_argument(
        "--output",
        help="Output JSON file. Defaults to output/<query>_<timestamp>.json.",
    )
    return parser


def default_output_path(query: str) -> Path:
    """Build a timestamped output path from the search query."""
    safe_query = re.sub(r"[^A-Za-z0-9]+", "_", query).strip("_") or "nytimes"
    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
    return Path("output") / f"{timestamp}_{safe_query}.json"


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    output_path = Path(args.output) if args.output else None
    results = []
    error = None
    source = None
    started_at = time.perf_counter()

    try:
        source = NYTimesSource()
        if args.query is not None:
            source.query = args.query
        if args.api_key:
            source.api_key = args.api_key

        if output_path is None:
            output_path = default_output_path(source.query)

        batch_size = args.batch_size or source.batch_size
        for batch_number, batch in enumerate(
            source.getDataBatch(batch_size), start=1
        ):
            results.extend(batch)

            if batch_number >= args.max_batches:
                break
    except Exception as exc:
        # Print only the exception type so an HTTP error cannot expose the
        # API key through a request URL.
        error = type(exc).__name__
    finally:
        if source is not None:
            source.disconnect()

    if error is None:
        if output_path is None:
            output_path = default_output_path(args.query or "nytimes")
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                json.dumps(results, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            error = type(exc).__name__

    elapsed_seconds = time.perf_counter() - started_at
    print(f"Articles retrieved: {len(results)}")
    print(f"Elapsed time: {elapsed_seconds:.2f} seconds")
    print(f"Output file: {output_path or 'not created'}")
    print(f"Errors: {error or 'none'}")

    return 1 if error else 0


if __name__ == "__main__":
    raise SystemExit(main())
