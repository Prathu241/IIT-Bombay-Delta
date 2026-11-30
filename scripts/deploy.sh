#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONUTF8=1
sam validate -t infra/demo.yaml --region ap-south-1
sam build -t infra/demo.yaml --build-dir .aws-sam/demo-build
sam deploy --template-file .aws-sam/demo-build/template.yaml \
  --stack-name sarkari-pre-flight-demo --region ap-south-1 \
  --resolve-s3 --capabilities CAPABILITY_IAM --no-confirm-changeset --no-fail-on-empty-changeset
table="$(aws cloudformation describe-stacks --stack-name sarkari-pre-flight-demo \
  --region ap-south-1 --query "Stacks[0].Outputs[?OutputKey=='SchemeTable'].OutputValue | [0]" --output text)"
python scripts/seed.py "$table"
aws cloudformation describe-stacks --stack-name sarkari-pre-flight-demo \
  --region ap-south-1 --query "Stacks[0].Outputs[?OutputKey=='SiteUrl'].OutputValue | [0]" --output text
