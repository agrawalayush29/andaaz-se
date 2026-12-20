#!/usr/bin/env node
import { App, Aspects, Tags } from "aws-cdk-lib";
import { BackendStack } from "../lib/backend-stack.ts";
import { DataStack } from "../lib/data-stack.ts";
import { EdgeStack } from "../lib/edge-stack.ts";
import { IdentityStack } from "../lib/identity-stack.ts";
import { SecurityChecks } from "../lib/security-checks.ts";

const app = new App();
const ctx = <T>(k: string): T => app.node.tryGetContext(k) as T;

const envName = ctx<string>("envName") ?? "dev";
const region = ctx<string>("region") ?? "ap-south-1";
const env = { account: process.env.CDK_DEFAULT_ACCOUNT, region };
const prefix = `Andaaz-${envName}`;

const data = new DataStack(app, `${prefix}-Data`, { env, envName, devOrigins: envName === "prod" ? [] : ctx<string[]>("devOrigins") ?? [] });
const identity = new IdentityStack(app, `${prefix}-Identity`, { env, envName });
const backend = new BackendStack(app, `${prefix}-Backend`, {
  env, envName,
  table: data.table,
  mediaBucket: data.mediaBucket,
  userPool: identity.userPool,
  client: identity.client,
  bedrockModelId: ctx<string>("bedrockModelId") ?? "",
  bedrockAllowedRegions: ctx<string[]>("bedrockAllowedRegions") ?? [region],
  alarmEmail: ctx<string>("alarmEmail") || undefined,
  monthlyBudgetUsd: Number(ctx<number>("monthlyBudgetUsd") ?? 30),
  extractConcurrency: ctx<number>("extractConcurrency") ? Number(ctx<number>("extractConcurrency")) : undefined,
});
new EdgeStack(app, `${prefix}-Edge`, {
  env, envName,
  api: backend.api,
  mediaBucketRegionalDomain: data.mediaBucket.bucketRegionalDomainName,
});

Tags.of(app).add("project", "andaaz-se");
Tags.of(app).add("env", envName);
Aspects.of(app).add(new SecurityChecks());
