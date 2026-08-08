import unittest
from unittest.mock import Mock, call

import requests

from nytimes_source import NYTimesSource, NYTimesSourceError, flatten_dict


class FlattenDictTests(unittest.TestCase):
    def test_flattens_nested_dictionaries(self):
        document = {
            "web_url": "https://example.com/article",
            "headline": {"main": "A headline", "kicker": None},
        }

        self.assertEqual(
            flatten_dict(document),
            {
                "web_url": "https://example.com/article",
                "headline.main": "A headline",
                "headline.kicker": None,
            },
        )

    def test_flattens_lists_and_nested_list_items(self):
        document = {
            "keywords": [
                {"name": "subject", "value": "technology"},
                {"name": "persons", "value": "Ada Lovelace"},
            ],
            "multimedia": ["image-one.jpg", "image-two.jpg"],
        }

        self.assertEqual(
            flatten_dict(document),
            {
                "keywords.0.name": "subject",
                "keywords.0.value": "technology",
                "keywords.1.name": "persons",
                "keywords.1.value": "Ada Lovelace",
                "multimedia.0": "image-one.jpg",
                "multimedia.1": "image-two.jpg",
            },
        )

    def test_preserves_empty_containers(self):
        self.assertEqual(
            flatten_dict({"keywords": [], "headline": {}}),
            {"keywords": [], "headline": {}},
        )

    def test_rejects_flattening_key_collisions(self):
        with self.assertRaisesRegex(ValueError, "Flattening key collision: a.b"):
            flatten_dict({"a.b": 1, "a": {"b": 2}})


