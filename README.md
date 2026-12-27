# RefLedger

Read-only Git migration preflight and ref-by-ref verification, with portable JSON evidence.

Moving a repository can silently omit a branch, change a tag or fail because a large blob still exists in history. RefLedger helps answer two questions using local repository copies:

1. Which unique reachable Git blobs meet or exceed a configurable size threshold?
2. Do the selected branch and tag object IDs match before and after a migration?

**Status:** [v0.1.2rc1 prerelease](https://github.com/Rk99599/RefLedger/releases/tag/v0.1.2rc1), seeking early testing and feedback. It is intentionally a narrow audit tool, not a migration engine or independent cryptographic attestation.

## Install

Requires Python 3.10+ and Git 2.43+ on PATH. The [v0.1.2rc1 prerelease](https://github.com/Rk99599/RefLedger/releases/tag/v0.1.2rc1) includes a universal Python wheel and a source archive.

**Install from PyPI** in a virtual environment:

```sh
python -m pip install refledger==0.1.2rc1
refledger --version
```

The [PyPI release](https://pypi.org/project/refledger/0.1.2rc1/) is a prerelease with publication provenance. Pin this version or use `--pre` to opt into prereleases. RefLedger has no third-party runtime dependencies.

**Alternatively, install the GitHub release wheel offline** in a virtual environment. Download [refledger-0.1.2rc1-py3-none-any.whl](https://github.com/Rk99599/RefLedger/releases/download/v0.1.2rc1/refledger-0.1.2rc1-py3-none-any.whl) and [SHA256SUMS](https://github.com/Rk99599/RefLedger/releases/download/v0.1.2rc1/SHA256SUMS) to the same directory. Verify the wheel before installing:

```sh
python -c "import hashlib; print(hashlib.sha256(open('refledger-0.1.2rc1-py3-none-any.whl','rb').read()).hexdigest())"
```

Compare the output with the wheel entry in SHA256SUMS. If it differs, do not install. Checksums help detect corruption; they are not independent signatures.

```sh
python -m pip install --no-index --no-deps ./refledger-0.1.2rc1-py3-none-any.whl
refledger --version
```

Expected version: `0.1.2rc1`. No runtime dependencies are downloaded by the offline command. Verify each distribution against checksums from the same publication channel; independently built archives may have different hashes even when their contents match.

**Alternatively, from a source checkout:**

```sh
python -m pip install .
refledger --version
```

Package builds require setuptools and wheel. For an offline environment with those build tools already installed, use `python -m pip install --no-build-isolation --no-deps .`.

## Quick start

Use complete, locally available repositories you own or are authorized to inspect. RefLedger does not fetch or push.

```sh
refledger scan ./source-mirror.git > source.json
refledger scan ./target-mirror.git > target.json
refledger compare source.json target.json --check-head
```

Run commands separately: exit 1 from a scan means oversized objects were found, but its JSON is still useful. Exit 2 means the report is incomplete or invalid; discard that output. Never redirect output to a file *inside* a sensitive repository or overwrite an existing snapshot unintentionally. In Windows PowerShell 5.1, use `cmd /c "refledger scan source-mirror.git > source.json"` or PowerShell 7 to preserve UTF-8; the reader expects UTF-8 without a BOM.

For branch-only migration:

```sh
refledger scan ./source --scope heads --limit-bytes 104857600 > source.json
refledger scan ./target --scope heads --limit-bytes 104857600 > target.json
refledger compare source.json target.json
```

The size policy is **inclusive**: at least 100 MiB by default, intentionally conservative. GitHub documents blocking files *larger than* 100 MiB; this tool flags the boundary as well. Adjust the threshold for your destination. Counts describe the full selected history, not merely the objects an incremental push would send.

### Scan output

JSON schema version 1 stores the object hash format, selected scope, inclusive size threshold, symbolic HEAD, exact ref-to-object mapping, counts by object type, total unique blob bytes, largest blob and flagged blob IDs/sizes. It omits local paths, remote URLs, usernames, commit messages and file contents. Ref names and hashes can nevertheless be sensitive.

Objects are enumerated from captured immutable object IDs; temporary files spool object IDs and metadata rather than loading blob contents into Python. Multiple refs sharing a blob count it once. A ref/HEAD recheck helps detect concurrent changes; run against quiescent copies for reliable results. The scanner rejects shallow and configured partial/promisor clones. It does not trust replacement objects or grafts.

To investigate a flagged blob in a trusted clone, use Git itself (replace the example OID):

```sh
git log --all --find-object=0123456789012345678901234567890123456789 --oneline
```

This command may reveal paths or commit messages, and searches all local refs rather than just the chosen scope.

### Snapshot schema for integrations

The [v1 scan snapshot JSON Schema](src/refledger/schemas/snapshot-v1.schema.json) uses JSON Schema Draft 2020-12. Starting with version 0.1.1, it is included in the installed package at `refledger/schemas/snapshot-v1.schema.json` and can be loaded locally without network access. See a [valid synthetic example](docs/examples/snapshot-v1.json) and an [invalid example](docs/examples/snapshot-v1-invalid.json). These examples contain no real repository data.

The schema describes fields, types, scope-specific ref prefixes, and object ID length/format. RefLedger's snapshot reader remains authoritative for cross-field totals, inclusive size thresholds, unique OIDs, duplicate JSON keys, and strict integer representation (JSON Schema may accept numbers like 1.0). Schema validation alone does not establish authenticity or repository integrity. The schema describes **scan** snapshots, not compare reports.

### Validate a saved snapshot (introduced in 0.1.2rc1)

A separate validation command can check saved JSON in a downstream audit pipeline without accessing any repository:

```sh
refledger validate source.json
```

Exit 0 returns a small JSON confirmation (`{"schema": 1, "valid": true}`); exit 2 indicates an invalid, unreadable, or unsupported snapshot and emits a diagnostic to stderr. Validation checks the existing snapshot reader's structural and semantic constraints, not provenance, cryptographic integrity, policy compliance, or migration success. A snapshot containing oversized blobs can still be valid. This command is available in the 0.1.2rc1 prerelease, not in v0.1.1.

### Compare output

Reports missing refs, unexpected target refs, changed object IDs, whether symbolic HEAD matches and whether aggregate metadata matches. Exact ref identifiers are required even for annotated tags. By default extra target refs fail verification; `--allow-extra` makes this permissive. The same object format, scope and size policy are required. Symbolic HEAD is checked only with `--check-head`; detached HEAD commits themselves are not compared.

| Exit code | scan | compare |
| --- | --- | --- |
| 0 | No oversized reachable blobs | Selected ref evidence matches |
| 1 | One or more oversized blobs | Evidence mismatch |
| 2 | Audit could not complete | Input/compatibility error |

JSON goes to stdout; errors go to stderr. The comparison does not imply a size-policy pass; inspect both scans separately. Two empty ref maps can match; inspect the source refs to ensure the intended branches actually exist.

## Try it with synthetic data

This POSIX-shell example (Linux, macOS or Git Bash) creates disposable test repositories in a new temporary directory. It does not need access to any private or corporate repository. Run the commands in order with RefLedger installed.

```sh
demo=$(mktemp -d)
cd "$demo"
git init -b main source
git -C source config user.name "RefLedger Demo"
git -C source config user.email "demo@example.invalid"
printf 'hello\n' > source/example.txt
git -C source add example.txt
git -C source commit -m "Synthetic example"
git -C source branch extra
git clone --mirror source target.git
refledger scan source > source.json
refledger scan target.git > target.json
refledger compare source.json target.json --check-head
```

Expected: exit 0, `"matched": true`, two source and two target refs.

Now deliberately delete a branch **only from the disposable target** and rescan:

```sh
git -C target.git update-ref -d refs/heads/extra
refledger scan target.git > target.json
refledger compare source.json target.json --check-head
```

Expected: exit 1, `"matched": false`, with `refs/heads/extra` in `missing_refs`. Even when aggregate object counts match, the missing branch is detected.

Finally, lower the size threshold to demonstrate a policy violation without creating a large file:

```sh
refledger scan source --limit-bytes 4
```

Expected: exit 1 and one flagged six-byte blob. Run this command separately from the comparison; it uses a different size policy. All demo data stays in the temporary directory.

For an additional end-to-end example of a removed historical blob and a missing target ref, see the [migration demo](docs/MIGRATION-DEMO.md) (available in 0.1.2rc1).

## Feedback and contributions

Early testers are welcome: try the synthetic example, then use authorized local repositories if appropriate. Report reproducible problems or missing use cases via [GitHub Issues](https://github.com/Rk99599/RefLedger/issues). Include the RefLedger version, Git version, OS and a minimal synthetic reproduction. Do not attach real repository snapshots, confidential ref names, hashes, credentials or customer data. See [CONTRIBUTING](CONTRIBUTING.md) and [SECURITY](SECURITY.md).

## Limitations and safety

- Selects **local** `refs/heads/` and `refs/tags/` by default; `heads` omits tags. Use complete mirrors where you need all source branches. Remote-tracking refs, notes, hidden provider refs, stash, dangling objects, working-tree changes and reflogs are excluded.
- Ref comparison is for unchanged object identity, not equivalence after history rewriting, branch renaming or repository consolidation. It cannot prove server-side controls, issue or PR migration, LFS object availability, submodule repository contents, signatures, permissions or CI metadata.
- A Git object header read is not a full cryptographic object integrity check. Consider `git fsck --full` separately and review its results. Snapshots are ordinary editable files, not signed attestations. Trust provenance and retain the original files.
- Only use trusted local repositories and a trusted Git executable. Local repository configuration, alternates, disk corruption, concurrent repacking, and maliciously crafted data are outside the security guarantee. RefLedger disables lazy fetching, protocol use, inherited Git overrides, optional locks, global/system config, replacement refs and grafts. It does not sandbox Git.
- Large repos can consume significant disk and time. The timeout is per Git command, not an overall deadline. Object metadata is spooled to temporary storage; the refs and flagged results are held in memory. No telemetry or automatic upload.
- No secret scanning. For security-specific checks use dedicated scanners; don't mistake absence of oversized blobs for security compliance.
- Git hosting policies may change. Consult your destination's current limits.
- Initial local testing used Linux and Python 3.12. See [GitHub Actions](https://github.com/Rk99599/RefLedger/actions) for current cross-platform CI results.

## Alternatives and related tools

- [git-sizer](https://github.com/github/git-sizer): broad repository health and size metrics.
- [git-filter-repo](https://github.com/newren/git-filter-repo): history analysis and rewriting.
- [Git LFS](https://git-lfs.com/): storing large-file content outside regular Git objects.
- [GitHub migration validator](https://github.com/mona-actions/gh-migration-validator): provider/API-level migration metrics.

RefLedger complements these with portable local snapshots, explicit history-size policy and exact ref comparison. It uses existing Git commands; it does not claim to invent a new Git algorithm.

## Develop

```sh
python -m pip install -e ".[test]"
python -m unittest discover -s tests -v
python tools/security_check.py
python -m compileall -q src tests tools
```

All test repositories are synthetic and created in temporary directories. See [CONTRIBUTING](CONTRIBUTING.md), [SECURITY](SECURITY.md), and [CHANGELOG](CHANGELOG.md).

Maintainers: see [registry publication instructions](docs/PUBLISHING.md) for the manual publishing workflow.

MIT licensed.
