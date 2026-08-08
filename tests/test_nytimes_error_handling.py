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
        "NYTIMES_BATCH_SIZE": "10",
        "NYTIMES_REQUEST_TIMEOUT": "15",
        "NYTIMES_MAX_PAGES": "100",
        "NYTIMES_MAX_RETRIES": "3",
        "NYTIMES_RETRY_BACKOFF": "1",
    }

    def test_missing_api_key_is_rejected(self):
        source = NYTimesSource(
            env={
                "NYTIMES_MAX_PAGES": "100",
                "NYTIMES_MAX_RETRIES": "3",
                "NYTIMES_RETRY_BACKOFF": "1",
            }
        )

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
            NYTimesSource(env={**self.ENV, "NYTIMES_BATCH_SIZE": "not-a-number"})

    def test_network_error_is_wrapped_without_exposing_credentials(self):
        source = NYTimesSource(env=self.ENV)
        source.session = Mock()
        source.session.get.side_effect = requests.ConnectionError("connection failed")

        with self.assertRaises(NYTimesSourceError) as context:
            source.request()

        self.assertEqual(str(context.exception), "NYTimes API request failed")
        self.assertNotIn(self.ENV["NYTIMES_API_KEY"], str(context.exception))

    def test_connection_error_is_retried(self):
        source = NYTimesSource(env=self.ENV)
        source.session = Mock()
        response = self._response([], hits=0, offset=0)
        response.status_code = 200
        source.session.get.side_effect = [requests.ConnectionError(), response]

        with patch("nytimes_source.time.sleep") as sleep:
            result = source.request()

        self.assertIs(result, response)
        self.assertEqual(source.session.get.call_count, 2)
        sleep.assert_called_once_with(1.0)

    def test_timeout_is_retried(self):
        source = NYTimesSource(env=self.ENV)
        source.session = Mock()
        response = self._response([], hits=0, offset=0)
        response.status_code = 200
        source.session.get.side_effect = [requests.Timeout(), response]

        with patch("nytimes_source.time.sleep") as sleep:
            result = source.request()

        self.assertIs(result, response)
        self.assertEqual(source.session.get.call_count, 2)
        sleep.assert_called_once_with(1.0)

    def test_transient_http_statuses_are_retried(self):
        for status_code in (429, 500, 503):
            with self.subTest(status_code=status_code):
                source = NYTimesSource(env=self.ENV)
                source.session = Mock()
                failed_response = self._response([])
                failed_response.status_code = status_code
                success_response = self._response([], hits=0, offset=0)
                success_response.status_code = 200
                source.session.get.side_effect = [
                    failed_response,
                    success_response,
                ]

                with patch("nytimes_source.time.sleep") as sleep:
                    result = source.request()

                self.assertIs(result, success_response)
                self.assertEqual(source.session.get.call_count, 2)
                sleep.assert_called_once_with(1.0)

    def test_retry_limit_is_respected(self):
        source = NYTimesSource(env=self.ENV)
        source.session = Mock()
        source.session.get.side_effect = [requests.Timeout()] * 4

        with patch("nytimes_source.time.sleep") as sleep:
            with self.assertRaises(NYTimesSourceError):
                source.request()

        self.assertEqual(source.session.get.call_count, 4)
        self.assertEqual(sleep.call_count, 3)

    def test_non_transient_http_status_is_not_retried(self):
        source = NYTimesSource(env=self.ENV)
        source.session = Mock()
        response = self._response([])
        response.status_code = 400
        source.session.get.return_value = response

        with patch("nytimes_source.time.sleep") as sleep:
            result = source.request()

        self.assertIs(result, response)
        source.session.get.assert_called_once()
        sleep.assert_not_called()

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
