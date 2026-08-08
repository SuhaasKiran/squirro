"""NYTimes source starter for the Squirro Delivery Hiring Coding Challenge."""

import argparse
import logging
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

log = logging.getLogger(__name__)


class NYTimesSourceError(RuntimeError):
    """Raised when the NYTimes source cannot retrieve or process data."""


def _add_flattened_value(flattened: dict[str, Any], key: str, value: Any) -> None:
    """Add a flattened value without silently overwriting another field."""
    if key in flattened:
        raise ValueError(f"Flattening key collision: {key}")
    flattened[key] = value


def flatten_dict(value: Any, parent_key: str = "", separator: str = ".") -> dict[str, Any]:
    """Flatten nested dictionaries and lists into one dictionary.

    Dictionary keys are joined with ``separator``. List items use their
    numeric index, so every value remains addressable and no third-party
    flattening package is needed.

    Examples:
        ``{"headline": {"main": "News"}}`` becomes
        ``{"headline.main": "News"}``.
        ``{"keywords": [{"value": "AI"}]}`` becomes
        ``{"keywords.0.value": "AI"}``.
    """
    flattened: dict[str, Any] = {}

    if isinstance(value, Mapping):
        if not value and parent_key:
            _add_flattened_value(flattened, parent_key, {})
            return flattened

        for key, child in value.items():
            child_key = f"{parent_key}{separator}{key}" if parent_key else str(key)
            if isinstance(child, (Mapping, list)):
                nested = flatten_dict(child, child_key, separator)
                for nested_key, nested_value in nested.items():
                    _add_flattened_value(flattened, nested_key, nested_value)
            else:
                _add_flattened_value(flattened, child_key, child)
        return flattened

    if isinstance(value, list):
        if not value and parent_key:
            _add_flattened_value(flattened, parent_key, [])
            return flattened

        for index, child in enumerate(value):
            child_key = f"{parent_key}{separator}{index}" if parent_key else str(index)
            if isinstance(child, (Mapping, list)):
                nested = flatten_dict(child, child_key, separator)
                for nested_key, nested_value in nested.items():
                    _add_flattened_value(flattened, nested_key, nested_value)
            else:
                _add_flattened_value(flattened, child_key, child)
        return flattened

    if parent_key:
        _add_flattened_value(flattened, parent_key, value)
    return flattened


