# Server, backup and recovery (ERP-DEV-099, checkpoint 9)

Approved by the owner on 2026-12-28 (hosting preferred: one Hostinger KVM 2 in India; copies: Amazon storage in Mumbai). **Nothing is
bought, installed or open on the internet.** Buying, the first start, GST and WhatsApp each need their own approval. Code: `deploy/`,
`app/core/screens.py`. Tests: `tests/test_server_package.py`; the whole life of a server: `.github/workflows/server.yml` (§6).

## 1. What runs

```
internet ── 443 ── gateway (Caddy: certificates, browser rules) ──┬── main:   app ── db ── backup ──┐
owner ── WireGuard ── ssh                                          └── second: app ── db ── backup ──┴── storage in Mumbai
```

- **One server, separate instances.** Each has its own version, database, uploaded files, secrets, backup and private network. One can be
  updated, stopped or recovered while the other works, and moved to its own server from its backup without a code change.
- **`app`**: screens, API, WhatsApp queue and PDF printer in one image, so all have one version. One process. Read-only, no rights.
- **`reports`**: the same image once more, in its own process with a lower share of the processor. The gateway sends it everything that only
  reads a report or the dashboard, so a long report never makes the counter wait. It has no WhatsApp queue.
- **`db`**: PostgreSQL 17.12, the same as on every computer, no address outside. Three users: `erp_owner` changes tables (updates only), `erp_app` works with records and can
  change no table or trigger, `erp_backup` copies.
- **`gateway`**: the only open ports, 80 and 443. It alone may say who a visitor is, so nobody can pretend to be another address.
- Memory, at most: for each instance database 1 GB, app 1.1 GB, reports 768 MB, backup 384 MB; gateway 192 MB: 6.7 GB in all,
  of the 8 GB of the server (2026-12-30; before it 7.9 GB). Used under load: §6.

## 2. A new server (after its purchase is approved)

1. Install the owner's SSH key, copy `deploy/` to `/opt/erp`, then `/opt/erp/deploy/erp prepare`: updates that install themselves (restart at
   04:00 when needed), firewall, Docker, no password login.
2. **Private connection** (WireGuard): keys made on each computer, never sent. When SSH works through it: `ufw delete allow OpenSSH`, then
   `ufw allow in on wg0 to any port 22`. `ADMIN_NETWORKS=["10.8.0.0/24"]` in `settings.env` additionally lets Admins log in only from there.
3. **Keys of the copies**, on the owner's computer, not on the server: `age-keygen -o opening.key`. The line `age1…` goes to the server; the
   file goes to two safe places. **Without it no copy can be opened, by anybody.**
4. `backup.env` for each instance (§4), then `erp gateway` and `VERSION=… BACKUP_SETTINGS=… erp new main <address>` and `erp new second <address> B`. The first
   Admin password is shown once. Copy the locked settings file it names to the place of the opening key.
5. Rehearse with made-up records, delete, start again. Before real work: one timed recovery of each instance on an empty server (§5).

## 3. Daily commands

| | |
|---|---|
| `erp status`, `erp check main` | What runs; last point, last tested copy |
| `erp update main <version>` | Stops the ERP, makes a point and a copy, notes the count and every sum of every table, upgrades, compares, starts. When anything differs or does not start it goes back by itself. 2–5 minutes |
| `erp back main` | The version from before the update, **with everything entered since**: the tables go back by the update's own way back, and the count and every sum of every table are compared. When the version before cannot hold a newer record it refuses, changes nothing and the ERP runs on; the fault is then corrected with a newer version |
| `erp back main as-before` | Only when the records themselves are damaged: also the records of before the update. The database as it was stays beside it under another name, nothing is deleted |
| `erp safe main` | Settings and secrets in one locked file, for the owner; after each change of a setting |
| `erp reset-admin main <name>` | No Admin can log in ([LOGIN_SAFETY](LOGIN_SAFETY.md) §4) |

An update that changes an old figure on purpose must say so in its release note; `erp update` refuses it.

## 4. Backup

**Every 5 minutes** the database marks a point, its change log is sent, then every new uploaded file, and last the point itself. A file is
always stored before the record that names it, so each complete point has all its files. **Every night** (Main 02:00, Second 03:00) a full copy
is made, sent, started in the backup container without a network address and compared with the database: every count, every sum, every file.
**Every month** a copy that needs no other part.

