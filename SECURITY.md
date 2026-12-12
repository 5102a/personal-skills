# Security Policy

## Supported Versions

Security fixes are maintained on the default branch (`main`):

| Branch / Version | Supported |
| --- | --- |
| `main` (latest) | Yes |
| Older snapshots / forks | No |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities, exposed secrets, or sensitive operational findings through public GitHub issues or pull requests.

Instead, report them privately using the [private vulnerability report form](https://github.com/5102a/personal-skills/security/advisories/new).

Please include:

- A concise description of the issue and affected file(s) or script(s).
- Minimal reproduction steps or proof of concept.
- Potential impact (e.g., command injection, path traversal, unintended file/symlink overwrite, secret leakage).

## Response Targets

The repository owner (@5102a) handles reports for the latest `main`. The target is a **human acknowledgement within 72 hours** of submission in the private advisory thread. An automated receipt does not count. Once confirmed, the maintainer shares the affected versions, next update and remediation plan there, then coordinates disclosure after the fix reaches `main`.

There is no designated backup responder. If 72 hours pass without a reply, follow up in the same private thread. Keep sensitive details out of public issues and pull requests. During an absence, a response may take longer.

### Maintainer checklist

- Check the [private advisory inbox](https://github.com/5102a/personal-skills/security/advisories) directly at least every 48 hours while on duty. Verify [security alert notifications](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository#configuring-notifications-for-private-vulnerability-reporting) separately. An enabled form alone cannot confirm delivery.
- Before a planned absence that could exceed the response window, arrange a handoff to an authorized responder who confirms access. If nobody can cover, post a temporary support notice here and update open threads privately. Keep the reporting channel open.
- On return, check overdue reports first, acknowledge each in its thread, record the next update and remove the temporary notice. Never publish a reporter's identity or private evidence in a status notice.

## Security Scope Notes

- Scripts in `scripts/` and `skills/*/*/scripts/` execute locally under the user's shell/Python/Node runtime. Always review untrusted inputs before passing them to CLI helpers.
- Do not commit credentials, tokens, local absolute user paths, or proprietary internal domains. Use `.gate-denylist.local.txt` (gitignored) for optional local-only pattern blocking.
