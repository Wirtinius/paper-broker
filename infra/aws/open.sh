#!/bin/bash
# Shows the page that runs on AWS at http://localhost:5196, until you press Ctrl+C.
# The server has no open port, so the page comes through Systems Manager. It needs the Session Manager plugin.
set -euo pipefail
export AWS_PROFILE=${AWS_PROFILE:-portfolio} AWS_REGION=${AWS_REGION:-ap-south-1}

SERVER=$(aws cloudformation describe-stacks --stack-name broker --output text \
    --query "Stacks[0].Outputs[?OutputKey=='Server'].OutputValue")
echo "The page: http://localhost:5196. It is ready as soon as you see \"Waiting for connections\""
aws ssm start-session --target "$SERVER" --document-name AWS-StartPortForwardingSession \
    --parameters '{"portNumber": ["5195"], "localPortNumber": ["5196"]}'
