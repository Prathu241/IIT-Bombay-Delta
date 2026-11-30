# Sarkari Pre-Flight

[Live demo in AWS Mumbai](https://13keu49sk3.execute-api.ap-south-1.amazonaws.com)

A scholarship document pre-check demo. The prototype accepts typed fields or reads JPG, PNG, and single-page PDF files up to 5 MB, one file per record. Review the extracted fields before checking two to four records. Fictional mismatch and clean examples are built in.

```mermaid
flowchart LR
  Browser -->|HTTPS| API[API Gateway HTTP API]
  API --> Lambda[Python 3.12 Lambda]
  Lambda --> Checker[Deterministic checks]
  Browser -->|Short-lived signed upload| S3[Private S3 bucket]
  Lambda --> Textract[Textract OCR]
  Textract --> S3
  Lambda --> DynamoDB[OCR limits and replay protection]
  Lambda --> Catalog[DynamoDB scheme catalog and reminder records]
  Lambda --> Scheduler[EventBridge Scheduler]
  Scheduler --> SNS[SNS opt-in reminder email]
```

## Deploy

Run `scripts/deploy.sh` from Bash with AWS CLI credentials, SAM CLI, and Python 3.12 available. The stack is `sarkari-pre-flight-demo` in `ap-south-1`. Its `SiteUrl` output is the public address.

The API Gateway deployment serves the page and checker from the same Lambda while CloudFront distribution creation is blocked. The original CloudFront skeleton is in `infra/template.yaml`. The demo does not store submitted fields or log request content. API throttling and seven-day log retention are configured. AWS usage can incur charges. Create an AWS Budgets cost alert in the Billing and Cost Management console under Budgets and review the account's credits before sharing the link.

Use `sam delete --stack-name sarkari-pre-flight-demo --region ap-south-1` to tear down. SAM's shared artifact bucket is managed separately.

The upload policy checks file size and declared type before storage. OCR also checks the file signature. Files are deleted after OCR when possible, with a one-day lifecycle expiration rule for leftovers. S3 lifecycle removal is asynchronous. Raw OCR text is neither returned nor logged. OCR is capped at 100 requests per UTC day across the public demo. The AWS account currently returns a subscription error for Textract. In that case, the page loads a pinned OCR engine from jsDelivr and reads the selected file in the browser. The file has already been sent to the private upload bucket at that point.

Run `python scripts/smoke_ocr.py <SiteUrl>` to exercise the live upload and checker using a generated fictional marksheet.

The verdict summary is available in seven selectable languages including English. Amazon Translate currently returns a subscription error, so the app uses built-in translations of the summary. The English and Hindi audio uses Polly when available. Other languages use browser voices or show translated text when the device has no matching voice. Audio and translation share a 100-request daily cap.

## Scholarship matching and reminders

The shortlist compares course level, domicile, category, family income, board percentile, and disability status with rules where a value is known. It marks already-listed document types in each checklist. Every entry in `data/schemes.json` is unverified for the current cycle. Before using these entries for an application, check the official portal for current eligibility thresholds and definitions, additional restrictions, required documents, the application window and deadline, and the official application URL. Unknown deadlines stay blank.

The reminder form asks for consent and lets the user select a date 2–365 days ahead. It stores the address, scheme ID, reminder date, and operational keys and expiration metadata. SNS holds the subscription until unsubscribed or removed by the service. Users confirm the SNS message before receiving a reminder. Delivery is scheduled for 9:00 AM India time. The public form has a daily cap and per-address cooldown. Use the SNS unsubscribe link to stop future delivery.

Bedrock extraction is unavailable in the live demo. If deploying a new stack, set the `BrowserOrigin` template parameter to that stack’s `SiteUrl` and redeploy to authorize its browser uploads.
