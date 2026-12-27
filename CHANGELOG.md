# Changelog

## 0.1.2rc1 (prerelease) — 2026-12-27

- Reject impossible aggregate blob byte totals, including omitted oversized blob evidence.
- Add a standalone snapshot validation command for audit pipelines without access to Git repositories.
- Publish the first PyPI prerelease using manually dispatched tokenless Trusted Publishing with separated build and publish jobs; no automatic upload.

## 0.1.1 (prerelease) — 2026-12-26

- Update the pinned GitHub Actions to Node.js 24 versions, test release builds on relevant pull requests in an isolated environment, and add package project links.

- Publish a packaged JSON Schema for v1 scan snapshots, synthetic examples and interoperability tests. No runtime dependency changes.

## 0.1.0 (prerelease)

- Read-only source and target verification using JSON snapshots.
- Unique reachable object counts and configurable inclusive oversized-blob detection.
- Exact branch/tag comparison, optional symbolic HEAD and extra-ref policy.
- Shallow/partial clone detection, missing-object errors and SHA-1/SHA-256 support.
- Integration tests, documentation and initial CI/release artifact workflows.
