# Security policy

Only the latest released version is intended to receive fixes. This initial release candidate has not undergone independent security testing.

Report suspected vulnerabilities privately using GitHub's private vulnerability reporting when enabled. If unavailable, open a minimal issue requesting a private channel; do not publish proof-of-concept secrets or sensitive repository data.

Never share snapshots from private repositories without authorization. Although reports omit paths and contents, ref names and object IDs may identify internal information. Review before sharing.

Threat model: trusted Git executable and local repository configuration, no network operations, no shell invocation, no checkout or history changes. RefLedger does not sandbox Git, provide complete integrity checks, or validate report provenance. Use resource-isolated disposable copies for unfamiliar repositories.

The built-in security regression check detects a limited set of risky implementation patterns and workflow misconfigurations; it is not an external vulnerability or malware audit.
