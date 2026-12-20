import assert from "node:assert/strict";
import { test } from "node:test";
import { App } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { BackendStack } from "../lib/backend-stack.ts";
import { DataStack } from "../lib/data-stack.ts";
import { EdgeStack } from "../lib/edge-stack.ts";
import { IdentityStack } from "../lib/identity-stack.ts";

const app = new App();
const env = { account: "111111111111", region: "ap-south-1" };
const data = new DataStack(app, "D", { env, envName: "test", devOrigins: [] });
const id = new IdentityStack(app, "I", { env, envName: "test" });
const backend = new BackendStack(app, "B", {
  env, envName: "test", table: data.table, mediaBucket: data.mediaBucket, userPool: id.userPool,
  client: id.client, bedrockModelId: "apac.example-model-v1:0", bedrockAllowedRegions: ["ap-south-1", "ap-southeast-1"],
  monthlyBudgetUsd: 30,
});
const edge = new EdgeStack(app, "E", { env, envName: "test", api: backend.api, mediaBucketRegionalDomain: "m.s3.ap-south-1.amazonaws.com" });
const t = { data: Template.fromStack(data), id: Template.fromStack(id), backend: Template.fromStack(backend), edge: Template.fromStack(edge) };

test("all buckets block public access and enforce TLS", () => {
  for (const tpl of [t.data, t.edge]) {
    tpl.allResourcesProperties("AWS::S3::Bucket", {
      PublicAccessBlockConfiguration: { BlockPublicAcls: true, BlockPublicPolicy: true, IgnorePublicAcls: true, RestrictPublicBuckets: true },
    });
    tpl.hasResourceProperties("AWS::S3::BucketPolicy", {
      PolicyDocument: { Statement: Match.arrayWith([Match.objectLike({ Effect: "Deny", Condition: { Bool: { "aws:SecureTransport": "false" } } })]) },
    });
  }
});

test("table has PITR", () => {
  t.data.hasResourceProperties("AWS::DynamoDB::GlobalTable", {
    Replicas: Match.arrayWith([Match.objectLike({ PointInTimeRecoverySpecification: { PointInTimeRecoveryEnabled: true } })]),
  });
});

test("SPA client has no secret and uses SRP", () => {
  t.id.hasResourceProperties("AWS::Cognito::UserPoolClient", { GenerateSecret: false, ExplicitAuthFlows: Match.arrayWith(["ALLOW_USER_SRP_AUTH"]) });
});

test("every API route requires the JWT authorizer", () => {
  const routes = t.backend.findResources("AWS::ApiGatewayV2::Route");
  assert.equal(Object.keys(routes).length, 10);
  for (const r of Object.values(routes)) assert.equal(r.Properties.AuthorizationType, "JWT");
  t.backend.hasResourceProperties("AWS::ApiGatewayV2::Authorizer", { AuthorizerType: "JWT" });
});

test("Bedrock access is scoped to the configured model and approved regions", () => {
  const json = JSON.stringify(t.backend.toJSON());
  assert.ok(json.includes("arn:aws:bedrock:ap-south-1::foundation-model/example-model-v1:0"));
  assert.ok(json.includes("arn:aws:bedrock:ap-southeast-1::foundation-model/example-model-v1:0"));
  assert.ok(!json.includes("arn:aws:bedrock:*"));
});

test("state machine is STANDARD, traced, and does not log execution data", () => {
  t.backend.hasResourceProperties("AWS::StepFunctions::StateMachine", {
    StateMachineType: "STANDARD",
    TracingConfiguration: { Enabled: true },
    LoggingConfiguration: Match.objectLike({ IncludeExecutionData: false }),
  });
});

test("no IAM statement grants Action '*'", () => {
  for (const tpl of Object.values(t)) {
    for (const p of Object.values(tpl.findResources("AWS::IAM::Policy"))) {
      for (const s of p.Properties.PolicyDocument.Statement) assert.notEqual(s.Action, "*");
    }
  }
});

test("India-only profile grants only Mumbai + Hyderabad", () => {
  const a = new App();
  const d = new DataStack(a, "D2", { env, envName: "test", devOrigins: [] });
  const i2 = new IdentityStack(a, "I2", { env, envName: "test" });
  const b = new BackendStack(a, "B2", { env, envName: "test", table: d.table, mediaBucket: d.mediaBucket, userPool: i2.userPool,
    client: i2.client, bedrockModelId: "in.anthropic.claude-haiku-5-5", bedrockAllowedRegions: ["ap-south-1", "ap-south-2"], monthlyBudgetUsd: 30 });
  const json = JSON.stringify(Template.fromStack(b).toJSON());
  assert.ok(json.includes("arn:aws:bedrock:ap-south-2::foundation-model/anthropic.claude-haiku-5-5"));
  assert.ok(json.includes(":inference-profile/in.anthropic.claude-haiku-5-5"));
  assert.ok(!/arn:aws:bedrock:(us|eu|ap-northeast|ap-southeast)/.test(json));
});

test("CloudFront: OAC on S3, /api/* uncached to API Gateway, CSP set", () => {
  t.edge.resourceCountIs("AWS::CloudFront::OriginAccessControl", 1);
  t.edge.hasResourceProperties("AWS::CloudFront::Distribution", {
    DistributionConfig: Match.objectLike({
      CacheBehaviors: [Match.objectLike({ PathPattern: "/api/*", ViewerProtocolPolicy: "https-only" })],
    }),
  });
  t.edge.hasResourceProperties("AWS::CloudFront::ResponseHeadersPolicy", {
    ResponseHeadersPolicyConfig: Match.objectLike({
      SecurityHeadersConfig: Match.objectLike({ ContentSecurityPolicy: Match.objectLike({ ContentSecurityPolicy: Match.stringLikeRegexp("frame-ancestors 'none'") }) }),
    }),
  });
});
