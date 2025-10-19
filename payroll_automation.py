"""Automation script replicating the Make.com payroll scenario in Python.

This script executes the following high-level flow:

1. Ensure the automation only runs on the 1st and 16th day of the month.
2. Determine the relevant pay period and its start/end dates.
3. Fetch active users from Harvest, then get detailed user profiles.
4. Retrieve each user's time entries for the pay period and sum total hours.
5. Create draft PandaDoc invoices for users who logged billable hours.

Environment variables control API credentials and configuration:

- HARVEST_ACCOUNT_ID: Harvest account ID header (Harvest-Account-Id)
- HARVEST_ACCESS_TOKEN: Harvest personal access token
- PANDADOC_API_KEY: PandaDoc API key for Authorization bearer token
- PANDADOC_TEMPLATE_ID: PandaDoc template to use for documents
- PANDADOC_SENDER_EMAIL: Sender email token value (defaults to info@1secondcopy.com)
- PANDADOC_FOLDER_UUID: Optional folder to save documents in PandaDoc

The script is safe to run daily. It silently exits when the current date is not a
processing day or when users have no logged time during the pay period.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import sys
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

import requests


HARVEST_API_BASE = "https://api.harvestapp.com/v2"
PANDADOC_API_BASE = "https://api.pandadoc.com/public/v1"


def _env(name: str, default: Optional[str] = None) -> str:
    value = os.getenv(name, default)
    if value is None:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


@dataclass
class HarvestConfig:
    account_id: str
    access_token: str


class HarvestClient:
    def __init__(self, config: HarvestConfig) -> None:
        self.config = config
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Harvest-Account-Id": config.account_id,
                "Authorization": f"Bearer {config.access_token}",
                "User-Agent": "Hourly-Payroll-Agent/1.0",
            }
        )

    def get_active_users(self) -> Iterable[Dict[str, Any]]:
        url = f"{HARVEST_API_BASE}/users"
        params = {"is_active": True, "per_page": 100}
        while url:
            response = self.session.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
            for user in payload.get("users", []):
                yield user
            url = payload.get("links", {}).get("next")
            params = None  # pagination uses the provided next URL

    def get_user(self, user_id: int) -> Dict[str, Any]:
        response = self.session.get(f"{HARVEST_API_BASE}/users/{user_id}")
        response.raise_for_status()
        return response.json()

    def get_time_entries(
        self, *, user_id: int, start_date: dt.date, end_date: dt.date
    ) -> List[Dict[str, Any]]:
        url = f"{HARVEST_API_BASE}/time_entries"
        params = {
            "user_id": user_id,
            "from": start_date.isoformat(),
            "to": end_date.isoformat(),
            "per_page": 100,
        }
        entries: List[Dict[str, Any]] = []
        while url:
            response = self.session.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
            entries.extend(payload.get("time_entries", []))
            url = payload.get("links", {}).get("next")
            params = None
        return entries


@dataclass
class PandaDocConfig:
    api_key: str
    template_id: str
    sender_email: str
    folder_uuid: Optional[str] = None


class PandaDocClient:
    def __init__(self, config: PandaDocConfig) -> None:
        self.config = config
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"API-Key {config.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "Hourly-Payroll-Agent/1.0",
            }
        )

    def create_invoice_document(
        self,
        *,
        user: Dict[str, Any],
        total_hours: float,
    ) -> Dict[str, Any]:
        display_date = dt.date.today().strftime("%B %d")
        payload = {
            "name": f"{user['first_name']} {user['last_name']} Invoice [{display_date}]",
            "template_uuid": self.config.template_id,
            "send": False,
            "folder_uuid": self.config.folder_uuid,
            "tokens": {
                "Date": dt.date.today().isoformat(),
                "DueDate": (dt.date.today() + dt.timedelta(days=7)).isoformat(),
                "FromName": f"{user['first_name']} {user['last_name']}",
                "FromEmail": user.get("email"),
                "InvoiceNo": dt.datetime.now().strftime("%s")[:5],
                "Client.Email": user.get("email"),
                "Sender.Email": self.config.sender_email,
            },
            "pricing_tables": [
                {
                    "name": "Pricing Table 1",
                    "options": {
                        "currency": "USD",
                        "discount": "0",
                    },
                    "sections": [
                        {
                            "title": "Pricing Section",
                            "default": True,
                            "rows": [
                                {
                                    "data": {
                                        "name": "Content Writing Services",
                                        "qty": total_hours,
                                        "price": user.get("cost_rate", 0) or 0,
                                        "tax": "0",
                                        "discount": "0",
                                    },
                                    "options": {
                                        "optional": False,
                                        "qty_editable": False,
                                        "optional_selected": False,
                                    },
                                }
                            ],
                        }
                    ],
                }
            ],
        }

        response = self.session.post(f"{PANDADOC_API_BASE}/documents", json=payload)
        response.raise_for_status()
        return response.json()


def is_processing_day(today: dt.date) -> bool:
    return today.day in {1, 16}


def calculate_pay_period(today: dt.date) -> tuple[dt.date, dt.date]:
    if not is_processing_day(today):
        raise ValueError("Pay period can only be calculated on the 1st or 16th")

    yesterday = today - dt.timedelta(days=1)
    if today.day == 16:
        start = today.replace(day=1)
    else:  # today.day == 1
        first_of_month = today.replace(day=1)
        previous_month_end = first_of_month - dt.timedelta(days=1)
        start = previous_month_end.replace(day=16)
        yesterday = previous_month_end
    return start, yesterday


def sum_hours(entries: Iterable[Dict[str, Any]]) -> float:
    total = 0.0
    for entry in entries:
        hours = entry.get("hours", 0) or 0
        total += float(hours)
    return round(total, 2)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    today = dt.date.today()

    if not is_processing_day(today):
        logging.info("Today (%s) is not a processing day; exiting.", today)
        return 0

    pay_period_start, pay_period_end = calculate_pay_period(today)
    logging.info(
        "Processing pay period from %s to %s", pay_period_start, pay_period_end
    )

    try:
        harvest_config = HarvestConfig(
            account_id=_env("HARVEST_ACCOUNT_ID"),
            access_token=_env("HARVEST_ACCESS_TOKEN"),
        )
        pandadoc_config = PandaDocConfig(
            api_key=_env("PANDADOC_API_KEY"),
            template_id=_env("PANDADOC_TEMPLATE_ID"),
            sender_email=_env("PANDADOC_SENDER_EMAIL", "info@1secondcopy.com"),
            folder_uuid=os.getenv("PANDADOC_FOLDER_UUID"),
        )
    except RuntimeError as exc:
        logging.error(str(exc))
        return 1

    harvest = HarvestClient(harvest_config)
    pandadoc = PandaDocClient(pandadoc_config)

    documents_created = 0
    for user_summary in harvest.get_active_users():
        user_id = user_summary.get("id")
        if user_id is None:
            continue
        user = harvest.get_user(user_id)
        time_entries = harvest.get_time_entries(
            user_id=user_id, start_date=pay_period_start, end_date=pay_period_end
        )
        total_hours = sum_hours(time_entries)
        logging.info(
            "User %s %s logged %.2f hours",
            user.get("first_name"),
            user.get("last_name"),
            total_hours,
        )
        if total_hours <= 0:
            continue

        document = pandadoc.create_invoice_document(
            user=user, total_hours=total_hours
        )
        documents_created += 1
        logging.info(
            "Created PandaDoc document %s for user %s",
            document.get("id"),
            user_id,
        )

    logging.info("Created %d PandaDoc draft documents", documents_created)
    return 0


if __name__ == "__main__":
    sys.exit(main())
