"""Load Cargo dependency data and render dependency graph operations."""
import argparse
from collections import deque
from dataclasses import dataclass
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

TIMEOUT_SECONDS = 15
USER_AGENT = "practice2-v26/1.0 (educational dependency viewer)"
ALLOWED_OPERATIONS = ("config", "direct", "graph", "order", "dot", "all")
REQUIRED_TAGS = ("package_name", "repository_url",
                 "test_repository_path", "test_mode", "filter_substring")


class AppError(Exception):
    """Represent a user-facing configuration or repository error."""


@dataclass(frozen=True)
class Config:
    """Store validated user configuration."""
    package_name: str
    repository_url: str
    test_repository_path: str
    test_mode: bool
    filter_substring: str


def parse_config_xml(path):
    """Read XML configuration and wrap parser and filesystem failures."""
    try:
        return ET.parse(path).getroot()
    except (OSError, ET.ParseError) as error:
        message = "Cannot read XML configuration: " + str(error)
        raise AppError(message) from error


def read_config_values(root):
    """Read all required tags and reject missing XML elements."""
    values = {tag: (root.findtext(tag) or "").strip()
              for tag in REQUIRED_TAGS}
    missing = [tag for tag in REQUIRED_TAGS if root.find(tag) is None]
    if missing:
        raise AppError("Missing XML parameter(s): " + ", ".join(missing))
    return values


def validate_config_values(values):
    """Validate package name, mode and repository URL fields."""
    if not values["package_name"]:
        raise AppError("package_name must not be empty")
    mode_text = values["test_mode"].lower()
    if mode_text not in ("true", "false"):
        raise AppError("test_mode must be true or false")
    test_mode = mode_text == "true"
    repo = values["repository_url"].rstrip("/")
    test_path = values["test_repository_path"]
    if test_mode and not test_path:
        raise AppError("test_repository_path is required in test mode")
    if not test_mode and (not repo.startswith("https://") or
                          not repo.endswith("/api/v1/crates")):
        raise AppError("repository_url must be HTTPS crates.io API base URL")
    return test_mode, repo, test_path


def load_config(path):
    """Read XML configuration and validate every user parameter."""
    values = read_config_values(parse_config_xml(path))
    test_mode, repo, test_path = validate_config_values(values)
    return Config(values["package_name"], repo, test_path, test_mode,
                  values["filter_substring"])


def is_valid_test_package(name, dependencies):
    """Check uppercase package names and string dependency lists."""
    return (isinstance(name, str) and name.isupper() and
            isinstance(dependencies, list) and
            all(isinstance(item, str) for item in dependencies))


def read_test_repository(path):
    """Load JSON package-to-direct-dependencies mapping."""
    try:
        with open(path, encoding="utf-8") as source:
            data = json.load(source)
    except (OSError, json.JSONDecodeError) as error:
        message = "Cannot read test repository JSON: " + str(error)
        raise AppError(message) from error
    packages = data.get("packages") if isinstance(data, dict) else None
    if not isinstance(packages, dict) or not packages:
        raise AppError("JSON must contain a non-empty packages object")
    for name, dependencies in packages.items():
        if not is_valid_test_package(name, dependencies):
            message = "Test packages need uppercase names and string lists"
            raise AppError(message)
    return packages


