# Registry publishing (maintainers)

The registry candidate is 0.1.2rc1, a PEP 440 prerelease. The previously published
v0.1.1 GitHub release remains available; it has not been uploaded to PyPI.

Before the first upload:

1. Confirm the `refledger` name is available and that you have a verified PyPI
   account with two-factor authentication. Do not disclose passwords, OTPs,
   recovery codes or API tokens in issues, chats or source files.
2. In the repository's GitHub Environments settings, create `pypi` and restrict
   deployments to the `main` branch. This project uses public repository runners.
3. In [PyPI Trusted Publishing](https://pypi.org/manage/account/publishing/),
   register a pending GitHub publisher with project `refledger`, owner
   `Rk99599`, repository `RefLedger`, workflow filename `pypi.yml`, and
   environment `pypi`. Pending publishers do not reserve a name.
4. After reviewing the exact main commit and successful CI, run **PyPI candidate
   publication** in GitHub Actions on `main` with **publish = false** first.
   Verify the package, test results and build artifact. No PyPI upload occurs.
5. Only after verification and authorized account configuration, rerun on the
   exact same main commit with **publish = true**. The separate publish job uses
   the official pinned PyPA action and a scoped short-lived OIDC identity, not
   a stored API token. If the name is unavailable or authorization fails, stop;
   do not retry under another owner's project or guess credentials.
6. Verify the exact project URL, version and file SHA-256 digests on PyPI.
   Install the explicit prerelease into a clean virtual environment, run
   `refledger --version`, and verify `refledger validate` against synthetic
   snapshots. Do not claim successful publication until verified.

This workflow is manually dispatched only. The upload job has no source
checkout or general repository write permission. A new release requires
reviewing and updating the version guard intentionally. See [PyPI documentation](https://docs.pypi.org/trusted-publishers/).
