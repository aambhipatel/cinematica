# Assumptions

- CineAgent lives in cineagent/ inside an existing Cinematica checkout. Run commands there. The parent app and its in-progress edits are independent.
- No OpenClaw CLI, pip distribution, project docs or WhatsApp integration found. Agent.handle is the adapter boundary. Telegram is the external channel.
- Use a Python 3.11+ virtual environment. Install the optional local model separately so CI and the synthetic demo can run without model downloads.
- Only the project .env is automatically loaded. Keys stay outside Git.
