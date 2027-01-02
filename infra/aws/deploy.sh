#!/bin/bash
# Brings the current commit to AWS. The first run creates everything in template.yaml, and the database takes the longest.
# Sign in before it, once in 12 hours: aws login --profile portfolio. To delete everything again: infra/aws/delete.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_PROFILE=${AWS_PROFILE:-portfolio} AWS_REGION=${AWS_REGION:-ap-south-1} AWS_PAGER=""

git fetch --quiet
if [ -n "$(git status --porcelain)" ] || [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
    echo "Commit and push first: the server takes the files from GitHub" && exit 1
fi
docker info > /dev/null 2>&1 || { echo "Start Docker first: it builds the images" && exit 1; }
COMMIT=$(git rev-parse HEAD) VERSION=$(git rev-parse --short HEAD)

stack() { aws cloudformation describe-stacks --stack-name broker --output text --query "Stacks[0].$1"; }
why() { aws cloudformation describe-stack-events --stack-name broker --output text \
    --query "StackEvents[?ends_with(ResourceStatus, 'FAILED')].[LogicalResourceId, ResourceStatusReason]"; }

if [ "$(stack StackStatus 2> /dev/null)" = ROLLBACK_COMPLETE ]; then
    infra/aws/delete.sh # the first run has failed: AWS has removed the parts, and the empty list is in the way
fi

echo "1. The parts: network, database, server"
# The server keeps its system: another image would mean another server
IMAGE=$(stack "Parameters[?ParameterKey=='Image'].ParameterValue" 2> /dev/null || aws ssm get-parameter --output text \
    --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64 --query Parameter.Value)
aws cloudformation deploy --stack-name broker --template-file infra/aws/template.yaml --capabilities CAPABILITY_IAM \
    --parameter-overrides Image="$IMAGE" --no-fail-on-empty-changeset || { why && exit 1; }
IMAGES=$(stack "Outputs[?OutputKey=='Images'].OutputValue")
SERVER=$(stack "Outputs[?OutputKey=='Server'].OutputValue")

echo "2. The images of version $VERSION"
aws ecr get-login-password | docker login --username AWS --password-stdin "${IMAGES%%/*}"
for service in wallet orders portfolio; do
    docker buildx build --quiet --platform linux/arm64 --provenance=false --push --tag "$IMAGES:$service-$VERSION" $service
done

echo "3. The start on the server $SERVER"
until [ "$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$SERVER" \
    --query 'InstanceInformationList[0].PingStatus' --output text)" = Online ]; do sleep 5; done
TODO="cloud-init status --wait && cd /opt/broker && git fetch --quiet && git checkout --quiet $COMMIT && infra/aws/start.sh"
RUN=$(aws ssm send-command --instance-ids "$SERVER" --document-name AWS-RunShellScript --parameters "{\"commands\": [\"$TODO\"]}" \
    --query Command.CommandId --output text)
answer() { aws ssm get-command-invocation --instance-id "$SERVER" --command-id "$RUN" --output text --query "$1"; }
sleep 3
while [[ $(answer Status) =~ ^(Pending|InProgress|Delayed)$ ]]; do sleep 3; done
answer StandardOutputContent
[ "$(answer Status)" = Success ] || { answer "[StatusDetails, StandardErrorContent]" && exit 1; }
echo "To see the page: infra/aws/open.sh"
