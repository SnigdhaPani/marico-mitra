import os
import time

# Calling windows, call IDs, order timestamps and "today" are in India time, wherever the server runs.
os.environ["TZ"] = os.environ.get("APP_TZ", "Asia/Kolkata")
if hasattr(time, "tzset"):
    time.tzset()
