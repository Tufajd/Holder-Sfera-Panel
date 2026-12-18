# Security

Holder Sfera is a local control panel for Telegram accounts. It stores high-value secrets: Telegram session keys, the notification bot token, proxy credentials and the storage password. Treat the database file and `.env` like the keys to the accounts themselves. Russian version: [SECURITY.md](SECURITY.md).

## What counts as a secret

- Telethon session strings and the contents of `.session` files;
- the local passcode of Telegram Desktop (TData `passcode`);
- `api_hash`, the storage password, the panel token and the bot token;
- MTProxy secrets and proxy passwords;
- login codes and `phone_code_hash`.

Secrets never reach the logs, diagnostics, metrics or notifications: the log redacts fields by name and masks long hex/base64 values, reports are scrubbed twice, and `passcode` and `api_hash` are kept out of job statuses.

## Reporting a vulnerability

Do not open a public issue with exploitation details. Contact the repository owner privately (the contact is listed on the repository profile) and include:

- the version (`v1.0-beta`, shown on the diagnostics page);
- reproduction steps;
- impact (session leak, auth bypass, remote code execution);
- when needed, a minimal PoC without real secrets.

## Operational recommendations

- Keep the panel on loopback, or behind a tunnel with token login enabled.
- Do not publish `.holder` archives, `.env`, `database/`, `logs/` or `backups/`.
- Keep backups of the database: without the storage password the data cannot be recovered.
- Keep dependencies (`requirements.txt`) up to date and restart the panel after upgrades.
- Review diagnostic reports before sharing them, even though they are anonymized.

## Supported versions

Security fixes are released for the current `1.0.x` branch. Older beta builds may not receive fixes.