class NYTimesSource(object):
    """A data loader plugin for the NY Times API."""

    API_URL = "https://api.nytimes.com/svc/search/v2/articlesearch.json"

    def __init__(self, env: Mapping[str, str] | None = None):
        """Load configuration and prepare a reusable HTTP session.

        ``env`` is optional and exists primarily to make configuration easy
        to test without changing the process environment. In normal use,
        values are read from the environment and the local ``.env`` file.
        """
        if env is None:
            load_dotenv(Path(__file__).resolve().with_name(".env"))
            env = os.environ

        self.api_key = env.get("NYTIMES_API_KEY", "").strip()
        self.app_id = env.get("NYTIMES_APP_ID", "").strip()
        self.api_secret = env.get("NYTIMES_API_SECRET", "").strip()
        self.query = env.get("NYTIMES_QUERY", "").strip()
        self.batch_size = self._positive_int(env.get("NYTIMES_BATCH_SIZE"), 10)
        self.request_timeout = self._positive_int(
            env.get("NYTIMES_REQUEST_TIMEOUT"), 30
        )
        self.max_pages = self._required_positive_int(
            env.get("NYTIMES_MAX_PAGES"), "NYTIMES_MAX_PAGES"
        )
        self.max_retries = self._required_non_negative_int(
            env.get("NYTIMES_MAX_RETRIES"), "NYTIMES_MAX_RETRIES"
        )
        self.retry_backoff = self._required_non_negative_float(
            env.get("NYTIMES_RETRY_BACKOFF"), "NYTIMES_RETRY_BACKOFF"
        )
        self.session: requests.Session | None = requests.Session()
        self._schema_fields: set[str] = set()
        self._connected = False

    @staticmethod
    def _positive_int(value: str | None, default: int) -> int:
        """Return a positive integer environment value or its default."""
        if not value:
            return default
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Configuration values must be positive integers") from exc
        if parsed <= 0:
            raise ValueError("Configuration values must be positive integers")
        return parsed

    @classmethod
    def _required_positive_int(cls, value: str | None, name: str) -> int:
        """Return a required positive integer environment value."""
        if not value:
            raise ValueError(f"{name} must be configured")
        return cls._positive_int(value, 0)

    @staticmethod
    def _required_non_negative_int(value: str | None, name: str) -> int:
        if not value:
            raise ValueError(f"{name} must be configured")
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a non-negative integer") from exc
        if parsed < 0:
            raise ValueError(f"{name} must be a non-negative integer")
        return parsed

    @staticmethod
    def _required_non_negative_float(value: str | None, name: str) -> float:
        if not value:
            raise ValueError(f"{name} must be configured")
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a non-negative number") from exc
        if parsed < 0:
            raise ValueError(f"{name} must be a non-negative number")
        return parsed

    def connect(self, inc_column=None, max_inc_value=None):
        """Connect to the source."""
        if not self.api_key:
            raise ValueError("NYTIMES_API_KEY must be configured")
        if not self.query:
            raise ValueError("NYTIMES_QUERY must be configured")

        if self.session is None:
            self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": "squirro-nytimes-challenge/1.0",
            }
        )
        self._connected = True
        log.debug("Incremental Column: %r", inc_column)
        log.debug("Incremental Last Value: %r", max_inc_value)

    def request(self, **params):
        """Make one authenticated Article Search request.

        Pagination and response processing belong in ``getDataBatch``. This
        small helper centralizes authentication, the configured query, and
        timeout handling while reusing the same session.
        """
        self.connect()
        request_params = {"api-key": self.api_key}
        if self.query:
            request_params["q"] = self.query
        request_params.update(params)

        for retry_number in range(self.max_retries + 1):
            try:
                response = self.session.get(  # type: ignore[union-attr]
                    self.API_URL,
                    params=request_params,
                    timeout=self.request_timeout,
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                if retry_number >= self.max_retries:
                    raise NYTimesSourceError("NYTimes API request failed") from exc
                time.sleep(self.retry_backoff * (2**retry_number))
                continue
            except requests.RequestException as exc:
                raise NYTimesSourceError("NYTimes API request failed") from exc

            status_code = getattr(response, "status_code", None)
            if status_code == 429 or (
                isinstance(status_code, int) and 500 <= status_code < 600
            ):
                if retry_number >= self.max_retries:
                    raise NYTimesSourceError(
                        "NYTimes API request failed after configured retries"
                    )
                time.sleep(self.retry_backoff * (2**retry_number))
                continue

            return response

    def disconnect(self):
        """Disconnect from the source."""
        if self.session is not None:
            try:
                self.session.close()
            except Exception as exc:  # pragma: no cover - unusual requests failure
                log.warning("Could not close NYTimes HTTP session: %s", type(exc).__name__)
            self.session = None
        self._connected = False

    def _prepare_document(self, document: Mapping[str, Any]) -> dict[str, Any]:
        """Flatten a document, ensure an identifier, and update the schema."""
        try:
            flattened = flatten_dict(document)
        except (TypeError, ValueError, RecursionError) as exc:
            raise NYTimesSourceError("Could not flatten NYTimes document") from exc
        document_id = (
            flattened.get("_id")
            or flattened.get("uri")
            or flattened.get("web_url")
        )
        if not document_id:
            raise NYTimesSourceError(
                "NYTimes document has no _id, uri, or web_url"
            )

        # Article Search normally supplies _id. The fallback keeps the loader
        # usable for documents that only expose uri or web_url.
        flattened["_id"] = document_id
        return flattened

    def getDataBatch(self, batch_size):
        """
        Generator - get data from the source in batches.

        :returns: One list for each batch. Each list contains dictionaries
            with the defined rows.
        """
        if not isinstance(batch_size, int) or isinstance(batch_size, bool):
            raise ValueError("batch_size must be a positive integer")
        if batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")

        self._schema_fields.clear()
        seen_ids = set()
        batch = []

        # Only one API page is held in memory at a time while output batches
        # are yielded as soon as they are full.
        for page in range(self.max_pages):
            try:
                response = self.request(page=page)
                response.raise_for_status()
            except NYTimesSourceError:
                raise
            except requests.RequestException as exc:
                raise NYTimesSourceError(
                    f"NYTimes API request failed on page {page}"
                ) from exc
            except (AttributeError, TypeError) as exc:
                raise NYTimesSourceError(
                    f"NYTimes response could not be read on page {page}"
                ) from exc

            try:
                payload = response.json()
            except (AttributeError, TypeError, ValueError) as exc:
                raise NYTimesSourceError(
                    f"NYTimes response was not valid JSON on page {page}"
                ) from exc

            if not isinstance(payload, Mapping):
                raise NYTimesSourceError(
                    f"NYTimes response was not an object on page {page}"
                )

            api_response = payload.get("response")
            if not isinstance(api_response, Mapping):
                raise NYTimesSourceError(
                    f"NYTimes response is missing response.docs on page {page}"
                )

            documents = api_response.get("docs")

            if not isinstance(documents, list):
                raise NYTimesSourceError(
                    f"NYTimes response.docs must be a list on page {page}"
                )

            for document in documents:
                if not isinstance(document, Mapping):
                    raise NYTimesSourceError(
                        f"NYTimes document must be an object on page {page}"
                    )
                prepared_document = self._prepare_document(document)
                document_id = prepared_document["_id"]
                if document_id in seen_ids:
                    log.debug("Skipping duplicate NYTimes document: %s", document_id)
                    continue

                seen_ids.add(document_id)
                self._schema_fields.update(prepared_document)
                batch.append(prepared_document)
                if len(batch) == batch_size:
                    yield batch
                    batch = []

            if not documents:
                break

            metadata = api_response.get("meta")
            hits = metadata.get("hits") if isinstance(metadata, Mapping) else None
            offset = metadata.get("offset") if isinstance(metadata, Mapping) else None

            # Use the API's result metadata when it is valid. A short page is
            # not sufficient evidence that loading is complete because the
            # configured output/page-size value may not match the API page
            # size. If metadata is missing, continue until an empty page or
            # the 100-page safety limit is reached.
            metadata_is_valid = (
                type(hits) is int
                and type(offset) is int
                and hits >= 0
                and offset >= 0
            )
            if metadata_is_valid and offset + len(documents) >= hits:
                break
            if not metadata_is_valid:
                log.warning(
                    "NYTimes pagination metadata missing or invalid on page %s; "
                    "continuing until an empty page or configured maximum",
                    page,
                )
        else:
            if (
                type(hits) is int
                and type(offset) is int
                and hits >= 0
                and offset >= 0
                and offset + len(documents) < hits
            ):
                raise NYTimesSourceError(
                    "NYTimes result set exceeds the configured maximum page limit "
                    f"({self.max_pages})"
                )
            raise NYTimesSourceError(
                "NYTimes pagination reached the configured maximum page limit "
                f"({self.max_pages}) before completion could be confirmed"
            )

        if batch:
            yield batch

    def getSchema(self):
        """
        Return the fields observed in the flattened documents.

        :returns: A sorted list of flattened field names. It is empty before
            any documents have been processed.
        """
        return sorted(self._schema_fields)


if __name__ == "__main__":
    source = NYTimesSource()

    # This looks like an argparse dependency, but Namespace is just a simple
    # way to create an object holding attributes.
    source.args = argparse.Namespace(
        api_key=source.api_key,
        query=source.query,
    )

    for idx, batch in enumerate(source.getDataBatch(10)):
        print(f"{idx} Batch of {len(batch)} items")
        for item in batch:
            print(f"   - {item['_id']} - {item['headline.main']}")
