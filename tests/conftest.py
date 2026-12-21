import os

# Before any budget_sms import: no app at import time, fixed zone and currency.
os.environ["BUDGET_SMS_AUTOSTART"] = "0"
os.environ.setdefault("BUDGET_TZ", "Europe/Skopje")
os.environ.setdefault("HOME_CURRENCY", "MKD")
