import * as path from "node:path";
import { CfnOutput, Duration, Stack, StackProps } from "aws-cdk-lib";
import * as apigw from "aws-cdk-lib/aws-apigatewayv2";
import { HttpJwtAuthorizer } from "aws-cdk-lib/aws-apigatewayv2-authorizers";
import { HttpLambdaIntegration } from "aws-cdk-lib/aws-apigatewayv2-integrations";
import * as budgets from "aws-cdk-lib/aws-budgets";
import * as cloudwatch from "aws-cdk-lib/aws-cloudwatch";
import * as cwActions from "aws-cdk-lib/aws-cloudwatch-actions";
import * as cognito from "aws-cdk-lib/aws-cognito";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as sns from "aws-cdk-lib/aws-sns";
import * as subs from "aws-cdk-lib/aws-sns-subscriptions";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as tasks from "aws-cdk-lib/aws-stepfunctions-tasks";
import { Construct } from "constructs";

export interface BackendStackProps extends StackProps {
  envName: string;
  table: dynamodb.ITableV2;
  mediaBucket: s3.IBucket;
  userPool: cognito.IUserPool;
  client: cognito.IUserPoolClient;
  bedrockModelId: string;
  bedrockAllowedRegions: string[];
  alarmEmail?: string;
  monthlyBudgetUsd: number;
  extractConcurrency?: number;
}

const ROOT = path.resolve(__dirname, "../../..");
const POLL_SECONDS = 15;
const MAX_POLLS = 120; // 30 minutes, matches the 30-minute audio cap

/** API (HTTP API + Lambda), workflow (Step Functions + Transcribe + Bedrock)
 *  and observability. One stack keeps IAM grants free of cross-stack cycles. */
export class BackendStack extends Stack {
  readonly api: apigw.HttpApi;

