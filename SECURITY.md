# Security

lexicon-companion is a single-user, self-hosted app. v0.1 has **no sign-in**: anyone
who can reach its port can read and change the data. By default it listens only on
`127.0.0.1`. Only expose it on a network you trust (home Wi-Fi, Tailscale), never
directly on the open internet.

What the app does to keep your data safe:
- Text you save is always shown as text, never run as HTML or script.
- CSV exports neutralise cells that a spreadsheet would run as a formula.
- The only outgoing request is a dictionary lookup containing just the word.

## Reporting a problem

Please report security issues privately via GitHub's
[security advisories](https://github.com/Kishanr7/lexicon-companion/security/advisories/new)
rather than a public issue.
