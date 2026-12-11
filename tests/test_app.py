"""Offline unit tests for the dependency graph operations."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.app import (AppError, Config, build_graph, crates_dependencies,
                     direct_dependencies, installation_order, load_config,
                     read_test_repository, to_dot)

ROOT = Path(__file__).resolve().parents[1]


class AppTests(unittest.TestCase):
    """Verify application behavior without external network access."""
    def setUp(self):
        """Load the fixture mapping used by offline graph tests."""
        self.path = ROOT / "examples" / "repo_library.json"
        self.config = Config("LIBRARY", "", str(self.path), True, "")
        self.repository = json.loads(self.path.read_text())['packages']

    def test_xml_config_and_parameter_errors(self):
        """Validate normal configuration and report invalid fields."""
        config = load_config(ROOT / "examples" / "config_a.xml")
        self.assertEqual(config.package_name, "A")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.xml"
            path.write_text("<config><package_name>A</package_name></config>")
            with self.assertRaisesRegex(AppError, "Missing XML"):
                load_config(path)
            path.write_text("<config><package_name></package_name>" +
                            "<repository_url>x</repository_url>" +
                            "<test_repository_path>x</test_repository_path>" +
                            "<test_mode>maybe</test_mode>" +
                            "<filter_substring></filter_substring></config>")
            with self.assertRaisesRegex(AppError, "package_name"):
                load_config(path)

    def test_direct_and_recursive_bfs(self):
        """Return direct edges and visit transitive nodes exactly once."""
        self.assertEqual(direct_dependencies(self.config, "CORE",
                                             self.repository), ["IO", "UTIL"])
        graph = build_graph(self.config, self.repository)
        self.assertEqual(set(graph), {"LIBRARY", "CORE", "UTIL", "IO"})
        self.assertEqual(graph["IO"], ["CORE"])

    def test_test_repository_rejects_invalid_package_data(self):
        """Reject lowercase package names and non-string dependency items."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.json"
            path.write_text('{"packages":{"lower":[]}}')
            with self.assertRaisesRegex(AppError, "uppercase names"):
                read_test_repository(path)
            path.write_text('{"packages":{"VALID":[1]}}')
            with self.assertRaisesRegex(AppError, "uppercase names"):
                read_test_repository(path)

    def test_filter_substring_excludes_matches(self):
        """Exclude nodes containing configured case-insensitive text."""
        config = Config("LIBRARY", "", str(self.path), True, "util")
        graph = build_graph(config, self.repository)
        self.assertNotIn("UTIL", graph)
        self.assertEqual(graph["LIBRARY"], ["CORE"])

    def test_bfs_handles_cycle_and_installation_order(self):
        """Avoid infinite traversal and place dependencies before root."""
        graph = build_graph(self.config, self.repository)
        order = installation_order(graph, "LIBRARY")
        self.assertEqual(len(order), len(set(order)))
        self.assertLess(order.index("CORE"), order.index("LIBRARY"))
        self.assertLess(order.index("IO"), order.index("CORE"))

    @patch("src.app.fetch_json")
    def test_crates_api_routes_and_normal_dependencies(self, fetch):
        """Mock crates.io and validate API paths and dependency filtering."""
        fetch.side_effect = [
            {"crate": {"newest_version": "1.2.3"}},
            {"dependencies": [
                {"crate_id": "alpha", "kind": "normal"},
                {"crate_id": "optional-only", "kind": "normal",
                 "optional": True},
                {"crate_id": "dev-only", "kind": "dev"},
                {"crate_id": "build-only", "kind": "build"}]},
        ]
        base_url = "https://crates.io/api/v1/crates"
        config = Config("demo", base_url, "", False, "")
        self.assertEqual(crates_dependencies(config, "demo"), ["alpha"])
        self.assertEqual(fetch.call_args_list[0].args[0],
                         "https://crates.io/api/v1/crates/demo")
        endpoint = base_url + "/demo/1.2.3/dependencies"
        self.assertEqual(fetch.call_args_list[1].args[0], endpoint)

    def test_dot_edges_and_escaping(self):
        """Emit valid Graphviz text with dependency-first edge direction."""
        dot = to_dot({"A\"Q": ["B"], "B": []})
        self.assertIn('"B" -> "A\\\"Q";', dot)
        self.assertTrue(dot.startswith("digraph dependencies {"))
        self.assertTrue(dot.endswith("}"))


if __name__ == "__main__":
    unittest.main()