- Everything is locked on the server with the public half of the owner's key. The server cannot open its own copies, so a stolen server or
  storage password shows nobody the records. Therefore the nightly test uses the same copy *before* it is locked; that the stored copies open is
  proved by the timed recoveries (§5): before the start, then every three months.
- The storage key of the server may only add (`s3:PutObject`, `s3:AbortMultipartUpload`): it cannot read, delete or replace. Storage: versions
  on, lock 30 days (monthly copies 12 months), rules that remove `wal/`, `base/` and `points/` after 30 days. `files/` stay.
- `backup.env`: `STORE=store:<bucket>`, `MONTHLY_STORE=store:<bucket of the monthly copies>`, `AGE_RECIPIENT=age1…`, the `RCLONE_CONFIG_STORE_*`
  settings (type `s3`, provider `AWS`, region `ap-south-1`, key), `HEARTBEAT_URL`, `NIGHTLY_URL`. Never in GitHub.
- **Alarm from outside**: `HEARTBEAT_URL` is called only after a complete point; the watching service raises the alarm when it hears nothing for
  10 minutes. `NIGHTLY_URL` hears about the nightly and monthly copy, and about a disk that is 80 % full. The service also watches the web
  address and its certificate. It gets no data.

## 5. Recovery

Targets, to be proved by rehearsal: at most 15 minutes of work lost, back within 2 hours.

1. New server: §2 step 1. Unpack the locked settings file into `/srv/erp`.
2. `RESTORE_SETTINGS=<file with the reading key> erp restore main opening.key` (the newest point), or with a time in UTC: `… 20270115T0905`.
3. It refuses a place that already has a database, brings the records to exactly the point, puts the files back and looks for missing ones.
4. Point the web address to the new server. Compare the last bills with paper before anybody works. Remove the opening key from the server.

The other instance is not touched. A database of one instance does not start with the settings of the other.

## 6. Rehearsal and load test

`deploy/load/rehearsal.sh` runs on a throw-away GitHub machine, limited to 2 processors, with two instances and three years of made-up records:
what the internet sees, what the ERP's database user cannot do, first login, backup with its test, total loss and recovery of Main while Second
works, update, a broken update that is undone, **an update that is undone after more bills were made (none is lost, the next number goes on)**, the emergency
command, the memory of every container, and this load at both instances at the same time while a copy is made:

| | Limit (95 of 100) |
|---|---|
| 5 people, a bill every 20 seconds each | 1 second, no error |
| Lists and searches | 1 second |
| Yearly reports, one after another | 10 seconds |
| 3 invoice PDFs at once (one is printed at a time: the third is ready when three in a row are) | 10 seconds |

Measured on 2026-12-28 (both instances busy while a copy was made; seconds, 95 of 100). GitHub's machines differ from run to run:

| Run | Bill | Lists | Reports | Three PDFs | Result |
|---|---|---|---|---|---|
| 52347575154 | 0.5 | 0.6 | 2.4 | 5.1 | passed; Main came back in 34 seconds without a difference |
| the next one, slower machine | 0.7 | 1.04 | 4.1 | 8.8 | lists over the limit; since then a page sorts only the keys |
| 52355323964, first time | 0.8 | 0.6 | 2.6 | 7.4 | passed |
| 52355323964, repeated | 0.7 | 1.0 | 9.0 | 11.4 | three PDFs over the limit; since then the Stock report takes half the time |

The results after that are in pull request 95. The memory is looked at every two seconds during the load: what a program itself holds
must stay under 85 % of its limit, and none may have been stopped or started again for want of memory.
Measured on 2026-12-30 with both at work and a nightly copy (run 52611179607): database 459 of 1,024 MB, app 541 of 1,152 MB, reports 369 of
768 MB, every speed limit kept; the test of the nightly copy needed 242 of its
256 MB. It has 384 MB now and compares the tables one after another, without compiling the request (`jit`).

**The CI gate waits for this rehearsal** when something a server is made of changes, and for every release ([DEVELOPMENT_WORKFLOW.md §8](DEVELOPMENT_WORKFLOW.md)).

The rehearsal also prints the slowest requests and the most expensive database requests (`pg_stat_statements`, in the database `postgres`).

A GitHub machine is not the server to be bought, so the same script runs there once more before real records exist; a server that misses a limit
is not used.

## 7. What this does not do

No published version yet: the images are built and checked for known weaknesses by the rehearsal, but nothing uploads them. The step that
publishes an approved version comes with the first release to a server. No second server that takes over by itself. The purchase of the server, storage, domain and watching service, and everything in §2, is still to be approved and done.
