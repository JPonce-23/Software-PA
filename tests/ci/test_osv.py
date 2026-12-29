import unittest
from unittest.mock import patch
from check_osv import check


@patch("builtins.print", lambda *args: None)
class AdvisoryTests(unittest.TestCase):
    def test_clean(self):
        self.assertFalse(check([("a", "1")], {"results": [{}]}))

    def test_warning_is_scoped_to_one_package_version_and_advisory(self):
        known = {"id": "GHSA-rr9w-vmjp-9cg9"}
        result = {"results": [{"vulns": [known]}]}
        self.assertFalse(check([("pillow", "13.0.0")], result))
        self.assertTrue(check([("pillow", "13.0.1")], result))
        self.assertTrue(check([("other", "13.0.0")], result))
        self.assertTrue(check([("pillow", "13.0.0")],
                              {"results": [{"vulns": [known, {"id": "NEW"}]}]}))

    def test_incomplete_or_invalid_results_fail(self):
        for result in ([], [{"error": "unavailable"}], [{"next_page_token": "more"}], [{"vulns": None}]):
            with self.subTest(result=result), self.assertRaises(ValueError):
                check([("a", "1")], {"results": result})
