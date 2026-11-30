"""Test the live catalog and a scheduled reminder without emailing a real recipient."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import subprocess
import sys
import time
from urllib.error import HTTPError
import urllib.request
from uuid import uuid4


def request(url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as result:
        return result.status, json.load(result)


def main():
    base, executable = sys.argv[1:3]

    def aws(*args):
        call = subprocess.run([executable, *args, "--region", "ap-south-1", "--output", "json",
                               "--no-cli-pager"], check=False, capture_output=True, text=True)
        if call.returncode:
            raise RuntimeError(f"{args[0]} {args[1]}: {call.stderr.strip()}")
        return json.loads(call.stdout) if call.stdout.strip() else None

    _, catalog = request(base + "/schemes")
    assert len(catalog["schemes"]) == 6
    assert all(not row["verified"] and row["deadline"] is None for row in catalog["schemes"])
    profile = {"level": "undergraduate", "state": "karnataka", "category": "sc",
               "income": 180000, "percentile": 85, "disability": False, "documents": ["Marksheet"]}
    _, matched = request(base + "/schemes", profile)
    matches = {row["id"]: row for row in matched["schemes"]}
    assert {"pm-usp-csss", "pms-sc", "ssp-karnataka"} <= matches.keys()
    assert "pm-yasasvi-college" not in matches and "pms-disability" not in matches
    assert any(item["name"] == "Marksheet" and item["provided"] for item in matches["pms-sc"]["checklist"])
    _, high_income = request(base + "/schemes", {**profile, "income": 500000, "state": "other"})
    assert not {"pms-sc", "pm-usp-csss", "ssp-karnataka"} & {row["id"] for row in high_income["schemes"]}
    print("Live catalog, eligibility filters, and checklist passed.", flush=True)

    stack = aws("cloudformation", "describe-stacks", "--stack-name", "sarkari-pre-flight-demo")
    outputs = {item["OutputKey"]: item["OutputValue"] for item in stack["Stacks"][0]["Outputs"]}
    topic = outputs["ReminderTopicArn"]
    group = outputs["ReminderScheduleGroup"]
    reminder_table = aws("cloudformation", "describe-stack-resource", "--stack-name",
                         "sarkari-pre-flight-demo", "--logical-resource-id",
                         "Reminders")["StackResourceDetail"]["PhysicalResourceId"]
    email = f"smoke-{uuid4().hex}@example.invalid"
    recipient = sha256(email.encode()).hexdigest()
    date = (datetime.now(timezone(timedelta(hours=5, minutes=30))).date() + timedelta(days=3)).isoformat()
    name = sha256(f"{recipient}:pms-sc:{date}".encode()).hexdigest()
    reminder = {"scheme_id": "pms-sc", "email": email, "date": date, "consent": True}
    try:
        request(base + "/remind", {**reminder, "consent": False})
        raise AssertionError("Missing consent unexpectedly accepted")
    except HTTPError as error:
        assert error.code == 400
    queue_url = subscription = None
    made_schedule = False
    try:
        status, _ = request(base + "/remind", reminder)
        made_schedule = status == 202
        assert made_schedule
        schedule = aws("scheduler", "get-schedule", "--group-name", group, "--name", name)
        assert schedule["ScheduleExpression"] == f"at({date}T09:00:00)"
        assert schedule["ScheduleExpressionTimezone"] == "Asia/Kolkata"
        assert json.loads(schedule["Target"]["Input"])["MessageAttributes"]["recipient"]["StringValue"] == recipient
        assert "sarkari-pre-flight" in schedule["GroupName"]
        print("Live reminder opt-in and IST schedule passed.", flush=True)

        queue_url = aws("sqs", "create-queue", "--queue-name", f"sarkari-smoke-{uuid4().hex}")["QueueUrl"]
        queue = aws("sqs", "get-queue-attributes", "--queue-url", queue_url, "--attribute-names", "QueueArn")
        arn = queue["Attributes"]["QueueArn"]
        policy = {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Principal": {"Service": "sns.amazonaws.com"},
            "Action": "sqs:SendMessage", "Resource": arn, "Condition": {"ArnEquals": {"aws:SourceArn": topic}},
        }]}
        aws("sqs", "set-queue-attributes", "--queue-url", queue_url,
            "--attributes", json.dumps({"Policy": json.dumps(policy)}))
        subscription = aws("sns", "subscribe", "--topic-arn", topic, "--protocol", "sqs",
                           "--notification-endpoint", arn,
                           "--attributes", json.dumps({"FilterPolicy": json.dumps({"recipient": [recipient]})}))["SubscriptionArn"]
        moment = datetime.now(timezone.utc) + timedelta(seconds=75)
        aws("scheduler", "update-schedule", "--group-name", group, "--name", name,
            "--schedule-expression", "at(" + moment.strftime("%Y-%m-%dT%H:%M:%S") + ")",
            "--schedule-expression-timezone", "UTC", "--action-after-completion", "DELETE",
            "--flexible-time-window", '{"Mode":"OFF"}', "--target", json.dumps(schedule["Target"]))
        end = time.monotonic() + 165
        while time.monotonic() < end:
            received = aws("sqs", "receive-message", "--queue-url", queue_url, "--wait-time-seconds", "15")
            for message in (received or {}).get("Messages", []):
                envelope = json.loads(message["Body"])
                if envelope["MessageAttributes"]["recipient"]["Value"] == recipient:
                    assert matches["pms-sc"]["name"] in envelope["Message"]
                    print("Scheduler delivered the reminder through SNS to an isolated test queue.", flush=True)
                    return
        raise TimeoutError("No scheduled SNS message received")
    finally:
        cleanup = []
        if made_schedule:
            cleanup += [
                ("scheduler", "delete-schedule", "--group-name", group, "--name", name),
                ("dynamodb", "delete-item", "--table-name", reminder_table,
                 "--key", json.dumps({"id": {"S": name}})),
            ]
        if subscription:
            cleanup.append(("sns", "unsubscribe", "--subscription-arn", subscription))
        if queue_url:
            cleanup.append(("sqs", "delete-queue", "--queue-url", queue_url))
        for args in cleanup:
            try:
                aws(*args)
            except RuntimeError as error:
                if "ResourceNotFoundException" not in str(error):
                    print("Test cleanup:", error)


if __name__ == "__main__":
    main()
