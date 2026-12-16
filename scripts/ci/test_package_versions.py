import unittest

from check_package_versions import find_version_mismatch


class PackageVersionTests(unittest.TestCase):
    def test_matching_package_versions_pass(self) -> None:
        self.assertEqual(
            find_version_mismatch({"bondfoundry_engine": "0.3.0", "bondfoundry_agent": "0.3.0"}),
            [],
        )

    def test_mismatched_package_versions_are_reported(self) -> None:
        self.assertEqual(
            find_version_mismatch({"bondfoundry_engine": "0.3.0", "bondfoundry_agent": "0.4.0"}),
            ["bondfoundry_agent: 0.4.0", "bondfoundry_engine: 0.3.0"],
        )

    def test_missing_package_versions_fail(self) -> None:
        self.assertEqual(find_version_mismatch({}), ["No package versions were found"])


if __name__ == "__main__":
    unittest.main()
