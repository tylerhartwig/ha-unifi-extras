---
name: unifi-upgrade-check
description: Confirm the undocumented UniFi endpoints still work after a console or UniFi Network upgrade, and repair the integration if they changed. Use after an upgrade, or when one of its features goes unavailable or stops reacting.
---

# Check after a UniFi upgrade

1. `.venv/bin/python scripts/verify.py` (read-only, about 80 s, downloads 30 MB). It runs the offline tests, then
   `pytest -m live`, which tests every assumption: fields, units, direction, order, app ids, and the whole
   integration with real data. Details go to `captures/verify.txt` (private).
   - **0:** everything holds. **1:** an assumption failed.
   - **3:** could not tell: network, login, certificate, or too many logins (HTTP 429; wait two minutes). A new
     certificate can be a normal part of an update, but ask the user to confirm it before pinning it
     (`probe.py pin`).
   - Skipped tests had nothing to judge by, such as an empty log. That is not a pass.
2. For missing or changed fields, `scripts/probe.py check -v` compares with the closest tested version.
3. If something broke, use the README's sensor table to see what is affected, then the `unifi-reverse-engineer`
   skill to find the new form. **Keep the old version working:**
   - Add an entry in `endpoints.py` with `since="<first version known to have it>"`, and keep the old one.
   - Make the new layout the one the code uses, and give the old entry an `adapt` that converts to it.
   - Add a test with invented data for both layouts, like `two_layouts` in `tests/test_versions.py`.
   - A wrong assumption gets corrected in the code and its live test. Never loosen a test just to pass.
4. Refresh app names: `scripts/ui_code.py fetch`, then `scripts/ui_code.py apps`. It reports what changed.
5. When `verify.py` passes, run `scripts/probe.py learn`, add the version to `TESTED_VERSIONS`, review the diff
   for private data, and raise the version in `manifest.json`.

A new assumption in the code needs a live test in `tests/test_live.py`; otherwise an update can break it unnoticed.
