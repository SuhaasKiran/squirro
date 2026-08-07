import unittest
from unittest.mock import Mock

from nytimes_source import NYTimesSource, flatten_dict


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


class NYTimesSourceTests(unittest.TestCase):
    ENV = {
        "NYTIMES_API_KEY": "test-key",
        "NYTIMES_APP_ID": "test-app-id",
        "NYTIMES_API_SECRET": "test-secret",
        "NYTIMES_QUERY": "Silicon Valley",
        "NYTIMES_PAGE_SIZE": "10",
        "NYTIMES_REQUEST_TIMEOUT": "15",
    }

    def test_loads_configuration_from_environment_mapping(self):
        source = NYTimesSource(env=self.ENV)

        self.assertEqual(source.api_key, "test-key")
        self.assertEqual(source.app_id, "test-app-id")
        self.assertEqual(source.api_secret, "test-secret")
        self.assertEqual(source.query, "Silicon Valley")
        self.assertEqual(source.page_size, 10)
        self.assertEqual(source.request_timeout, 15)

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
        source = NYTimesSource(env={"NYTIMES_QUERY": "test"})

        with self.assertRaisesRegex(ValueError, "NYTIMES_API_KEY"):
            source.connect()

    def test_rejects_non_positive_integer_configuration(self):
        env = {**self.ENV, "NYTIMES_PAGE_SIZE": "0"}

        with self.assertRaises(ValueError):
            NYTimesSource(env=env)


if __name__ == "__main__":
    unittest.main()
