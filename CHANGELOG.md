# Changelog

## 2.1.0-rc3 - 18 December 2026

Corrective release from a full code review of rc2. Every defect below was reproduced against
unmodified rc2 before it was fixed. The 17 new regression tests in `tests/test_rc3_fixes.py`
all fail on rc2 and all pass in rc3. No schema change and no new dependency.

### Server

- **A disabled workspace owner could never be removed.** The last-owner check counted active
  owners but ignored whether the person being removed was one of them, so removing a disabled
  owner returned 409. Disabling an already-disabled admin or owner also returned 409.
- **Huge numbers caused HTTP 500.** `?before=` on the activity log and revision numbers above
  SQLite's 64-bit limit raised `OverflowError`. They are now validated and return 422.
  `before=0` is rejected instead of silently meaning "no filter".
- **Blank names were saved.** A workspace, project, account, job or schedule named only with
  spaces passed validation and was stored empty. Names are now trimmed and blank names rejected.
- **Replaying a job submission could return 404.** Re-sending the same job with the same
  Idempotency-Key after its source file was deleted failed instead of returning the stored job.
- **Retrying a job with its own key did nothing.** The retry silently returned the old failed
  job. It now returns 409 and asks for a new key.
- **Users waiting to enrol in required two-step verification could not sign out other sessions.**
  Listing sessions was allowed but revoking one returned 403.
- **Timed-out sessions were listed as active** in Account security.
- **IPv6 and mixed-case origins.** `DATAFORGE_ORIGIN=http://[::1]:8080` rejected every request,
  and an origin written with capitals or a default port (`https://X.com:443`) blocked every write
  as cross-origin. Origins are now normalised the way browsers send them.
- **A full queue permanently paused schedules.** When a workspace had 100 queued jobs, a due
  schedule was disabled. It now skips that run and tries again at the next interval.
- **Enabling an unapproved pipeline schedule looked successful** and was then paused silently by
  the worker. Approval is now checked when the schedule is enabled.
- **Notifications could retry forever** if the process stopped mid-send every time. Expired
  sends now respect the same six-attempt limit.
- `cli prune --apply` no longer writes "Output removed" onto jobs that never had output.

### Pipelines and the job runner

- **Malformed node settings caused HTTP 500.** A joiner, sorter, expression, aggregator, router
  or source whose settings had the wrong shape crashed the compiler. It now returns a 422 that
  names the node and the setting.
- **Sort order was lost unless the Sorter fed the target directly.** For example Source → Sorter
  → Joiner → Preview (limit 2) returned the wrong top rows. Order is now carried through filters,
  expressions, routers and the joiner's master side; if a sorted column is removed, the compiler
  warns.
- **Typed CSV parsing was looser than documented.** Number columns accepted `1_000` and non-Latin
  digits; integer columns accepted non-Latin digits. Timestamps were stored as typed, so
  `20240101T0900` sorted after `2024-01-01 10:00`. Timestamps are now stored in one canonical form.
- **Clearer errors.** A bad value now names its row and column, and a query stopped by the time
  or work limit says so instead of SQLite's bare "interrupted".

### Web interface and designer

- After changing your own role, or when a different user signed in on the same page, the wrong
  page could load and stay on "Loading workspace…".
- Success messages now clear after a few seconds and when you change page or sign out.
- Buttons are disabled while their request runs, so a double click no longer creates two
  workspaces, projects, files, accounts, schedules or retries.
- Closing the recovery-codes dialog with Esc or Close now refreshes your account state.
- Changing your password or turning off two-step verification shows a message on the sign-in screen.
- The schedule interval is checked before sending (whole minutes, 1 to 43,200).
- The Operations page shows the real build version instead of a hard-coded "2.1 RC1".
- The Team designer no longer asks "Leave site?" right after a successful publish, and its
  overview no longer calls it a single-user pilot.
- The designer reports a non-JSON proxy error with its HTTP status instead of a parse error.

### Verification

