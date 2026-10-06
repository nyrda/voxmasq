# Security Policy

Voxmasq handles microphone audio, speech transcripts, API credentials, and a
private control socket. Security reports should be handled privately.

## Reporting a Vulnerability

Do not open a public issue for security-sensitive bugs.

Report vulnerabilities privately through
[GitHub's private vulnerability reporting](https://github.com/nyrda/voxmasq/security/advisories/new)
or by email to `nyrda@keymasq.tools`.

Include:

- affected version or commit
- impacted component (daemon, backend, credentials, socket, packaging)
- reproduction steps
- expected impact
- whether the issue requires local access or an unlocked session

Do not include API keys, audio, or transcripts in the report.

## Scope

Security-sensitive areas include:

- API credential storage, file permissions, and environment handling
- the private control socket and single-instance lock
- the Keymasq session connection and tracked playback ownership
- transcript privacy in logs, notifications, and status output
- the native worker pipe protocol and process ownership
