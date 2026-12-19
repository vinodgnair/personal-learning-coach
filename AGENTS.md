# Working on the coach

Read `PRD.md`, `ARCHITECTURE.md`, `IMPLEMENTATION_STATUS.md` and `TUTOR_POLICY.md` for requirements and current milestone scope.

## Code navigation with Graphify

- For code analysis, bug investigation and implementation tasks, start with `coach/graphify-out/GRAPH_REPORT.md` and targeted Graphify queries to locate the relevant modules, entry points, callers and dependencies.
- Run queries from the repository root, for example:

  ```sh
  graphify query "How does recording reach transcription and assessment?" --graph coach/graphify-out/graph.json --budget 800
  graphify query "How do model cancellation and retry affect committed evidence?" --graph coach/graphify-out/graph.json --budget 800
  ```

- Read the relevant source and tests to verify graph findings before editing, especially inferred relationships. Use `rg` for exact symbols, strings and files.
- Refresh the graph with `graphify update coach` when it is missing or stale, after changes to module relationships during implementation, and before completing source changes. Query again if the changed flow affects other modules.
- Keep the graph scoped to `coach` and use local code extraction. If the CLI is unavailable, use the existing graph report and JSON for orientation and continue with source inspection. Record any graph refresh that could not be performed.
- Run the relevant tests after editing. The graph supports navigation and impact analysis; tests and source inspection establish correctness.

Graphify is a development tool. Install it separately from the coach's runtime dependencies with `uv tool install graphifyy` (Python 3.11.5 or newer is required).

## Third-party dependency security

Apply these steps to new or upgraded Python packages, transitive dependencies, development tools, native binaries, source builds, browser tooling, model downloads, and any other third-party artifacts used by the project.

1. Confirm the dependency is necessary. Prefer existing dependencies, maintained upstream projects and official registries or release channels. Check the exact package name, publisher, version and source URL to avoid impersonation or unintended package sources.
2. Determine the exact versions and dependency tree. Pin versions and record trusted SHA-256 digests or verify upstream signatures against trusted publisher keys. For Python installations, use a fully resolved, hashed requirements file and `pip install --require-hashes` when available. Verify downloaded artifacts against the expected digests before installation, building, loading or execution. A digest calculated solely from an unverified download does not establish provenance.
3. Check the proposed versions, including transitive dependencies, against relevant vulnerability and malicious-package advisories before installation. Include native tools and model sources in the review. Prefer supported versions with available security fixes. If an authoritative digest or signature, trustworthy source, or applicable security check is unavailable, disclose the limitation to the user and obtain explicit approval for the exception before proceeding.
4. Present the user with the proposed dependency, purpose, version, official source, expected integrity values, security-check results and any unresolved findings. Obtain approval before installing, updating, building or loading new third-party artifacts. Existing approval for the same artifacts and versions remains valid. A changed dependency or version requires a new review and approval.
5. After installation, verify the actual resolved dependency versions and integrity, scan the installed environment, and run the relevant regression tests. Record the approved versions, sources, verification results and any explicitly accepted findings with the project documentation or dependency lock files.

Audit pinned Python dependencies and the actual application environment after dependency changes and before release acceptance. For example, from the repository root, with an approved installation of `pip-audit`:

```sh
pip-audit --disable-pip --require-hashes -r requirements-dev.txt
pip-audit --path /path/to/coach/venv/lib/python3.13/site-packages
```

Use the actual environment's site-packages path. The first command checks declared pins and expected hashes, while the second covers installed packages, including indirect and development dependencies. When adding another ecosystem, use its appropriate lockfile and security scanner. Review findings and fix or obtain explicit acceptance for outstanding risks before release. A clean scan indicates that the advisory database reported no known findings at the time of the scan.

Perform these network-dependent checks during development and release preparation. Keep normal coach operation offline apart from its configured local model connection, and maintain its existing isolation from private project data.
