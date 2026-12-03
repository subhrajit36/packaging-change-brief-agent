# Deploying ArtBrief to AWS App Runner

One Docker image (FastAPI + the built React app) runs on App Runner. The app reaches Amazon Ergo on Bedrock through an **IAM instance role**. No access keys go into the image, the repo or the App Runner configuration.

```
browser ──HTTPS──▶ App Runner service (container :8080)
                        │  boto3 default credential chain
                        │  → instance role "ArtBriefInstanceRole"
                        ▼
                 bedrock-runtime ConverseStream (Ergo)
```

## 0. Prerequisites

- AWS CLI v2, logged in to an account where **Amazon Ergo model access is enabled** (Bedrock console → Model access).
- Docker (with `buildx` if you're on an ARM Mac: App Runner runs `linux/amd64`).
- Find the model id locally first:
  ```bash
  python scripts/check_bedrock.py --hello      # scans regions, prints the Ergo model / inference-profile id, runs a tool-use test
  ```
  Use the **inference-profile id** (e.g. `us.<...>`) if the model doesn't support on-demand throughput.

Set these shell variables (bash; PowerShell equivalents are at the end):

```bash
export AWS_REGION=us-east-1
export ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
export REPO=artbrief
export ERGO_MODEL_ID=<model-or-inference-profile-id>
```

## 1. Build and push the image to ECR

```bash
aws ecr create-repository --repository-name $REPO --region $AWS_REGION
aws ecr get-login-password --region $AWS_REGION | \
  docker login --username AWS --password-stdin $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com

docker build --platform linux/amd64 -t $REPO .
docker tag $REPO:latest $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/$REPO:latest
docker push $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/$REPO:latest
```

## 2. IAM roles

App Runner needs two roles:

| Role | Trusted by | Purpose |
|------|-----------|---------|
| `ArtBriefEcrAccessRole` | `build.apprunner.amazonaws.com` | pull the image from ECR |
| `ArtBriefInstanceRole` | `tasks.apprunner.amazonaws.com` | **what the running app can call**: Bedrock only |

```bash
# ECR access role (pull only)
aws iam create-role --role-name ArtBriefEcrAccessRole --assume-role-policy-document '{
  "Version":"2012-10-17","Statement":[{"Effect":"Allow",
  "Principal":{"Service":"build.apprunner.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
aws iam attach-role-policy --role-name ArtBriefEcrAccessRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSAppRunnerServicePolicyForECRAccess

# Instance role (runtime Bedrock access)
aws iam create-role --role-name ArtBriefInstanceRole --assume-role-policy-document '{
  "Version":"2012-10-17","Statement":[{"Effect":"Allow",
  "Principal":{"Service":"tasks.apprunner.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
```

Least-privilege Bedrock policy. `ConverseStream` is authorised by `bedrock:InvokeModelWithResponseStream`. With an inference profile, allow both the profile and the foundation models it routes to (it can route to several regions):

```bash
aws iam put-role-policy --role-name ArtBriefInstanceRole --policy-name ArtBriefBedrock --policy-document '{
  "Version":"2012-10-17",
  "Statement":[
    {"Sid":"InvokeErgo","Effect":"Allow",
     "Action":["bedrock:InvokeModel","bedrock:InvokeModelWithResponseStream"],
     "Resource":[
       "arn:aws:bedrock:*::foundation-model/*",
       "arn:aws:bedrock:*:'"$ACCOUNT"':inference-profile/*"
     ]},
    {"Sid":"DescribeModel","Effect":"Allow",
     "Action":["bedrock:GetFoundationModel","bedrock:GetInferenceProfile"],
     "Resource":"*"}
  ]}'
```

> Tighten `foundation-model/*` to the Ergo model ARN once you know it. The `Describe*` statement is only used by `scripts/check_bedrock.py`'s capability check and can be dropped.

## 3. Create the App Runner service

One instance, on purpose: an agent run executes in a background thread, and its live event list sits in process memory that the SSE stream reads. Sessions are stored in SQLite on the instance's ephemeral disk. That's fine for a review session, but a second instance wouldn't see them.

```bash
aws apprunner create-auto-scaling-configuration --auto-scaling-configuration-name artbrief-single \
  --max-concurrency 50 --min-size 1 --max-size 1
export ASC_ARN=$(aws apprunner list-auto-scaling-configurations \
  --query "AutoScalingConfigurationSummaryList[?AutoScalingConfigurationName=='artbrief-single'].AutoScalingConfigurationArn | [0]" --output text)

aws apprunner create-service --service-name artbrief --region $AWS_REGION \
  --source-configuration '{
    "AuthenticationConfiguration":{"AccessRoleArn":"arn:aws:iam::'"$ACCOUNT"':role/ArtBriefEcrAccessRole"},
    "AutoDeploymentsEnabled":false,
    "ImageRepository":{
      "ImageIdentifier":"'"$ACCOUNT"'.dkr.ecr.'"$AWS_REGION"'.amazonaws.com/'"$REPO"':latest",
      "ImageRepositoryType":"ECR",
      "ImageConfiguration":{"Port":"8080","RuntimeEnvironmentVariables":{
        "AWS_REGION":"'"$AWS_REGION"'",
        "ERGO_MODEL_ID":"'"$ERGO_MODEL_ID"'",
        "LLM_PROVIDER":"bedrock",
        "MAX_TOOL_CALLS":"40"}}}}' \
  --instance-configuration '{"Cpu":"1 vCPU","Memory":"2 GB",
    "InstanceRoleArn":"arn:aws:iam::'"$ACCOUNT"':role/ArtBriefInstanceRole"}' \
  --health-check-configuration '{"Protocol":"HTTP","Path":"/api/health","Interval":10,"Timeout":5,"HealthyThreshold":1,"UnhealthyThreshold":5}' \
  --auto-scaling-configuration-arn $ASC_ARN
```

Wait for `RUNNING`, then get the URL:

```bash
aws apprunner list-services --query "ServiceSummaryList[?ServiceName=='artbrief'].[Status,ServiceUrl]" --output text
```

## 4. Smoke test

```bash
curl https://<service-url>/api/health
# {"ok":true,"provider":"bedrock","model":"<ERGO_MODEL_ID>","region":"us-east-1"}
```

Then open the URL, click **Use sample (Berry Crunch)**, then **Analyse**. The activity stream should show Ergo's tool calls. The **Debug** tab shows real token counts and latency per call.

## Redeploying

```bash
docker build --platform linux/amd64 -t $REPO . && docker tag $REPO:latest $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/$REPO:latest
docker push $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/$REPO:latest
aws apprunner start-deployment --service-arn $(aws apprunner list-services \
  --query "ServiceSummaryList[?ServiceName=='artbrief'].ServiceArn | [0]" --output text)
```

## Offline fallback (no Bedrock access)

Set `LLM_PROVIDER=replay` on the service. The app then replays a recorded transcript from `eval/fixtures/`. The tools, validator and rules still run live. The header shows an amber **Offline replay** badge instead of **Amazon Ergo**. Use this only as a labelled fallback, never as a stand-in for model results.

## Notes and limits

- **SSE and request timeouts:** App Runner closes long HTTP requests. When the live-stream connection drops, the UI reconnects with `start=0&cursor=<events seen>`: it resumes the same run and never starts a second one.
- **State is ephemeral:** a redeploy or instance replacement clears sessions. Exports (PDF/XLSX) are the durable output.
- **Throttling:** `llm.py` retries `ThrottlingException` and friends with jittered exponential backoff (max 5) and tells the UI ("Bedrock is busy, retrying in 4s").
- **No secrets in the image:** `.dockerignore` excludes `.env`. boto3 resolves credentials from the instance role through the container credentials endpoint.

## Local Docker run (for testing the image)

```bash
docker build -t artbrief .
# replay mode, no AWS needed:
docker run --rm -p 8080:8080 -e LLM_PROVIDER=replay artbrief
# real Ergo with your local AWS profile mounted read-only (local testing only; never bake keys in):
docker run --rm -p 8080:8080 -v ~/.aws:/home/app/.aws:ro -e AWS_PROFILE=default \
  -e ERGO_MODEL_ID=$ERGO_MODEL_ID artbrief
```

## PowerShell equivalents for the variables

```powershell
$env:AWS_REGION = "us-east-1"
$ACCOUNT = aws sts get-caller-identity --query Account --output text
$REPO = "artbrief"
$ERGO_MODEL_ID = "<model-or-inference-profile-id>"
```

The JSON arguments above are easiest to run from Git Bash or WSL. In PowerShell, save each JSON blob to a file and pass it as `file://policy.json`.
