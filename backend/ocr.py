import json
import os
import re
import time
import uuid
from datetime import datetime, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

MAX_BYTES = 5 * 1024 * 1024
MIME = {"image/jpeg": "jpg", "image/png": "png", "application/pdf": "pdf"}
MAGIC = {"jpg": b"\xff\xd8\xff", "png": b"\x89PNG\r\n\x1a\n", "pdf": b"%PDF-"}


def extract(lines):
    fields = {}
    labels = {
        "name": r"(?:student |applicant |candidate |account holder )?name",
        "father": r"father(?:['’]s)? name", "mother": r"mother(?:['’]s)? name",
        "dob": r"date of birth|dob|d\.o\.b\.", "issue": r"date of issue|issue date|issued on",
        "income": r"annual income|family income|income amount", "institution": r"school|institution|college",
    }
    for line in lines:
        for field, label in labels.items():
            match = re.fullmatch(rf"\s*(?:{label})\s*[:–-]\s*(.+)", line, re.I)
            if match:
                value = match[1].strip()[:100]
                fields.setdefault(field, value)
        match = re.fullmatch(r"\s*(?:account|id|aadhaar)\s*(?:no\.?|number)?\s*[:–-]\s*([\d -]{4,})", line, re.I)
        if match:
            fields.setdefault("last4", re.sub(r"\D", "", match[1])[-4:])
    return fields


def s3_client():
    region = os.environ["AWS_REGION"]
    return boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                        config=Config(signature_version="s3v4", connect_timeout=2, read_timeout=4))


def presign(event):
    mime = (event.get("queryStringParameters") or {}).get("type")
    if mime not in MIME:
        return {"error": "Choose a JPG, PNG or single-page PDF."}, 400
    key = f"temporary/{uuid.uuid4().hex}.{MIME[mime]}"
    bucket = os.environ["UPLOAD_BUCKET"]
    upload = s3_client().generate_presigned_post(
        bucket, key, Fields={"Content-Type": mime},
        Conditions=[{"Content-Type": mime}, ["content-length-range", 1, MAX_BYTES]],
        ExpiresIn=120,
    )
    return {"key": key, **upload}, 200


def reserve(key=None, feature="ocr", limit=100):
    table = os.environ["QUOTA_TABLE"]
    db = boto3.client("dynamodb")
    expires = {"N": str(int(time.time()) + 172800)}
    day = datetime.now(timezone.utc).date().isoformat()
    if key:
        db.put_item(TableName=table, Item={"id": {"S": key}, "expires": expires},
                    ConditionExpression="attribute_not_exists(id)")
    db.update_item(
        TableName=table, Key={"id": {"S": f"{feature}:{day}"}},
        UpdateExpression="SET expires = :expires ADD calls :one",
        ConditionExpression="attribute_not_exists(calls) OR calls < :limit",
        ExpressionAttributeValues={":expires": expires, ":one": {"N": "1"}, ":limit": {"N": str(limit)}},
    )


def recognize(event):
    try:
        key = json.loads(event.get("body") or "{}")["key"]
        match = re.fullmatch(r"temporary/[0-9a-f]{32}\.(jpg|png|pdf)", key)
        if not match:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        return {"error": "Upload a supported file first."}, 400
    bucket = os.environ["UPLOAD_BUCKET"]
    s3 = s3_client()
    consumed = False
    try:
        obj = s3.get_object(Bucket=bucket, Key=key, Range="bytes=0-7")
        consumed = True
        stream = obj["Body"]
        try:
            prefix = stream.read()
        finally:
            stream.close()
        if not prefix.startswith(MAGIC[match[1]]):
            return {"error": "The file content does not match its format."}, 400
        reserve(key)
        textract = boto3.client("textract", config=Config(connect_timeout=2, read_timeout=10,
                                                      retries={"total_max_attempts": 1}))
        result = textract.detect_document_text(Document={"S3Object": {"Bucket": bucket, "Name": key}})
        fields = extract(block["Text"] for block in result["Blocks"] if block["BlockType"] == "LINE")
        return {"fields": fields}, 200
    except ClientError as error:
        code = error.response["Error"]["Code"]
        if code == "ConditionalCheckFailedException":
            return {"error": "This upload was already processed or the daily OCR limit was reached."}, 429
        if code == "SubscriptionRequiredException":
            return {"error": "Cloud OCR is unavailable for this account.", "use_browser_ocr": True}, 503
        if code in {"NoSuchKey", "AccessDenied", "InvalidS3ObjectException", "UnsupportedDocumentException", "BadDocumentException"}:
            return {"error": "Could not read this upload. Try a clear image or a single-page PDF, or type the fields."}, 422
        return {"error": "OCR is temporarily unavailable. You can type the fields instead."}, 503
    finally:
        if consumed:
            try:
                s3.delete_object(Bucket=bucket, Key=key)
            except ClientError:
                pass
