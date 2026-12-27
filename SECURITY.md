# Security and privacy

SIFT is a local research prototype, not a hardened public service.

- Run it on loopback (127.0.0.1) by default. Before any public deployment, add authentication, user isolation, rate and resource limits, restricted outbound connections, and isolation for HTML/PDF/browser parsing.
- Keep `.env`, credentials, session cookies, private benchmark resume handles, local databases and logs outside version control.
- Live search may send queries to external providers and page requests to source websites. Do not submit confidential data as queries.
- Redis and SQLite can cache retrieved pages and derived evidence. Treat caches as potentially sensitive; do not share them. Only access authenticated sources with explicit authorization.
- Treat retrieved web content as untrusted; detection of suspicious text and hidden content is heuristic, not a complete security boundary.

For publication, review the full Git history for previously committed secrets, private data and third-party materials. Rotate any exposed credentials. Keep benchmark materials private unless their organizers allow redistribution, and agree as a team on licensing before permitting reuse.

For issues, contact the repository maintainers privately rather than posting secrets or exploitable details in public issues.