class NYTimesSourceTests(unittest.TestCase):
    ENV = {
        "NYTIMES_API_KEY": "test-key",
        "NYTIMES_APP_ID": "test-app-id",
        "NYTIMES_API_SECRET": "test-secret",
        "NYTIMES_QUERY": "Silicon Valley",
        "NYTIMES_BATCH_SIZE": "10",
        "NYTIMES_REQUEST_TIMEOUT": "15",
        "NYTIMES_MAX_PAGES": "100",
        "NYTIMES_MAX_RETRIES": "3",
        "NYTIMES_RETRY_BACKOFF": "1",
    }

    def test_loads_configuration_from_environment_mapping(self):
        source = NYTimesSource(env=self.ENV)

        self.assertEqual(source.api_key, "test-key")
        self.assertEqual(source.app_id, "test-app-id")
        self.assertEqual(source.api_secret, "test-secret")
        self.assertEqual(source.query, "Silicon Valley")
        self.assertEqual(source.batch_size, 10)
        self.assertEqual(source.request_timeout, 15)
        self.assertEqual(source.max_pages, 100)
        self.assertEqual(source.max_retries, 3)
        self.assertEqual(source.retry_backoff, 1.0)

    def test_connect_configures_and_reuses_http_session(self):
        source = NYTimesSource(env=self.ENV)
        session = Mock()
        session.headers = {}
        source.session = session

        source.connect()
        source.connect()

        self.assertIs(source.session, session)
        self.assertTrue(source._connected)
        self.assertEqual(source.session.headers["Accept"], "application/json")

        source.disconnect()

        session.close.assert_called_once_with()
        self.assertIsNone(source.session)
        self.assertFalse(source._connected)

    def test_request_adds_auth_query_and_timeout(self):
        source = NYTimesSource(env=self.ENV)
        source.session = Mock()
        source.session.get.return_value = "response"

        response = source.request(page=2, sort="newest")

        self.assertEqual(response, "response")
        source.session.get.assert_called_once_with(
            source.API_URL,
            params={
                "api-key": "test-key",
                "q": "Silicon Valley",
                "page": 2,
                "sort": "newest",
            },
            timeout=15,
        )

    def test_connect_requires_api_key(self):
        source = NYTimesSource(
            env={
                "NYTIMES_QUERY": "test",
                "NYTIMES_MAX_PAGES": "100",
                "NYTIMES_MAX_RETRIES": "3",
                "NYTIMES_RETRY_BACKOFF": "1",
            }
        )

        with self.assertRaisesRegex(ValueError, "NYTIMES_API_KEY"):
            source.connect()

    def test_rejects_non_positive_integer_configuration(self):
        env = {**self.ENV, "NYTIMES_BATCH_SIZE": "0"}

        with self.assertRaises(ValueError):
            NYTimesSource(env=env)

    def test_requires_max_pages_configuration(self):
        env = {key: value for key, value in self.ENV.items() if key != "NYTIMES_MAX_PAGES"}

        with self.assertRaisesRegex(ValueError, "NYTIMES_MAX_PAGES"):
            NYTimesSource(env=env)

    def test_rejects_result_set_larger_than_configured_page_limit(self):
        env = {**self.ENV, "NYTIMES_MAX_PAGES": "1"}
        source = NYTimesSource(env=env)
        source.request = Mock(
            return_value=self._response(
                [{"_id": "1"}],
                hits=2,
                offset=0,
            )
        )

        with self.assertRaisesRegex(NYTimesSourceError, "maximum page limit"):
            list(source.getDataBatch(1))

    def test_rejects_unconfirmed_completion_when_metadata_is_missing(self):
        env = {**self.ENV, "NYTIMES_MAX_PAGES": "1"}
        source = NYTimesSource(env=env)
        source.request = Mock(
            return_value=self._response(
                [{"_id": "1"}],
                include_metadata=False,
            )
        )

        with self.assertRaisesRegex(NYTimesSourceError, "completion"):
            list(source.getDataBatch(1))

    def test_get_data_batch_fetches_pages_and_yields_incrementally(self):
        env = {**self.ENV, "NYTIMES_BATCH_SIZE": "10"}
        source = NYTimesSource(env=env)
        source.request = Mock(
            side_effect=[
                self._response(
                    [
                        {"_id": "1", "headline": {"main": "First"}},
                        {"_id": "2", "headline": {"main": "Second"}},
                        {"_id": "3", "headline": {"main": "Third"}},
                    ],
                    hits=5,
                    offset=0,
                ),
                self._response(
                    [
                        {"_id": "4", "headline": {"main": "Fourth"}},
                        {"_id": "5", "headline": {"main": "Fifth"}},
                    ],
                    hits=5,
                    offset=3,
                ),
            ]
        )

        batches = source.getDataBatch(2)
        self.assertFalse(source.request.called)

        first_batch = next(batches)

        self.assertEqual(
            first_batch,
            [
                {"_id": "1", "headline.main": "First"},
                {"_id": "2", "headline.main": "Second"},
            ],
        )
        self.assertEqual(source.request.call_args_list[0].args, ())
        self.assertEqual(source.request.call_args_list[0].kwargs, {"page": 0})

        remaining_batches = list(batches)

        self.assertEqual(
            remaining_batches,
            [
                [
                    {"_id": "3", "headline.main": "Third"},
                    {"_id": "4", "headline.main": "Fourth"},
                ],
                [{"_id": "5", "headline.main": "Fifth"}],
            ],
        )
        self.assertEqual(
            source.request.call_args_list[1].kwargs,
            {"page": 1},
        )
        self.assertEqual(source.request.call_count, 2)

    def test_get_data_batch_stops_on_empty_page(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(return_value=self._response([], hits=0, offset=0))

        self.assertEqual(list(source.getDataBatch(2)), [])
        source.request.assert_called_once_with(page=0)

    def test_get_data_batch_stops_on_short_page_without_metadata(self):
        env = {**self.ENV, "NYTIMES_BATCH_SIZE": "10"}
        source = NYTimesSource(env=env)
        source.request = Mock(
            side_effect=[
                self._response([{"_id": "1"}], include_metadata=False),
                self._response([], hits=1, offset=1),
            ]
        )

        self.assertEqual(list(source.getDataBatch(2)), [[{"_id": "1"}]])
        self.assertEqual(
            source.request.call_args_list,
            [call(page=0), call(page=1)],
        )

    def test_get_data_batch_warns_when_pagination_metadata_is_missing(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(
            side_effect=[
                self._response([{"_id": "1"}], include_metadata=False),
                self._response([], hits=1, offset=1),
            ]
        )

        with self.assertLogs("nytimes_source", level="WARNING") as logs:
            list(source.getDataBatch(2))

        self.assertIn("pagination metadata missing or invalid", logs.output[0])

    def test_get_data_batch_uses_hits_and_offset_for_short_pages(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(
            side_effect=[
                self._response(
                    [{"_id": "1"}, {"_id": "2"}, {"_id": "3"}],
                    hits=5,
                    offset=0,
                ),
                self._response(
                    [{"_id": "4"}, {"_id": "5"}],
                    hits=5,
                    offset=3,
                ),
            ]
        )

        self.assertEqual(
            list(source.getDataBatch(10)),
            [[
                {"_id": "1"},
                {"_id": "2"},
                {"_id": "3"},
                {"_id": "4"},
                {"_id": "5"},
            ]],
        )
        self.assertEqual(source.request.call_count, 2)

    def test_get_data_batch_skips_duplicate_ids_across_pages(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(
            side_effect=[
                self._response(
                    [{"_id": "1"}],
                    hits=3,
                    offset=0,
                ),
                self._response(
                    [{"_id": "1"}, {"_id": "2"}],
                    hits=3,
                    offset=1,
                ),
            ]
        )

        self.assertEqual(
            list(source.getDataBatch(10)),
            [[{"_id": "1"}, {"_id": "2"}]],
        )

    def test_get_data_batch_requires_positive_integer(self):
        source = NYTimesSource(env=self.ENV)

        with self.assertRaisesRegex(ValueError, "batch_size"):
            list(source.getDataBatch(0))
        with self.assertRaisesRegex(ValueError, "batch_size"):
            list(source.getDataBatch("2"))

    def test_get_data_batch_rejects_malformed_documents_response(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(return_value=self._response({}))

        with self.assertRaisesRegex(NYTimesSourceError, "response.docs"):
            list(source.getDataBatch(2))

    def test_get_data_batch_propagates_http_errors(self):
        source = NYTimesSource(env=self.ENV)
        response = self._response([])
        response.raise_for_status.side_effect = requests.HTTPError("rate limited")
        source.request = Mock(return_value=response)

        with self.assertRaises(NYTimesSourceError):
            list(source.getDataBatch(2))

    def test_get_data_batch_propagates_invalid_json_errors(self):
        source = NYTimesSource(env=self.ENV)
        response = self._response([])
        response.json.side_effect = ValueError("invalid JSON")
        source.request = Mock(return_value=response)

        with self.assertRaisesRegex(NYTimesSourceError, "valid JSON"):
            list(source.getDataBatch(2))

    def test_get_data_batch_preserves_all_fields_and_falls_back_to_uri_for_id(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(
            return_value=self._response(
                [
                    {
                        "uri": "nyt://article/123",
                        "web_url": "https://example.com/article",
                        "headline": {"main": "A headline"},
                        "keywords": [{"value": "technology"}],
                    }
                ],
                hits=1,
                offset=0,
            )
        )

        batches = list(source.getDataBatch(10))

        self.assertEqual(
            batches,
            [
                [
                    {
                        "uri": "nyt://article/123",
                        "web_url": "https://example.com/article",
                        "headline.main": "A headline",
                        "keywords.0.value": "technology",
                        "_id": "nyt://article/123",
                    }
                ]
            ],
        )

    def test_get_data_batch_rejects_document_without_stable_id(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(
            return_value=self._response([{"headline": {"main": "No ID"}}])
        )

        with self.assertRaisesRegex(NYTimesSourceError, "no _id"):
            list(source.getDataBatch(2))

    def test_get_schema_is_the_sorted_union_of_observed_flattened_fields(self):
        source = NYTimesSource(env=self.ENV)
        self.assertEqual(source.getSchema(), [])
        source.request = Mock(
            return_value=self._response(
                [
                    {
                        "_id": "1",
                        "headline": {"main": "First"},
                        "abstract": "Summary",
                    },
                    {
                        "_id": "2",
                        "headline": {"main": "Second"},
                        "byline": {"original": "Jane Doe"},
                    },
                ],
                hits=2,
                offset=0,
            )
        )

        list(source.getDataBatch(10))

        self.assertEqual(
            source.getSchema(),
            ["_id", "abstract", "byline.original", "headline.main"],
        )

    def test_schema_resets_for_a_new_query_load(self):
        source = NYTimesSource(env=self.ENV)
        source.request = Mock(
            side_effect=[
                self._response(
                    [{"_id": "1", "headline": {"main": "AI"}}],
                    hits=1,
                    offset=0,
                ),
                self._response(
                    [{"_id": "2", "byline": {"original": "Jane Doe"}}],
                    hits=1,
                    offset=0,
                ),
            ]
        )

        list(source.getDataBatch(10))
        self.assertEqual(source.getSchema(), ["_id", "headline.main"])

        source.query = "another query"
        list(source.getDataBatch(10))

        self.assertEqual(source.getSchema(), ["_id", "byline.original"])

    @staticmethod
    def _response(documents, hits=None, offset=None, include_metadata=True):
        response = Mock()
        response.raise_for_status.return_value = None
        api_response = {"docs": documents}
        if include_metadata:
            api_response["meta"] = {
                key: value
                for key, value in {"hits": hits, "offset": offset}.items()
                if value is not None
            }
        response.json.return_value = {"response": api_response}
        return response


if __name__ == "__main__":
    unittest.main()
