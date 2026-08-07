"""NYTimes source starter for the Squirro Delivery Hiring Coding Challenge."""

import argparse
import logging
import os
from collections.abc import Mapping
from typing import Any

import requests
from dotenv import load_dotenv

log = logging.getLogger(__name__)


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
            flattened[parent_key] = {}
            return flattened

        for key, child in value.items():
            child_key = f"{parent_key}{separator}{key}" if parent_key else str(key)
            if isinstance(child, (Mapping, list)):
                nested = flatten_dict(child, child_key, separator)
                if nested:
                    flattened.update(nested)
                else:
                    # Preserve empty dictionaries and lists instead of
                    # silently dropping fields from the source document.
                    flattened[child_key] = child
            else:
                flattened[child_key] = child
        return flattened

    if isinstance(value, list):
        if not value and parent_key:
            flattened[parent_key] = []
            return flattened

        for index, child in enumerate(value):
            child_key = f"{parent_key}{separator}{index}" if parent_key else str(index)
            if isinstance(child, (Mapping, list)):
                nested = flatten_dict(child, child_key, separator)
                if nested:
                    flattened.update(nested)
                else:
                    flattened[child_key] = child
            else:
                flattened[child_key] = child
        return flattened

    if parent_key:
        flattened[parent_key] = value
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
            load_dotenv()
            env = os.environ

        self.api_key = env.get("NYTIMES_API_KEY", "").strip()
        self.app_id = env.get("NYTIMES_APP_ID", "").strip()
        self.api_secret = env.get("NYTIMES_API_SECRET", "").strip()
        self.query = env.get("NYTIMES_QUERY", "").strip()
        self.page_size = self._positive_int(env.get("NYTIMES_PAGE_SIZE"), 10)
        self.request_timeout = self._positive_int(
            env.get("NYTIMES_REQUEST_TIMEOUT"), 30
        )
        self.session: requests.Session | None = requests.Session()
        self._schema_fields: set[str] = set()
        self._connected = False

    @staticmethod
    def _positive_int(value: str | None, default: int) -> int:
        """Return a positive integer environment value or its default."""
        if not value:
            return default
        parsed = int(value)
        if parsed <= 0:
            raise ValueError("Configuration values must be positive integers")
        return parsed

    def connect(self, inc_column=None, max_inc_value=None):
        """Connect to the source."""
        if not self.api_key:
            raise ValueError("NYTIMES_API_KEY must be configured")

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
        return self.session.get(  # type: ignore[union-attr]
            self.API_URL,
            params=request_params,
            timeout=self.request_timeout,
        )

    def disconnect(self):
        """Disconnect from the source."""
        if self.session is not None:
            self.session.close()
            self.session = None
        self._connected = False

    def _prepare_document(self, document: Mapping[str, Any]) -> dict[str, Any]:
        """Flatten a document, ensure an identifier, and update the schema."""
        flattened = flatten_dict(document)
        document_id = (
            flattened.get("_id")
            or flattened.get("uri")
            or flattened.get("web_url")
        )
        if not document_id:
            raise ValueError("NYTimes document has no _id, uri, or web_url")

        # Article Search normally supplies _id. The fallback keeps the loader
        # usable for documents that only expose uri or web_url.
        flattened["_id"] = document_id
        self._schema_fields.update(flattened)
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

        batch = []

        # Article Search supports up to 100 pages. The API returns at most
        # ten documents per page, so only one API page is held in memory at a
        # time while output batches are yielded as soon as they are full.
        for page in range(100):
            response = self.request(page=page)
            response.raise_for_status()
            payload = response.json()

            try:
                api_response = payload["response"]
                documents = api_response["docs"]
            except (KeyError, TypeError) as exc:
                raise ValueError("NYTimes response is missing response.docs") from exc

            if not isinstance(documents, list):
                raise ValueError("NYTimes response.docs must be a list")

            for document in documents:
                if not isinstance(document, Mapping):
                    raise ValueError("NYTimes documents must be dictionaries")
                batch.append(self._prepare_document(document))
                if len(batch) == batch_size:
                    yield batch
                    batch = []

            if not documents:
                break

            metadata = api_response.get("meta", {})
            hits = metadata.get("hits") if isinstance(metadata, Mapping) else None
            offset = metadata.get("offset") if isinstance(metadata, Mapping) else None

            # Prefer the API's total-hit metadata. The shorter-page fallback
            # also makes the loader work with simple/mocked responses.
            if (
                isinstance(hits, int)
                and isinstance(offset, int)
                and offset + len(documents) >= hits
            ) or len(documents) < self.page_size:
                break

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
