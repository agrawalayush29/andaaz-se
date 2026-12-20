import { Annotations, IAspect, Stack } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";
import * as s3 from "aws-cdk-lib/aws-s3";
import { IConstruct } from "constructs";

/** Synth-time policy checks: fail synth on obviously unsafe resources. */
export class SecurityChecks implements IAspect {
  visit(node: IConstruct): void {
    if (node instanceof s3.CfnBucket) {
      const pab = Stack.of(node).resolve(node.publicAccessBlockConfiguration);
      if (!pab || !pab.blockPublicAcls || !pab.blockPublicPolicy || !pab.ignorePublicAcls || !pab.restrictPublicBuckets) {
        // CDK's internal asset/auto-delete helpers do not create buckets, so any bucket here is ours.
        Annotations.of(node).addError("S3 bucket must block all public access");
      }
      if (node.websiteConfiguration) Annotations.of(node).addError("S3 website hosting is not allowed; use CloudFront OAC");
    }
    if (node instanceof iam.CfnPolicy || node instanceof iam.CfnRole) {
      const doc = JSON.stringify(Stack.of(node).resolve(
        node instanceof iam.CfnPolicy ? node.policyDocument : node.managedPolicyArns,
      ) ?? "");
      if (doc.includes("AdministratorAccess")) Annotations.of(node).addError("AdministratorAccess is not allowed");
      if (/"Action":"\*"/.test(doc)) Annotations.of(node).addError("Wildcard IAM actions are not allowed");
    }
  }
}
