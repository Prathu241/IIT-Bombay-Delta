import json
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path
import re


def normalize(value):
    return [w for w in re.findall(r"[^\W\d_]+", value.casefold())
            if w not in {"mr", "ms", "shri", "smt", "dr", "kumari"}]


def parse_date(value):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return None


def check(documents, today=None):
    today = today or date.today()
    findings = []
    for index, first in enumerate(documents):
        for second in documents[index + 1:]:
            for field, label in (("name", "Name"), ("dob", "Birth date"),
                                 ("father", "Father’s name"), ("mother", "Mother’s name")):
                a, b = first.get(field), second.get(field)
                if not a or not b:
                    continue
                if field == "dob":
                    x, y = parse_date(a), parse_date(b)
                    if x and y and x == y:
                        continue
                    severity = "RED" if x and y else "AMBER"
                else:
                    x, y = normalize(a), normalize(b)
                    if x and sorted(x) == sorted(y):
                        continue
                    initials = len(x) == len(y) and any(
                        all(p == q or min(len(p), len(q)) == 1 and p[0] == q[0]
                            for p, q in zip(x, order)) for order in (y, y[::-1]))
                    similarity = SequenceMatcher(None, " ".join(x), " ".join(y)).ratio()
                    severity = "AMBER" if initials or similarity >= .84 else "RED"
                findings.append({"severity": severity,
                                 "issue": f"{label} differs or needs review ({first['type']} / {second['type']}).",
                                 "fix": "Compare the originals and ask the issuing office how to correct the record."})
        if first["type"] == "Income certificate":
            issued = parse_date(first.get("issue", ""))
            cutoff = today.replace(year=today.year - 1, day=28) if today.month == 2 and today.day == 29 else today.replace(year=today.year - 1)
            if not issued or issued < cutoff or issued > today:
                findings.append({"severity": "AMBER",
                                 "issue": "Income certificate is over 12 months old." if issued and issued < cutoff else "Income certificate issue date needs review.",
                                 "fix": "Check the scheme’s validity rule and request a fresh certificate if needed."})
    return findings


def handler(event, context):
    path = event.get("rawPath")
    status, mime = 200, "application/json"
    if path == "/":
        mime = "text/html"
        data = Path(__file__).with_name("demo.html").read_text(encoding="utf-8")
    elif path == "/health":
        data = {"status": "ok", "service": "sarkari-pre-flight"}
    elif path in {"/presign", "/ocr"}:
        from ocr import presign, recognize
        data, status = (presign if path == "/presign" else recognize)(event)
    elif path == "/speak":
        from audio import speak
        data, status = speak(event)
    elif path == "/schemes":
        from scholarships import catalog, find
        method = event.get("requestContext", {}).get("http", {}).get("method")
        data, status = ({"schemes": catalog()}, 200) if method == "GET" else find(event)
    elif path == "/remind":
        from scholarships import reminder
        data, status = reminder(event)
    elif path == "/analyze":
        try:
            body = event.get("body") or ""
            if len(body.encode("utf-8")) > 8192:
                raise ValueError
            docs = json.loads(body)["documents"]
            if not isinstance(docs, list) or not 2 <= len(docs) <= 4:
                raise ValueError
            kinds = {"Marksheet", "Income certificate", "ID proof", "Bank passbook"}
            if any(not isinstance(d, dict) or d.get("type") not in kinds or
                   not all(isinstance(v, str) and len(v) <= 100 for v in d.values()) or
                   not d.get("name", "").strip() for d in docs):
                raise ValueError
            data = {"findings": check(docs)}
        except (ValueError, TypeError, KeyError):
            status, data = 400, {"error": "Enter names for two to four labeled documents."}
    else:
        status, data = 404, {"error": "Not found."}
    return {"statusCode": status, "headers": {"Content-Type": mime + "; charset=utf-8",
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
            "body": json.dumps(data) if mime == "application/json" else data}