def fetch_json(url):
    """Fetch one JSON document using only Python standard-library tools."""
    request = Request(url, headers={"User-Agent": USER_AGENT,
                                    "Accept": "application/json"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError,
            json.JSONDecodeError, UnicodeDecodeError) as error:
        raise AppError("Repository request failed: " + str(error)) from error


def crates_dependencies(config, name):
    """Return normal direct dependency names for the latest crate release."""
    base = config.repository_url + "/" + quote(name, safe="")
    crate = fetch_json(base)
    versions = crate.get("crate", {}).get("newest_version")
    if not versions:
        versions = crate.get("crate", {}).get("max_version")
    if not versions:
        raise AppError("Crates.io returned no version for " + name)
    route = base + "/" + quote(versions, safe="") + "/dependencies"
    payload = fetch_json(route)
    records = payload.get("dependencies")
    if not isinstance(records, list):
        raise AppError("Crates.io response has no dependencies list")
    return sorted({item["crate_id"] for item in records
                   if item.get("kind") == "normal" and
                   not item.get("optional", False) and item.get("crate_id")})


def direct_dependencies(config, name, repository=None):
    """Resolve direct edges from test JSON or crates.io API."""
    if config.test_mode:
        if repository is None:
            repository = read_test_repository(config.test_repository_path)
        packages = repository
        if name not in packages:
            raise AppError("Package not found in test repository: " + name)
        return sorted(packages[name])
    return crates_dependencies(config, name)


def build_graph(config, repository=None):
    """Build reachable graph with iterative BFS and recursive continuation."""
    graph = {}
    visited = set()
    queue = deque([config.package_name])
    needle = config.filter_substring.casefold()

    def visit_next():
        """Recursively continue dequeued BFS nodes without revisiting cycles."""
        if not queue:
            return
        current = queue.popleft()
        if current in visited:
            return visit_next()
        visited.add(current)
        if needle and needle in current.casefold():
            graph[current] = []
            return visit_next()
        dependencies = direct_dependencies(config, current, repository)
        kept = [item for item in dependencies
                if not needle or needle not in item.casefold()]
        graph[current] = kept
        queue.extend(item for item in kept if item not in visited)
        return visit_next()

    visit_next()
    return graph


def installation_order(graph, root):
    """Return dependencies before dependents using a cycle-safe DFS."""
    order = []
    visited = set()
    active = set()

    def visit(node):
        """Depth-first visit dependencies before appending their parent."""
        if node in active:
            return
        if node in visited:
            return
        active.add(node)
        for dependency in graph.get(node, []):
            visit(dependency)
        active.remove(node)
        visited.add(node)
        order.append(node)

    visit(root)
    return order


def to_dot(graph):
    """Serialize graph as Graphviz DOT with dependency-to-dependent arrows."""
    def quoted(value):
        """Escape a string for a DOT quoted identifier."""
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    lines = ["digraph dependencies {"]
    for node in sorted(graph):
        lines.append("  " + quoted(node) + ";")
    for parent in sorted(graph):
        for dependency in sorted(graph[parent]):
            lines.append("  " + quoted(dependency) + " -> " +
                         quoted(parent) + ";")
    lines.append("}")
    return "\n".join(lines)


def run_operation(config, operation):
    """Execute requested command and return its printable result."""
    if operation == "config":
        return "\n".join(f"{key}={value}" for key, value in
                         (("package_name", config.package_name),
                          ("repository_url", config.repository_url),
                          ("test_repository_path", config.test_repository_path),
                          ("test_mode", str(config.test_mode).lower()),
                          ("filter_substring", config.filter_substring)))
    if operation == "direct":
        values = direct_dependencies(config, config.package_name)
        return "\n".join(values) if values else "(no direct dependencies)"
    graph = build_graph(config)
    if operation == "graph":
        return json.dumps(graph, indent=2, ensure_ascii=False)
    if operation == "order":
        return "\n".join(installation_order(graph, config.package_name))
    if operation == "dot":
        return to_dot(graph)
    if operation == "all":
        order = "\n".join(installation_order(graph, config.package_name))
        return ("Direct dependencies:\n" + run_operation(config, "direct") +
                "\n\nGraph:\n" + json.dumps(graph, indent=2) +
                "\n\nInstallation order:\n" + order +
                "\n\nGraphviz DOT:\n" + to_dot(graph))
    raise AppError("Unknown operation: " + operation)


def main(argv=None):
    """Parse command line arguments and report application errors."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.xml")
    parser.add_argument("--operation", choices=ALLOWED_OPERATIONS,
                        default="all")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        print(run_operation(config, args.operation))
    except AppError as error:
        print("Error: " + str(error), file=sys.stderr)
        return 2
    return 0
