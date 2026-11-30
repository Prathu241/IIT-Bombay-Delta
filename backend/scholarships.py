import json
import os
import re
import hashlib
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import boto3
from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError

from ocr import reserve


def catalog():
    client = boto3.client("dynamodb")
    rows = client.scan(TableName=os.environ["SCHEME_TABLE"], Limit=25)["Items"]
    decoder = TypeDeserializer()
    schemes = [{key: decoder.deserialize(value) for key, value in row.items()} for row in rows]
    for scheme in schemes:
        for key in ("income_cap", "min_marks", "above_percentile"):
            value = scheme["eligibility"].get(key)
            if value is not None:
                scheme["eligibility"][key] = int(value)
    return sorted(schemes, key=lambda scheme: scheme["id"])


def match(schemes, profile):
    results = []
    uploaded = set(profile.get("documents", []))
    for scheme in schemes:
        rule = scheme["eligibility"]
        if profile.get("level") not in rule["course_levels"]:
            continue
        if rule.get("state") and profile.get("state") != rule["state"]:
            continue
        if rule.get("category") and profile.get("category") and profile["category"] not in rule["category"]:
            continue
        if rule.get("disability") and profile.get("disability") is False:
            continue
        income, percentile = profile.get("income"), profile.get("percentile")
        cap, threshold = rule.get("income_cap"), rule.get("above_percentile")
        if cap is not None and income is not None and income > cap:
            continue
        if threshold is not None and percentile is not None and percentile <= threshold:
            continue
        missing = ((cap is not None and income is None) or (threshold is not None and percentile is None)
                   or (rule.get("category") and not profile.get("category"))
                   or (rule.get("disability") and profile.get("disability") is None))
        results.append({**scheme, "match": "More details needed" if missing else "Potential match",
                        "checklist": [{"name": name, "provided": name.casefold() in uploaded}
                                      for name in scheme["required_documents"]]})
    return results


def document_payload(event):
    body = event.get("body") or ""
    if len(body) > 8192:
        raise ValueError
    value = json.loads(body)
    if not isinstance(value, dict):
        raise ValueError
    return value


def find(event):
    try:
        profile = document_payload(event)
        if profile.get("level") not in {"class-11-12", "diploma", "undergraduate", "postgraduate"}:
            raise ValueError
        if profile.get("state") not in {"karnataka", "other"}:
            raise ValueError
        if profile.get("category") not in {"", "sc", "st", "obc", "ebc", "dnt", "other", None}:
            raise ValueError
        if profile.get("disability") is not None and type(profile["disability"]) is not bool:
            raise ValueError
        for field, maximum in (("income", 1000000000), ("percentile", 100)):
            value = profile.get(field)
            if value is not None and (type(value) not in (int, float) or not 0 <= value <= maximum):
                raise ValueError
        docs = profile.get("documents", [])
        if not isinstance(docs, list) or len(docs) > 4 or any(not isinstance(d, str) for d in docs):
            raise ValueError
        profile["documents"] = [doc.casefold() for doc in docs]
        return {"schemes": match(catalog(), profile)}, 200
    except (ValueError, TypeError, KeyError):
        return {"error": "Check the study level, state, income and percentile."}, 400


def reminder(event):
    try:
        item = document_payload(event)
        email = item["email"].strip().lower()
        if item.get("consent") is not True or len(email) > 254 or not re.fullmatch(
                r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email):
            raise ValueError
        chosen = date.fromisoformat(item["date"])
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        if not today + timedelta(days=2) <= chosen <= today + timedelta(days=365):
            raise ValueError
        scheme = next(s for s in catalog() if s["id"] == item["scheme_id"])
    except (ValueError, TypeError, KeyError, AttributeError, StopIteration):
        return {"error": "Choose a listed scheme, enter a valid email, and select a date 2 to 365 days ahead."}, 400
    recipient = hashlib.sha256(email.encode()).hexdigest()
    schedule_id = hashlib.sha256(f"{recipient}:{scheme['id']}:{chosen}".encode()).hexdigest()
    topic = os.environ["REMINDER_TOPIC"]
    try:
        reserve(f"recipient:{recipient}", "reminder", 12)
        boto3.client("sns").subscribe(TopicArn=topic, Protocol="email", Endpoint=email,
                                     Attributes={"FilterPolicy": json.dumps({"recipient": [recipient]})})
        message = f"Your Sarkari Pre-Flight reminder for {scheme['name']}. You chose this reminder date. Verify the actual deadline at {scheme['official_url']}"
        client = boto3.client("scheduler")
        client.create_schedule(
            Name=schedule_id, GroupName=os.environ["REMINDER_GROUP"], ClientToken=schedule_id,
            ScheduleExpression=f"at({chosen}T09:00:00)", ScheduleExpressionTimezone="Asia/Kolkata",
            FlexibleTimeWindow={"Mode": "OFF"}, ActionAfterCompletion="DELETE",
            Target={"Arn": "arn:aws:scheduler:::aws-sdk:sns:publish", "RoleArn": os.environ["SCHEDULER_ROLE"],
                    "Input": json.dumps({"TopicArn": topic, "Subject": "Sarkari Pre-Flight scholarship reminder",
                                         "Message": message, "MessageAttributes": {"recipient": {
                                             "DataType": "String", "StringValue": recipient}}}),
                    "RetryPolicy": {"MaximumRetryAttempts": 2, "MaximumEventAgeInSeconds": 1800}},
        )
        boto3.client("dynamodb").put_item(
            TableName=os.environ["REMINDER_TABLE"], Item={
                "id": {"S": schedule_id}, "email": {"S": email}, "scheme_id": {"S": scheme["id"]},
                "date": {"S": str(chosen)}, "expires": {"N": str(int(time.time()) + ((chosen - today).days + 2) * 86400)},
            })
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return {"error": "A reminder was recently requested for this email, or today’s signup limit was reached."}, 429
        print("Reminder AWS error:", error.response["Error"]["Code"])
        return {"error": "Reminders are temporarily unavailable. Check the official portal for the deadline."}, 503
    return {"message": "Reminder scheduled for 9:00 AM IST. If this is your first reminder, confirm the SNS email to receive it."}, 202