See `evidence/rc3/` and `TEST_REPORT.md`. Browser-driven suites (team UI, business UI, designer
bridge, browser-origin gate) were not re-run for rc3 because no browser was available in the
build environment; run `python scripts/check_all.py --origin` before deploying.

## 2.1.0-rc2 - 23 November 2026

Re-qualification of rc1 on a clean install from PyPI with the patched FastAPI, a full
dependency audit and a working Chromium origin gate. Each defect below was reproduced
against the unmodified rc1 code before it was fixed. The new regression tests in
`tests/test_rc2_fixes.py` were run against rc1: 11 of the 13 fail there and all pass in rc2.
The other two are coverage that rc1 already satisfied: the first passing preflight, and one
malformed-file variant rc1 already rejected.

### Security and availability

- **Dependency bound forced a vulnerable cryptography release.** `requirements.txt` capped
  `cryptography<48`, so every install resolved to 47.x, which has GHSA-537c-gmf6-5ccf,
  PYSEC-2026-3552, PYSEC-2026-3553 and PYSEC-2026-3554. It now requires `>=50.0.0,<51`.
  `pip-audit` over the resolved rc2 environment reports no known vulnerabilities.
- **Successful sign-ins consumed the brute-force budget.** Ten correct sign-ins to one account
  within 15 minutes locked that account out. Only failed attempts are now counted; failures
  made before a success still count.
- **Organization-wide sign-in lockout behind the reverse proxy.** The shipped Caddy template
  stripped `X-Forwarded-For` and the API ran with proxy headers off. Every user therefore
  shared the proxy's address, and about 60 sign-ins per 15 minutes across the organization
  returned HTTP 429 to everyone. The same shared bucket applied to password-recovery and
  SSO-start throttles.
  - New `DATAFORGE_TRUSTED_PROXIES` setting: exact IP addresses or networks only. Wildcards
    and host names are rejected, so clients cannot choose their own address.
  - `X-Forwarded-For` is read only from those addresses.
  - The Caddy template now forwards the real client address.
  - Production preflight has a new `client_addresses` gate requiring the setting.

### Fail-closed behavior

- **Preflight crashed on a malformed qualification file.** An entry like
  `{"browser_origin": "approved"}`, a bare string or a JSON array raised `AttributeError`
  instead of reporting "not ready". These now fail the `deployment_qualification` gate.
- **Unclear error when the query sandbox hit a resource limit.** A runner killed by its CPU or
  memory limit leaves no report. Users saw `Execution failed: Expecting value: line 1 column 1`;
  the job now fails with an explicit resource-limit message.

### Test and release tooling

- `tests/designer_bridge.py` hard-coded `/usr/bin/chromium` and `--no-sandbox` instead of the
  shared `launch_browser` helper. It failed on any host without that exact path. Its results
  file also had no overall status, so a crashed run looked like a clean partial run; it now
  records `PASS`/`FAIL`.
- First test of a fully configured production preflight that passes, so the go-live path
  itself is exercised.
- Cookie clearing after a password change now uses the same attributes the cookie was set with.
- Repository-ready: `studio/.gitignore` no longer drops the two checksummed studio evidence logs,
  and a root `.gitattributes` keeps LF line endings so `SHA256SUMS.release` verifies in any clone.
- `pip` is upgraded before dependency installation in the README and Dockerfile. pip 24.0 has
  its own advisories.

### Documentation

- Deployment, operations, security, dependency and readiness documents updated for the
  above.
- The single-owner approval-policy limitation is now documented in `docs/PIPELINES.md`.
- rc1 evidence is preserved unchanged under `evidence/rc1/`.

### Unchanged

- The API schema is unchanged apart from the version string; `docs/openapi.json` was
  regenerated and compared.
- No database migration is required; the schema version is still 2.
- Upgrading from rc1: install the new requirements and set `DATAFORGE_TRUSTED_PROXIES`.
  Remove `header_up -X-Forwarded-For` from an existing Caddyfile.
