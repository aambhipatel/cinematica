# Assumptions

- CineAgent lives in cineagent/ inside an existing Cinematica checkout. Run commands there. The parent app and its in-progress edits are independent.
- No OpenClaw CLI, pip distribution, project docs or WhatsApp integration found. Agent.handle is the adapter boundary. The six-phase version uses a local CLI.
- Use a Python 3.11+ virtual environment. Install the optional local model separately so CI and the synthetic demo can run without model downloads.
- Only the project .env is automatically loaded. Keys stay outside Git.
- The revised six-phase brief and AGENTS.md govern this build. Local MiniLM is the only learned embedding backend. Explicit offline test doubles are available for machines without model weights.
- Follow-ups replace named filter fields. A new standalone search resets them. After and before are exclusive. Early, mid and late decades use years 0–3, 4–6 and 7–9 respectively.
- The mock mailer stores delivery as a SQLite state change. Local session names separate histories but provide no authentication. Do not expose the database to untrusted users.
- The optional real catalog was built separately with explicitly selected parent credentials and a converted copy of the existing Oscar export. Reproducing the synthetic demo requires neither.
