"""One-shot job for GitHub Actions (or any scheduler): send due reminders to every user, no server needed."""
import core

print("reminders sent:", core.run_reminders())
if core.now().day == 1:
    print("monthly digests sent:", core.run_digests())
