<!-- Release PR: integration branch -> master. This text is the release plan; no separate plan document or plan PR.
     The repository is PUBLIC: no shop figures, customer or dealer data, file contents, screenshots of records or secrets. -->

## Release <YYYY-MM-DD>: <title>

**Released code**: integration branch at `<commit>`. **In production now**: `<commit>`.

### What changes for the shop
-

### Migration and settings
- Database revision: `<from>` → `<to>`, or "no migration".
- New permissions, packages, settings: none / list.

### Checks
- [ ] CI gate green on this pull request (run: )
- [ ] Owner acceptance on a scratch copy (what was tried):
- [ ] Not tested:

### After the merge, each with the owner's own approval (docs/DEVELOPMENT_WORKFLOW.md §10)
- [ ] Update of the shop application
- [ ] Migration (only if there is one)
- Screens to open after the restart, nothing saved:
- Way back: code `<commit>`; database: none needed / verified backup
