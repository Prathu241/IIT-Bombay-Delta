# Build summary

AWS SAM defines the deployment. API Gateway provides a public HTTPS endpoint and rate limits. Python 3.12 Lambda serves the prototype and runs the deterministic checker. CloudWatch retains runtime logs for seven days. S3 holds SAM deployment artifacts.

The original CloudFront deployment was blocked by AWS account verification. Serving the frontend through Lambda keeps the prototype on AWS. A private S3 bucket accepts size-limited signed POST uploads. Textract reads the documents and a deterministic parser fills labeled fields for review. The application attempts to delete every processed upload. A lifecycle rule covers abandoned files, and DynamoDB tracks daily service limits and prevents repeat OCR calls for the same upload key.

The app attempts Textract and Amazon Translate, with browser OCR and built-in summary translations when the account rejects those calls. Polly reads English and Hindi, with browser speech or text as the fallback. AWS rejected reserved Lambda concurrency under the current account quota. API throttling and daily OCR and audio caps remain enabled.

The scholarship catalog is seeded into DynamoDB from six official listings. Lambda filters the catalog with rules where values are known. Deadlines remain unset until confirmed for the applicable cycle. EventBridge Scheduler invokes SNS at the user's selected date and time. SNS requires email confirmation and filters reminder messages to their intended subscriber. DynamoDB reminder records expire after the scheduled date.
