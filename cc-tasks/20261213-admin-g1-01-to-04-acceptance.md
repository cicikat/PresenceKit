# Admin audit G1: local acceptance for cards 01–04

- Overnight backend batch: product 293f4c7d; evidence a2e0cb5b.
- Checked branch review/admin-p0: 305410caed88f2d859145e34a84816c06639c12c. Product and test merge is 4c3bbb7c. The two subsequent merges add the per-card after evidence only.
- Card 01 d4df00e4; 02 ba819c7d; 03 c7625655; 04 397350a6. The combined helper retains 02's persisted-but-not-applied header. The merged assets preserve both permission-preview and the editor binding API; combined fragment version is admin-g1-020304-20261213.
- Independent: 50 combined acceptance tests; 104 config persistence and PK24 tests; 21 architecture/i18n tests passed. Card 02 Chromium 47 checks and card 03 Chromium 51 checks passed. Card 04 10 actual browser checks at 1440, 480 and 360 passed in the bundled Chromium, using the same fixtures. Installed Edge did not launch in the sandbox; the separate card 04 checkout recorded its own successful Edge run.
- PK17 Chromium save/scroll/focus/avatars verified at 1440 and 480 (7454->7454 and 12680->12680; one PUT + one GET). Node smoke uses the project Python venv's playwright-core alias offline without adding a production dependency.
- Synthetic fixtures only. No provider calls, production config, push or deployment. Known independent broad-suite baseline failures are documented under each card and not classified as successes.
- Cards 05/06 and 07 may now implement against 305410ca in separate clones. No approval to begin G2 before full local G1 acceptance.
