#!/bin/bash
# Deletes everything that deploy.sh has created, the accounts of the visitors too. After that AWS charges nothing for it.
# deploy.sh brings it all back, with empty accounts.
set -euo pipefail
# The same region as in deploy.sh. AWS does not complain about a wrong one: there is nothing to delete there
export AWS_PROFILE=${AWS_PROFILE:-portfolio} AWS_REGION=${AWS_REGION:-ap-south-1} AWS_PAGER=""

aws cloudformation delete-stack --stack-name broker
echo "Deleting. The database takes the longest"
aws cloudformation wait stack-delete-complete --stack-name broker
echo "Nothing is left in $AWS_REGION"
