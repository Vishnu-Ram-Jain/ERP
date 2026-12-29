# Login safety (ERP-DEV-099, checkpoint 8)

Approved by the owner on 2026-12-28. Not released. Code: `backend/app/auth/`, `app/core/start_check.py`,
`frontend/src/features/auth/`, `src/core/api.ts`. Tests: `tests/test_login_safety.py`, `tests/test_login_migration.py`,
`frontend/tests/loginRules.test.ts`. Migration `e2b7f4c9a1d6`.

## 1. Two sets of rules

`ENVIRONMENT=production` (a server on the internet) switches the strict rules on. A development computer keeps short passwords and
the choice of a second step, so nobody is locked out by an update.

| | Development computer | Server |
|---|---|---|
| Second step | a choice | compulsory for Admin, Accountant and everybody with `branch:all` or `report:all_branches`; nothing else opens before |
| Password | 6 characters | 10 with the second step, 15 without it. A shorter one from before must be changed at the next login |
| First Admin password | from `.env` | random, shown once by the setup, changed at the first login |
| Cookies | `session_<port>` | `__Host-session`: only HTTPS, only this exact address |
| Login and renewal | from any page | only from `PUBLIC_URL` (Origin header) |
| API help pages, CORS | on | off |

**The server refuses to start** when `SECRET_KEY` is the example or shorter than 32 characters, `PUBLIC_URL` is not an `https://`
address, `INSTANCE_UID` or `SECOND_STEP_KEYS` is missing, or an Admin still has the default password.

Always, on both: the growing wait, the list of logins, ending a login at once, and the instance in each token.

## 2. Logging in

1. **Password.** A wrong one, or a name that does not exist, gets the same answer in about the same time.
2. **Code of the phone app** (RFC 6238, 6 digits, 30 seconds; one code earlier or later is accepted), when the second step is on. Each
   code works once. Or a **recovery code**: ten, shown once, each works once.
3. The server writes the login in `login_sessions` and gives a short token (60 minutes) to the page's memory and a long one to a cookie
   that page scripts cannot read. The long one changes at every renewal; an old one used again more than a minute later ends the login.

A login ends after 12 hours without use (also when a page stays open untouched) or 7 days in all. **At once**, on every device: log out,
new password, employee left, login switched off, second step reset, ended by an Admin. A permission or branch taken away works at the
next click. A token names its instance; another instance refuses it, even with the same key.

## 3. Wrong tries: a wait, never a lock (`attempts.py`)

- Five wrong tries are free; then 30 seconds, 1, 2, 5 and at most 15 minutes after each further one. A right one ends the count.
- A computer where the person has logged in before has its own count: guesses from elsewhere do not slow the counter.
- More than 20 wrong tries in an hour from one address slow that address for every name (not a known computer).
- Each try is written before the password is compared, so many at the same moment are all counted.
- The name typed is kept only as a fingerprint. Tries are removed after 90 days.

*Settings → Logins* (`user:manage`): who is logged in and where, wrong tries of 24 hours, *End the wait*, *Log out everywhere*. From 20
tries on, the page and the dashboard of the same people show an alert.

## 4. Lost phone

1. A recovery code. *Account menu → My login* then sets up the new phone or makes ten new codes.
2. No code left: another **Admin** uses *Settings → Logins → Lost phone*, with their own password and code. It is recorded.
3. No Admin can log in: on the server, `python -m app.auth.reset_admin <user name>`. It takes away the second step, shows a new password
   once, ends the person's logins and is recorded. It works only for an Admin.

Each instance needs two Admin logins, or one whose recovery codes are locked away.

## 5. Secrets

- The secret behind the codes is stored encrypted (AES-256-GCM, package `cryptography`). The key is `SECOND_STEP_KEYS` in the server
  settings, never in the database or beside its backup. A new key: `1:<old>,2:<new>`; each secret is written with the new one at the
  person's next login.
- Changing `SECRET_KEY` logs everybody out and makes the recovery codes unusable: make new ones afterwards.
- `ADMIN_NETWORKS` (empty at the start): an Admin can then log in only from those networks, i.e. over the private connection.
