import unittest
import os
from pathlib import Path
from unittest.mock import Mock
from unittest.mock import patch

import requests
import nytimes_source

from nytimes_source import NYTimesSource, NYTimesSourceError


class NYTimesErrorHandlingTests(unittest.TestCase):
    ENV = {
        "NYTIMES_API_KEY": "test-key",
        "NYTIMES_QUERY": "test query",
        "NYTIMES_PAGE_SIZE": "10",
        "NYTIMES_REQUEST_TIMEOUT": "15",
        "NYTIMES_MAX_PAGES": "100",
    }

    def test_missing_api_key_is_rejected(self):
        source = NYTimesSource(env={"NYTIMES_MAX_PAGES": "100"})

        with self.assertRaisesRegex(ValueError, "NYTIMES_API_KEY"):
            source.connect()

    def test_blank_query_is_rejected(self):
        source = NYTimesSource(env={**self.ENV, "NYTIMES_QUERY": "  "})

        with self.assertRaisesRegex(ValueError, "NYTIMES_QUERY"):
            source.connect()

    def test_env_file_path_is_relative_to_source_module(self):
        with patch("nytimes_source.load_dotenv") as load_dotenv:
            with patch.dict(os.environ, self.ENV, clear=False):
                NYTimesSource()

        load_dotenv.assert_called_once_with(
            Path(nytimes_source.__file__).resolve().with_name(".env")
        )

    def test_invalid_numeric_configuration_is_rejected(self):
        with self.assertRaises(ValueError):
            NYTimesSource(env={**self.ENV, "NYTIMES_PAGE_SIZE": "not-a-number"})

    def test_network_error_is_wrapped_without_exposing_credentials(self):
        source = NYTimesSource(env=self.ENV)
        source.session = Mock()
        source.session.get.side_effect = requests.ConnectionError("connection failed")

        with self.assertRaises(NYTimesSourceError) as context:
            source.request()

        self.assertEqual(str(context.exception), "NYTimes API request failed")
        self.assertNotIn(self.ENV["NYTIMES_API_KEY"], str(context.exception))

    def test_http_error_is_wrapped_with_page_context(self):
        source = NYTimesSource(env=self.ENV)
        response = self._response([])
        response.raise_for_status.side_effect = requests.HTTPError("429")
        source.request = Mock(return_value=response)

        with self.assertRaisesRegex(NYTimesSourceError, "page 0"):
            list(source.getDataBatch(2))

    def test_invalid_json_is_wrapped_with_page_context(self):
        source = NYTimesSource(env=self.ENV)
        response = self._response([])
        response.json.side_effect = ValueError("not json")
        source.request = Mock(return_value=response)

        with self.assertRaisesRegex(NYTimesSourceError, "valid JSON.*page 0"):
            list(source.getDataBatch(2))

    def test_non_object_json_is_rejected(self):
        source = NYTimesSource(env=self.ENV)
        response = self._response([])
        response.json.return_value = []
        source.request = Mock(return_value=response)

        with self.assertRaisesRegex(NYTimesSourceError, "not an object"):
            list(source.getDataBatch(2))

    def test_missing_docs_is_rejected(self):
        source = NYTimesSource(env=self.ENV)
        response = self._response([])
        response.json.return_value = {"response": {}}
        source.request = Mock(return_value=response)

        with self.assertRaisesRegex(NYTimesSourceError, "response.docs"):
            list(source.getDataBatch(2))

    def test_docs_with_wrong_type_is_rejected(self):
        source = NYTimesSource(env=self.ENV)
        response = self._response([])
        response.json.return_value = {"response": {"docs": {}}}
        source.request = Mock(return_value=response)

        with self.assertRaisesRegex(NYTimesSourceError, "docs must be a list"):
            list(source.getDataBatch(2))

    def test_non_object_document_is_rejected(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(return_value=self._response(["not an object"]))

        with self.assertRaisesRegex(NYTimesSourceError, "document must be an object"):
            list(source.getDataBatch(2))

    def test_document_without_identifier_is_rejected(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(return_value=self._response([{"headline": {}}]))

        with self.assertRaisesRegex(NYTimesSourceError, "no _id"):
            list(source.getDataBatch(2))

    def test_document_with_flattening_collision_is_rejected(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(
            return_value=self._response(
                [
                    {
                        "_id": "1",
                        "headline.main": "First",
                        "headline": {"main": "Second"},
                    }
                ]
            )
        )

        with self.assertRaisesRegex(NYTimesSourceError, "Could not flatten"):
            list(source.getDataBatch(2))

    def test_empty_results_are_not_treated_as_an_error(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(return_value=self._response([], hits=0, offset=0))

        self.assertEqual(list(source.getDataBatch(2)), [])
        source.request.assert_called_once_with(page=0)

    @staticmethod
    def _response(documents, hits=None, offset=None):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "response": {
                "docs": documents,
                "meta": {
                    key: value
                    for key, value in {"hits": hits, "offset": offset}.items()
                    if value is not None
                },
            }
        }
        return response


if __name__ == "__main__":
    unittest.main()
