# Security Policy

## Supported Versions

Security fixes are maintained on the default branch (`main`):

| Branch / Version | Supported |
| --- | --- |
| `main` (latest) | Yes |
| Older snapshots / forks | No |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities, exposed secrets, or sensitive operational findings through public GitHub issues or pull requests.

Instead, report them privately via **GitHub Security Advisories** (`Security` -> `Advisories` -> `Report a vulnerability` in this repository).

Please include:

- A concise description of the issue and affected file(s) or script(s).
- Minimal reproduction steps or proof of concept.
- Potential impact (e.g., command injection, path traversal, unintended file/symlink overwrite, secret leakage).

## Response Targets

- **Initial acknowledgement**: within **72 hours**.
- **Triage & remediation plan**: communicated in the private advisory thread once confirmed.
- **Disclosure**: coordinated after a fix is merged to `main`.

## Security Scope Notes

- Scripts in `scripts/` and `skills/*/scripts/` execute locally under the user's shell/Python/Node runtime. Always review untrusted inputs before passing them to CLI helpers.
- Do not commit credentials, tokens, local absolute user paths, or proprietary internal domains. Use `.gate-denylist.local.txt` (gitignored) for optional local-only pattern blocking.
