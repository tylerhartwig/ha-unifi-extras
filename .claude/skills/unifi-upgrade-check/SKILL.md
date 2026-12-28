---
name: unifi-upgrade-check
description: Confirm the undocumented UniFi endpoints still work after a console or UniFi Network upgrade, and repair the integration if they changed. Use after an upgrade, or when one of its features goes unavailable or stops reacting.
---

# Check after a UniFi upgrade

1. `.venv/bin/python scripts/probe.py check` (read-only). `pytest -m live -s` does the same and also loads the
   whole integration with real data in a throwaway Home Assistant, printing every sensor.
2. Read the result:
   - **OK (0):** needed fields are present with the same types. Notes about other fields are harmless.
   - **BROKEN (1):** an endpoint is gone, or a needed field is missing or changed type.
   - **INCONCLUSIVE (2):** no contract, or an empty list. This is not a pass. Repeat it when there
     is data to see (for app activity, while a known app is in use).
   - **Error (3):** login, certificate or network problem. A changed certificate can be a normal part of
     an upgrade, but ask the user to confirm it before pinning the new one (`probe.py pin`).
3. **Matching fields don't prove matching meaning.** Units, delay or app names can change silently.
   After a major upgrade, also try each sensor in the README's table for real, such as
   starting a known app and seeing it reported.
4. If broken, use the README's tables to see what is affected, then use the `unifi-reverse-engineer` skill to find the replacement. Don't run `learn` just to make
   the check pass: fix the code first, then learn, then run the full tests.
5. Refresh app names: `scripts/ui_code.py fetch`, then `scripts/ui_code.py apps`. It reports what changed.
6. If all is well on the new version, run `learn` for each contract to record it, and review the diff.
