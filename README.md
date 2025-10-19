# Hourly-Payroll-Agent

Python automation that mirrors the Make.com "Payroll" scenario for hourly contractors.

## Requirements

- Python 3.10+
- `requests` library (`pip install requests`)
- Environment variables for Harvest and PandaDoc API access:
  - `HARVEST_ACCOUNT_ID`
  - `HARVEST_ACCESS_TOKEN`
  - `PANDADOC_API_KEY`
  - `PANDADOC_TEMPLATE_ID`
  - `PANDADOC_SENDER_EMAIL` (optional, defaults to `info@1secondcopy.com`)
  - `PANDADOC_FOLDER_UUID` (optional)

## Usage

Run the automation once per day (for example via cron). The script automatically exits
without API calls unless the current date is the 1st or 16th of the month.

```bash
python payroll_automation.py
```

On processing days the script:

1. Determines the appropriate pay period (1st–15th or 16th–end of previous month).
2. Retrieves all active Harvest users and fetches their detailed profiles.
3. Collects each user's time entries in the pay period and sums the hours worked.
4. Creates a PandaDoc draft invoice for each user with logged hours, mapping tokens and
   populating a pricing table with the hour total and cost rate.

The script logs its progress and reports how many draft documents were generated.
