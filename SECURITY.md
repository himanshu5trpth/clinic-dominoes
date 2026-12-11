# Security Policy

## Scope and Clinical Safety

This repository ships synthetic fixtures and read-only or internal draft-only operational tooling.

- **Never commit, paste, or upload real Protected Health Information (PHI)** into issues, pull requests, logs, telemetry, or demo fixtures.
- **Never point this tool at unapproved consumer AI endpoints with real patient records.**
- All clinical, billing, legal, and disclosure decisions remain with authorized human clinicians and institutional governance teams.
- Incoming narratives, faxes, and external documents are treated as **untrusted data**. Embedded instruction strings are neutralized and never authorize tool calls or writes.

## Reporting a Vulnerability

Please open a private security advisory on GitHub or contact the maintainer directly. Do not include patient data, live EHR credentials, or sensitive endpoint URLs in public reports.