  constructor(scope: Construct, id: string, props: BackendStackProps) {
    super(scope, id, props);
    const { table, mediaBucket } = props;

    const code = lambda.Code.fromAsset(path.join(ROOT, "backend/src"), {
      exclude: ["**/__pycache__/**", "**/*.pyc"],
    });
    const deps = new lambda.LayerVersion(this, "Deps", {
      code: lambda.Code.fromAsset(path.join(ROOT, "backend/.build/layer")),
      compatibleRuntimes: [lambda.Runtime.PYTHON_3_12],
      compatibleArchitectures: [lambda.Architecture.ARM_64],
      description: "pydantic, strands-agents (built by scripts/build_layer.sh)",
    });

    const baseEnv = {
      APP_MODE: "aws",
      TABLE_NAME: table.tableName,
      MEDIA_BUCKET: mediaBucket.bucketName,
      POWERTOOLS_SERVICE_NAME: "andaaz",
    };
    const fn = (name: string, handler: string, opts: Partial<lambda.FunctionProps> = {}) =>
      new lambda.Function(this, name, {
        runtime: lambda.Runtime.PYTHON_3_12,
        architecture: lambda.Architecture.ARM_64,
        code,
        layers: [deps],
        handler,
        memorySize: 512,
        timeout: Duration.seconds(15),
        tracing: lambda.Tracing.ACTIVE,
        logGroup: new logs.LogGroup(this, `${name}Logs`, { retention: logs.RetentionDays.TWO_WEEKS }),
        environment: baseEnv,
        ...opts,
      });

    // ------------------------------------------------------------ workers
    const setStatusFn = fn("SetStatusFn", "andaaz.workers.tasks.set_status");
    const markFailedFn = fn("MarkFailedFn", "andaaz.workers.tasks.mark_failed");
    const extractFn = fn("ExtractFn", "andaaz.workers.tasks.extract", {
      memorySize: 1024,
      timeout: Duration.minutes(5),
      // cost guard; new accounts have a 10-execution account limit, so only reserve when set
      reservedConcurrentExecutions: props.extractConcurrency,
      environment: { ...baseEnv, BEDROCK_MODEL_ID: props.bedrockModelId },
    });
    for (const f of [setStatusFn, markFailedFn, extractFn]) table.grantReadWriteData(f);
    mediaBucket.grantRead(extractFn, "users/*/jobs/*/transcript/*");
    mediaBucket.grantPut(extractFn, "users/*/jobs/*/transcript.json");

    // Bedrock: only the configured model / inference profile, only in
    // explicitly approved Regions (data-residency gate).
    if (props.bedrockModelId) {
      const isProfile = /^(apac|us|eu|global|jp|au|ca|in)\./.test(props.bedrockModelId);
      const baseModel = props.bedrockModelId.replace(/^(apac|us|eu|global|jp|au|ca|in)\./, "");
      const resources = props.bedrockAllowedRegions.map(
        (r) => `arn:aws:bedrock:${r}::foundation-model/${baseModel}`,
      );
      if (isProfile) {
        resources.push(`arn:aws:bedrock:${this.region}:${this.account}:inference-profile/${props.bedrockModelId}`);
      }
      extractFn.addToRolePolicy(new iam.PolicyStatement({
        actions: ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
        resources,
      }));
    }

    // ----------------------------------------------------------- workflow
    const setStatus = (status: string) =>
      new tasks.LambdaInvoke(this, `Status${status}`, {
        lambdaFunction: setStatusFn,
        payload: sfn.TaskInput.fromObject({
          "user_id.$": "$.user_id", "job_id.$": "$.job_id", status,
        }),
        resultPath: sfn.JsonPath.DISCARD,
        retryOnServiceExceptions: true,
      });

    const startTranscribe = new tasks.CallAwsService(this, "StartTranscription", {
      service: "transcribe",
      action: "startTranscriptionJob",
      parameters: {
        TranscriptionJobName: sfn.JsonPath.stringAt("$.job_id"),
        LanguageCode: sfn.JsonPath.stringAt("$.language_code"),
        Media: {
          MediaFileUri: sfn.JsonPath.format(`s3://${mediaBucket.bucketName}/{}`, sfn.JsonPath.stringAt("$.media_key")),
        },
        OutputBucketName: mediaBucket.bucketName,
        OutputKey: sfn.JsonPath.format("users/{}/jobs/{}/transcript/", sfn.JsonPath.stringAt("$.user_id"), sfn.JsonPath.stringAt("$.job_id")),
      },
      iamResources: [`arn:aws:transcribe:${this.region}:${this.account}:transcription-job/*`],
      resultPath: sfn.JsonPath.DISCARD,
    });
    startTranscribe.addRetry({ errors: ["Transcribe.LimitExceededException", "Transcribe.InternalFailureException"], maxAttempts: 3, backoffRate: 2, interval: Duration.seconds(5), jitterStrategy: sfn.JitterType.FULL });

    const initPolls = new sfn.Pass(this, "InitPolls", { result: sfn.Result.fromNumber(0), resultPath: "$.polls" });
    const wait = new sfn.Wait(this, "WaitForTranscript", { time: sfn.WaitTime.duration(Duration.seconds(POLL_SECONDS)) });
    const getJob = new tasks.CallAwsService(this, "GetTranscription", {
      service: "transcribe",
      action: "getTranscriptionJob",
      parameters: { TranscriptionJobName: sfn.JsonPath.stringAt("$.job_id") },
      iamResources: [`arn:aws:transcribe:${this.region}:${this.account}:transcription-job/*`],
      resultSelector: { "status.$": "$.TranscriptionJob.TranscriptionJobStatus" },
      resultPath: "$.transcribe",
    });
    getJob.addRetry({ errors: ["States.ALL"], maxAttempts: 3, interval: Duration.seconds(2), backoffRate: 2 });
    const incPolls = new sfn.Pass(this, "IncrementPolls", {
      parameters: { "v.$": "States.MathAdd($.polls, 1)" },
      resultPath: "$.pollsTmp",
    });
    const copyPolls = new sfn.Pass(this, "StorePolls", { inputPath: "$.pollsTmp.v", resultPath: "$.polls" });

    const extract = new tasks.LambdaInvoke(this, "ExtractRecipe", {
      lambdaFunction: extractFn,
      payload: sfn.TaskInput.fromObject({
        "user_id.$": "$.user_id", "job_id.$": "$.job_id", "language_code.$": "$.language_code",
      }),
      payloadResponseOnly: true,
      resultPath: "$.result",
      taskTimeout: sfn.Timeout.duration(Duration.minutes(6)),
    });
    extract.addRetry({ errors: ["ModelOutputInvalid"], maxAttempts: 2, interval: Duration.seconds(2) });
    extract.addRetry({ errors: ["ThrottlingException", "ServiceUnavailableException", "Lambda.TooManyRequestsException"], maxAttempts: 4, interval: Duration.seconds(5), backoffRate: 2, jitterStrategy: sfn.JitterType.FULL });

    const markFailed = new tasks.LambdaInvoke(this, "MarkFailed", {
      lambdaFunction: markFailedFn,
      payload: sfn.TaskInput.fromObject({ "user_id.$": "$.user_id", "job_id.$": "$.job_id", "error.$": "$.error" }),
      resultPath: sfn.JsonPath.DISCARD,
    }).next(new sfn.Fail(this, "Failed", { error: "JobFailed" }));

    // The whole pipeline runs inside one Parallel so a single Catch records
    // any terminal error as a visible FAILED job state (no silent failures).
    const processing = new sfn.Parallel(this, "Process", { resultPath: sfn.JsonPath.DISCARD });
    const pollLoop = wait.next(getJob).next(
      new sfn.Choice(this, "TranscriptReady?")
        .when(sfn.Condition.stringEquals("$.transcribe.status", "COMPLETED"), extract)
        .when(sfn.Condition.stringEquals("$.transcribe.status", "FAILED"),
          new sfn.Fail(this, "TranscribeFailed", { error: "TranscribeFailed" }))
        .when(sfn.Condition.numberGreaterThanEquals("$.polls", MAX_POLLS),
          new sfn.Fail(this, "TranscribeTimeout", { error: "TranscribeTimeout" }))
        .otherwise(incPolls.next(copyPolls).next(wait)),
    );
    processing.branch(setStatus("TRANSCRIBING").next(startTranscribe).next(initPolls).next(pollLoop));
    processing.addCatch(markFailed, { resultPath: "$.error" });

    const stateMachine = new sfn.StateMachine(this, "Pipeline", {
      stateMachineType: sfn.StateMachineType.STANDARD,
      definitionBody: sfn.DefinitionBody.fromChainable(processing.next(new sfn.Succeed(this, "Done"))),
      timeout: Duration.minutes(45),
      tracingEnabled: true,
      logs: {
        destination: new logs.LogGroup(this, "PipelineLogs", { retention: logs.RetentionDays.TWO_WEEKS }),
        level: sfn.LogLevel.ERROR,
        includeExecutionData: false, // never log transcripts
      },
    });
    // Transcribe reads input / writes output using the caller's (state machine) permissions.
    mediaBucket.grantRead(stateMachine, "users/*/jobs/*/audio.*");
    mediaBucket.grantPut(stateMachine, "users/*/jobs/*/transcript/*");

    // ---------------------------------------------------------------- API
    const apiFn = fn("ApiFn", "andaaz.api.app.handler", {
      environment: { ...baseEnv, STATE_MACHINE_ARN: stateMachine.stateMachineArn },
    });
    table.grantReadWriteData(apiFn);
    mediaBucket.grantReadWrite(apiFn, "users/*");
    mediaBucket.grantDelete(apiFn, "users/*");
    stateMachine.grantStartExecution(apiFn);
    apiFn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["transcribe:DeleteTranscriptionJob"],
      resources: [`arn:aws:transcribe:${this.region}:${this.account}:transcription-job/*`],
    }));

    const authorizer = new HttpJwtAuthorizer("Cognito",
      `https://cognito-idp.${this.region}.amazonaws.com/${props.userPool.userPoolId}`,
      { jwtAudience: [props.client.userPoolClientId] });
    const accessLogs = new logs.LogGroup(this, "ApiAccessLogs", { retention: logs.RetentionDays.TWO_WEEKS });
    this.api = new apigw.HttpApi(this, "Api", {
      description: "Andaaz Se API",
      createDefaultStage: false,
      defaultAuthorizer: authorizer,
    });
    const stage = this.api.addStage("default", {
      stageName: "$default",
      autoDeploy: true,
      throttle: { rateLimit: 20, burstLimit: 40 },
    });
    const cfnStage = stage.node.defaultChild as apigw.CfnStage;
    cfnStage.accessLogSettings = {
      destinationArn: accessLogs.logGroupArn,
      format: JSON.stringify({
        requestId: "$context.requestId", sub: "$context.authorizer.claims.sub", route: "$context.routeKey",
        status: "$context.status", latency: "$context.responseLatency", ip: "$context.identity.sourceIp",
      }),
    };
    const integration = new HttpLambdaIntegration("ApiIntegration", apiFn);
    const routes: [apigw.HttpMethod, string][] = [
      [apigw.HttpMethod.POST, "/api/v1/uploads/presign"],
      [apigw.HttpMethod.POST, "/api/v1/jobs"],
      [apigw.HttpMethod.GET, "/api/v1/jobs/{job_id}"],
      [apigw.HttpMethod.GET, "/api/v1/recipes"],
      [apigw.HttpMethod.GET, "/api/v1/recipes/{recipe_id}"],
      [apigw.HttpMethod.GET, "/api/v1/recipes/{recipe_id}/transcript"],
      [apigw.HttpMethod.PATCH, "/api/v1/recipes/{recipe_id}"],
      [apigw.HttpMethod.DELETE, "/api/v1/recipes/{recipe_id}"],
      [apigw.HttpMethod.POST, "/api/v1/recipes/{recipe_id}/clarifications"],
      [apigw.HttpMethod.POST, "/api/v1/recipes/{recipe_id}/scale"],
    ];
    for (const [method, p] of routes) this.api.addRoutes({ path: p, methods: [method], integration });

    // ------------------------------------------------------- observability
    const topic = new sns.Topic(this, "Alarms", { enforceSSL: true });
    if (props.alarmEmail) topic.addSubscription(new subs.EmailSubscription(props.alarmEmail));
    const alarm = (name: string, metric: cloudwatch.IMetric, threshold = 1) => {
      const a = new cloudwatch.Alarm(this, name, {
        metric, threshold, evaluationPeriods: 1,
        comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      });
      a.addAlarmAction(new cwActions.SnsAction(topic));
      return a;
    };
    alarm("PipelineFailures", stateMachine.metricFailed({ period: Duration.minutes(5) }), 3);
    alarm("ApiErrors", apiFn.metricErrors({ period: Duration.minutes(5) }), 5);
    alarm("ExtractErrors", extractFn.metricErrors({ period: Duration.minutes(5) }), 3);
    alarm("ExtractThrottles", extractFn.metricThrottles({ period: Duration.minutes(5) }), 5);

    new cloudwatch.Dashboard(this, "Dashboard", {
      widgets: [[
        new cloudwatch.GraphWidget({ title: "Pipeline", left: [stateMachine.metricStarted(), stateMachine.metricSucceeded(), stateMachine.metricFailed()] }),
        new cloudwatch.GraphWidget({ title: "Extract duration", left: [extractFn.metricDuration()] }),
        new cloudwatch.GraphWidget({ title: "API errors", left: [apiFn.metricErrors(), apiFn.metricInvocations()] }),
      ]],
    });

    if (props.alarmEmail) {
      new budgets.CfnBudget(this, "Budget", {
        budget: {
          budgetType: "COST", timeUnit: "MONTHLY",
          budgetLimit: { amount: props.monthlyBudgetUsd, unit: "USD" },
          costFilters: { TagKeyValue: [`user:project$andaaz-se`] },
        },
        notificationsWithSubscribers: [50, 80, 100].map((pct) => ({
          notification: { comparisonOperator: "GREATER_THAN", notificationType: "ACTUAL", threshold: pct, thresholdType: "PERCENTAGE" },
          subscribers: [{ subscriptionType: "EMAIL", address: props.alarmEmail! }],
        })),
      });
    }

    new CfnOutput(this, "ApiUrl", { value: this.api.apiEndpoint });
    new CfnOutput(this, "StateMachineArn", { value: stateMachine.stateMachineArn });
  }
}
