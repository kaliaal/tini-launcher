# Deploying the compatibility service to your AWS account

Nothing in this repo has been deployed yet. These are the steps to do it
with your own account. Expect about 20 minutes the first time, most of it
account setup. The stack costs about $1–2 a month while nobody uses it
(less on the free tier; see [COST.md](COST.md)).

## 0. Try it locally first (no AWS account)

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r cloud/requirements-dev.txt
python3 -m pytest -q backend cloud/tests      # all tests, including the full loop
python3 cloud/local_server.py                 # API on http://127.0.0.1:8787
```

In the launcher: Settings, tick both community boxes, API URL
`http://127.0.0.1:8787`, Save. Launch a game. When it exits, the Library
shows "Last launch" and, for a crash, "Likely cause" and "Try".

## 1. Account and credentials (once)

1. Create an AWS account, turn on MFA for the root user, and don't use
   root for anything else.
2. In **IAM Identity Center**, create a user for yourself with the
   `AdministratorAccess` permission set (you need broad rights to bootstrap
   CDK; the stack itself is least-privilege).
3. On your Mac:
   ```sh
   brew install awscli node
   aws configure sso            # pick the account, the permission set, a region (e.g. us-east-1)
   aws sso login --profile <profile>
   export AWS_PROFILE=<profile>
   aws sts get-caller-identity  # should print your account id
   ```

Never put access keys in this repo, in `cdk.json`, or in CI.

## 2. Bootstrap CDK (once per account and region)

```sh
cd cloud/infra
pip install -r requirements.txt
npx aws-cdk@2.1149.0 bootstrap
```

## 3. Deploy

```sh
npx aws-cdk@2.1149.0 diff                                    # read what will be created
npx aws-cdk@2.1149.0 deploy -c alertEmail=you@example.com    # ~3 minutes
```

`alertEmail` is optional but recommended: it subscribes you to the alarms
and creates a $10/month budget alert (`-c monthlyBudgetUsd=5` to change).
AWS e-mails a confirmation link for the alarm subscription; click it.

The deploy prints:

```
TiniCompat-dev.ApiUrl = https://abc123.execute-api.us-east-1.amazonaws.com
TiniCompat-dev.DashboardName = tini-compat-dev
```

## 4. Point the launcher at it

Settings → Community compatibility → paste `ApiUrl`, tick the boxes, Save.
Or from the terminal: `TINI_API_URL=https://... python3 -m tini telemetry status`.

Smoke test without the launcher:

```sh
curl -s "$API/v1/presets/skyrim-se?chip=apple-m2"
# {"game_id": "skyrim-se", "chip": "apple-m2", "basis": null, "config": null, ...}
```

## 5. Look at it

* CloudWatch → Dashboards → `tini-compat-dev`.
* S3 → the `ReportsBucketName` output → `reports/`.
* DynamoDB → the `TableName` output → Explore items.

## 6. Optional: AI diagnosis for unknown crashes

Off by default. It adds a queue, two small functions and calls to Claude
Haiku 5.5 on Amazon Bedrock, capped at 100 calls a day (about $2 a month
at the cap, see [COST.md](COST.md); design in
[ADR 0006](../adr/0006-ai-crash-diagnosis.md)).

1. **Model access.** In the AWS console, open Amazon Bedrock in the same
   region as the stack (us-east-1), go to **Model access** (or the
   **Model catalog** entry for Claude Haiku 5.5), and request or enable
   access to **Claude Haiku 5.5** (`anthropic.claude-haiku-5-5`).
   Anthropic models may ask for a short use-case form the first time;
   access is usually granted within minutes. Accounts in AWS Organizations
   can be blocked by an SCP: if access stays denied, check with whoever
   runs the organization.
2. **Build the SDK layer** (downloads Linux arm64 wheels, works on any Mac):
   ```sh
   cloud/scripts/build_ai_layer.sh
   ```
3. **Deploy with the flag:**
   ```sh
   cd cloud/infra
   npx aws-cdk@2.1149.0 deploy -c aiDiagnosis=true -c alertEmail=you@example.com
   ```
   `-c aiDailyCap=50` lowers the daily cap; `-c aiModelId=...` picks
   another Bedrock model id.
4. **Check it.** Send a crash the rules don't know and ask for the
   diagnosis a few seconds later:
   ```sh
   SIG=$(curl -s -X POST "$API/v1/reports" -H 'content-type: application/json' -d @crash.json \
     | python3 -c 'import json,sys; print(json.load(sys.stdin)["diagnosis"]["ai"]["signature"])')
   sleep 15; curl -s "$API/v1/diagnoses/$SIG"
   ```
   `"status": "unavailable"` right away usually means model access isn't
   enabled yet: the worker's log group says which error it got.

   **If it stays "pending"**, look at the DiagnoseFn log group: each call
   logs `bedrock call start` and then `done`, `failed`, `timed out` or
   `connection failed` with the duration and error. To test Bedrock
   without the Lambda, run the worker's exact call from your Mac:
   ```sh
   python3 cloud/scripts/check_bedrock.py --runtime
   ```
   It prints your identity, the timing, and the HTTP status with a hint
   (403 = model access or IAM, 404 = model id not served there, timeout =
   no answer in time).

To turn it off, deploy again without `-c aiDiagnosis=true`. The queue,
worker and route are removed; cached diagnoses expire on their own.

## 7. Tear down

```sh
npx aws-cdk@2.1149.0 destroy
```

The default `dev` stage deletes the table and empties and deletes the
bucket. Deploy with `-c stage=prod` to keep both (and point-in-time
recovery) when the stack is destroyed.

## Optional: deploy from GitHub Actions

CI only runs `cdk synth`, which needs no credentials. To deploy from CI
later, use GitHub's OIDC provider and an IAM role that trusts only this
repository's main branch, instead of stored access keys.
