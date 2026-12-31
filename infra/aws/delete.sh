#!/bin/bash
# Deletes everything that deploy.sh has created, the accounts of the visitors too. After that AWS charges nothing for it.
# deploy.sh brings it all back, with empty accounts.
set -euo pipefail
export AWS_PROFILE=${AWS_PROFILE:-portfolio} AWS_PAGER=""

aws cloudformation delete-stack --stack-name broker
echo "Deleting. The database takes the longest"
aws cloudformation wait stack-delete-complete --stack-name broker
echo "Nothing is left"
