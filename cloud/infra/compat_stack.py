"""Everything the compatibility service needs, in one stack.

    launcher ──HTTPS──▶ API Gateway (HTTP API, throttled)
                          ├─ POST /v1/reports       ──▶ Lambda ingest  ──▶ DynamoDB (counters)
                          │                                            └─▶ S3 (scrubbed reports)
                          └─ GET  /v1/presets/{game} ──▶ Lambda presets ──▶ DynamoDB (read only)

Plus CloudWatch log groups with retention, a dashboard, alarms to an SNS
topic, and (with an alert e-mail) an AWS Budgets alert.
"""

from __future__ import annotations

from pathlib import Path

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_apigatewayv2 as apigw,
    aws_apigatewayv2_integrations as integrations,
    aws_budgets as budgets,
    aws_cloudwatch as cw,
    aws_cloudwatch_actions as cw_actions,
    aws_dynamodb as dynamodb,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_logs as logs,
    aws_s3 as s3,
    aws_sns as sns,
    aws_sns_subscriptions as subs,
)
from constructs import Construct

LAMBDA_DIR = Path(__file__).resolve().parents[1] / "lambda"


class CompatStack(Stack):
    def __init__(self, scope: Construct, cid: str, *, stage: str = "dev",
                 alert_email: str = "", monthly_budget_usd: float = 10, **kwargs) -> None:
        super().__init__(scope, cid, **kwargs)
        prod = stage == "prod"
        # dev: `cdk destroy` removes everything. prod: data survives it.
        removal = RemovalPolicy.RETAIN if prod else RemovalPolicy.DESTROY

        # ---- Storage -----------------------------------------------------
        table = dynamodb.TableV2(
            self, "CompatTable",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing=dynamodb.Billing.on_demand(),
            time_to_live_attribute="expires_at",
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True),
            removal_policy=removal,
        )

        bucket = s3.Bucket(
            self, "ReportsBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            # Raw logs are only needed to write new crash patterns. Keeping
            # them 90 days limits what a breach could expose.
            lifecycle_rules=[s3.LifecycleRule(id="expire-reports", prefix="reports/",
                                              expiration=Duration.days(90))],
            removal_policy=removal,
            auto_delete_objects=not prod,
        )

        # ---- Functions ---------------------------------------------------
        code = lambda_.Code.from_asset(str(LAMBDA_DIR), exclude=["**/__pycache__", "*.pyc"])

        def function(name: str, handler: str, env: dict) -> lambda_.Function:
            log_group = logs.LogGroup(
                self, f"{name}Logs",
                retention=logs.RetentionDays.ONE_MONTH,
                removal_policy=RemovalPolicy.DESTROY,
            )
            return lambda_.Function(
                self, name,
                runtime=lambda_.Runtime.PYTHON_3_13,
                architecture=lambda_.Architecture.ARM_64,  # Graviton: ~20% cheaper per GB-second
                handler=handler,
                code=code,
                memory_size=256,
                timeout=Duration.seconds(10),
                environment={"TABLE_NAME": table.table_name, **env},
                log_group=log_group,
            )

        ingest = function("IngestFn", "compat.handlers.ingest", {
            "BUCKET_NAME": bucket.bucket_name,
            "REPORTS_PER_INSTALL_PER_DAY": "50",
        })
        presets = function("PresetsFn", "compat.handlers.presets", {})

        # ---- Least-privilege IAM ------------------------------------------
        # Written out by hand instead of table.grant_write_data(), which would
        # also allow DeleteItem and BatchWriteItem that the code never uses.
        ingest.add_to_role_policy(iam.PolicyStatement(
            actions=["dynamodb:PutItem", "dynamodb:UpdateItem"],
            resources=[table.table_arn],
        ))
        ingest.add_to_role_policy(iam.PolicyStatement(
            actions=["s3:PutObject"],
            resources=[bucket.arn_for_objects("reports/*")],
        ))
        presets.add_to_role_policy(iam.PolicyStatement(
            actions=["dynamodb:Query"],
            resources=[table.table_arn],
        ))

        # ---- API ---------------------------------------------------------
        api = apigw.HttpApi(
            self, "Api",
            description="tini launcher compatibility reports and presets",
            create_default_stage=False,
        )
        stage_ = apigw.HttpStage(
            self, "ApiStage",
            http_api=api,
            stage_name="$default",
            auto_deploy=True,
            # Account-wide safety net: no client can push the bill past this.
            throttle=apigw.ThrottleSettings(rate_limit=50, burst_limit=100),
        )
        api.add_routes(path="/v1/reports", methods=[apigw.HttpMethod.POST],
                       integration=integrations.HttpLambdaIntegration("IngestInt", ingest))
        api.add_routes(path="/v1/presets/{game}", methods=[apigw.HttpMethod.GET],
                       integration=integrations.HttpLambdaIntegration("PresetsInt", presets))

        # ---- Monitoring --------------------------------------------------
        topic = sns.Topic(self, "AlarmTopic", display_name="tini compat alarms")
        if alert_email:
            topic.add_subscription(subs.EmailSubscription(alert_email))

        five_min = Duration.minutes(5)
        api_5xx = cw.Metric(namespace="AWS/ApiGateway", metric_name="5xx",
                            dimensions_map={"ApiId": api.api_id, "Stage": "$default"},
                            statistic="Sum", period=five_min)
        api_4xx = cw.Metric(namespace="AWS/ApiGateway", metric_name="4xx",
                            dimensions_map={"ApiId": api.api_id, "Stage": "$default"},
                            statistic="Sum", period=five_min)
        api_count = cw.Metric(namespace="AWS/ApiGateway", metric_name="Count",
                              dimensions_map={"ApiId": api.api_id, "Stage": "$default"},
                              statistic="Sum", period=five_min)
        api_latency = cw.Metric(namespace="AWS/ApiGateway", metric_name="Latency",
                                dimensions_map={"ApiId": api.api_id, "Stage": "$default"},
                                statistic="p95", period=five_min)

        alarms = [
            cw.Alarm(self, "IngestErrors", metric=ingest.metric_errors(period=five_min),
                     threshold=5, evaluation_periods=1,
                     alarm_description="Ingest Lambda raised errors (launchers will retry)",
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING),
            cw.Alarm(self, "PresetsErrors", metric=presets.metric_errors(period=five_min),
                     threshold=5, evaluation_periods=1,
                     alarm_description="Presets Lambda raised errors (launchers fall back to bundled presets)",
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING),
            cw.Alarm(self, "Api5xx", metric=api_5xx, threshold=10, evaluation_periods=1,
                     alarm_description="API returned 5xx responses",
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING),
            cw.Alarm(self, "IngestSlow",
                     metric=ingest.metric_duration(period=five_min, statistic="p95"),
                     threshold=3000, evaluation_periods=3,
                     alarm_description="Ingest p95 duration over 3 s for 15 minutes",
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING),
        ]
        for alarm in alarms:
            alarm.add_alarm_action(cw_actions.SnsAction(topic))

        reports = {o: cw.Metric(namespace="TiniCompat", metric_name="Reports",
                                dimensions_map={"Outcome": o}, statistic="Sum",
                                period=Duration.hours(1), label=o)
                   for o in ("success", "crash", "short_exit")}

        dash = cw.Dashboard(self, "Dashboard", dashboard_name=f"tini-compat-{stage}")
        dash.add_widgets(
            cw.GraphWidget(title="Launch reports by outcome (hourly)",
                           left=list(reports.values()), stacked=True, width=12),
            cw.LogQueryWidget(
                title="Top crash patterns (last period)",
                log_group_names=[ingest.log_group.log_group_name],
                query_lines=[
                    "filter Outcome = 'crash'",
                    "stats count(*) as crashes by pattern",
                    "sort crashes desc",
                    "limit 10",
                ],
                view=cw.LogQueryVisualizationType.TABLE, width=12),
        )
        dash.add_widgets(
            cw.GraphWidget(title="API requests and errors",
                           left=[api_count], right=[api_4xx, api_5xx], width=8),
            cw.GraphWidget(title="API p95 latency (ms)", left=[api_latency], width=8),
            cw.GraphWidget(title="Lambda errors",
                           left=[ingest.metric_errors(period=five_min, label="ingest"),
                                 presets.metric_errors(period=five_min, label="presets")],
                           width=8),
        )
        dash.add_widgets(
            cw.GraphWidget(title="Lambda p95 duration (ms)",
                           left=[ingest.metric_duration(period=five_min, statistic="p95", label="ingest"),
                                 presets.metric_duration(period=five_min, statistic="p95", label="presets")],
                           width=12),
            cw.GraphWidget(title="DynamoDB consumed capacity",
                           left=[table.metric_consumed_write_capacity_units(period=five_min),
                                 table.metric_consumed_read_capacity_units(period=five_min)],
                           width=12),
        )

        # ---- Cost guard --------------------------------------------------
        # Account-wide on purpose: on a personal account any surprise spend
        # matters, not only this stack's. Alerts at 80% actual or forecast.
        if alert_email:
            budgets.CfnBudget(
                self, "MonthlyBudget",
                budget=budgets.CfnBudget.BudgetDataProperty(
                    budget_type="COST", time_unit="MONTHLY",
                    budget_limit=budgets.CfnBudget.SpendProperty(
                        amount=monthly_budget_usd, unit="USD"),
                ),
                notifications_with_subscribers=[
                    budgets.CfnBudget.NotificationWithSubscribersProperty(
                        notification=budgets.CfnBudget.NotificationProperty(
                            comparison_operator="GREATER_THAN", notification_type=ntype,
                            threshold=80, threshold_type="PERCENTAGE"),
                        subscribers=[budgets.CfnBudget.SubscriberProperty(
                            subscription_type="EMAIL", address=alert_email)],
                    ) for ntype in ("ACTUAL", "FORECASTED")
                ],
            )

        CfnOutput(self, "ApiUrl", value=api.api_endpoint,
                  description="Paste into the launcher's Settings > Community API URL")
        CfnOutput(self, "DashboardName", value=dash.dashboard_name)
        CfnOutput(self, "ReportsBucketName", value=bucket.bucket_name)
        CfnOutput(self, "TableName", value=table.table_name)
