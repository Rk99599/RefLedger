# Migration preflight and independent snapshot validation

This example uses disposable local repositories only. It illustrates a
historical blob that no longer appears in the working tree, and a missing
target branch even when the remaining objects are identical. It is not an
external adoption report.

Run in a POSIX shell (Linux, macOS or Git Bash), using Python 3.10+ and
the 0.1.2rc1 development candidate.

```sh
demo=$(mktemp -d)
cd "$demo"
git init -b main source
git -C source config user.name "RefLedger Demo"
git -C source config user.email "demo@example.invalid"
python -c "from pathlib import Path; Path('source/historical.bin').write_bytes(b'X' * 2097152)"
git -C source add historical.bin
git -C source commit -m "Synthetic historical blob"
git -C source rm historical.bin
git -C source commit -m "Remove file from working tree"
git -C source branch audit-example
git -C source tag v-demo
git clone --mirror source target.git
```

Run these commands individually. A scan exit code 1 is an expected size-policy
finding, not an execution error; the emitted JSON remains useful.

```sh
refledger scan source --limit-bytes 1048576 > source.json
refledger scan target.git --limit-bytes 1048576 > target.json
refledger validate source.json
refledger compare source.json target.json --check-head
```

Both scans flag the 2,097,152-byte historical blob against the 1 MiB inclusive
threshold, despite the file's removal. Validation confirms the snapshot is
well formed; comparison reports an exact match. This does not mean the size
policy passed.

Now deliberately delete a ref from the disposable target only:

```sh
git -C target.git update-ref -d refs/heads/audit-example
refledger scan target.git --limit-bytes 1048576 > target.json
refledger compare source.json target.json --check-head
```

The final comparison exits 1 and includes `refs/heads/audit-example` in
`missing_refs`. All expected outcomes were verified locally on the
development candidate with Python 3.12 and Git 2.56.1 using synthetic data.

For real repositories, authorize access, use complete trusted local copies,
avoid sharing sensitive ref names or hashes, and compare size-policy findings
separately from ref identity. RefLedger does not fetch, push, or rewrite history.
