import * as fs from "node:fs";
import * as path from "node:path";
import { CfnOutput, Duration, Fn, RemovalPolicy, Stack, StackProps } from "aws-cdk-lib";
import * as apigw from "aws-cdk-lib/aws-apigatewayv2";
import * as cf from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as s3deploy from "aws-cdk-lib/aws-s3-deployment";
import { Construct } from "constructs";

export interface EdgeStackProps extends StackProps {
  envName: string;
  api: apigw.IHttpApi;
  mediaBucketRegionalDomain: string;
}

const DIST = path.resolve(__dirname, "../../../frontend/dist");

/** Single origin: CloudFront serves the SPA from a private S3 bucket (OAC)
 *  and forwards /api/* to API Gateway, so the browser never needs CORS for
 *  the API. */
export class EdgeStack extends Stack {
  constructor(scope: Construct, id: string, props: EdgeStackProps) {
    super(scope, id, props);
    const prod = props.envName === "prod";

    const site = new s3.Bucket(this, "Site", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      removalPolicy: prod ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY,
      autoDeleteObjects: !prod,
    });

    // SPA routing only on the S3 behaviour (distribution-wide error pages
    // would also rewrite API 404s into index.html).
    const spaRewrite = new cf.Function(this, "SpaRewrite", {
      runtime: cf.FunctionRuntime.JS_2_0,
      code: cf.FunctionCode.fromInline(
        "function handler(event){var r=event.request;if(!r.uri.includes('.')){r.uri='/index.html';}return r;}",
      ),
    });

    const cognitoHost = `https://cognito-idp.${this.region}.amazonaws.com`;
    const headers = new cf.ResponseHeadersPolicy(this, "Headers", {
      securityHeadersBehavior: {
        contentSecurityPolicy: {
          override: true,
          contentSecurityPolicy: [
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self' 'unsafe-inline'",
            "font-src 'self'",
            `connect-src 'self' ${cognitoHost} https://${props.mediaBucketRegionalDomain}`,
            `img-src 'self' data: blob: https://${props.mediaBucketRegionalDomain}`,
            `media-src 'self' blob: https://${props.mediaBucketRegionalDomain}`,
            "frame-ancestors 'none'",
            "base-uri 'self'",
            "form-action 'self'",
          ].join("; "),
        },
        strictTransportSecurity: { accessControlMaxAge: Duration.days(365), includeSubdomains: true, override: true },
        contentTypeOptions: { override: true },
        frameOptions: { frameOption: cf.HeadersFrameOption.DENY, override: true },
        referrerPolicy: { referrerPolicy: cf.HeadersReferrerPolicy.STRICT_ORIGIN_WHEN_CROSS_ORIGIN, override: true },
      },
      customHeadersBehavior: {
        customHeaders: [{ header: "Permissions-Policy", value: "microphone=(self), camera=(self), geolocation=()", override: true }],
      },
    });

    const apiDomain = Fn.select(2, Fn.split("/", props.api.apiEndpoint));
    const dist = new cf.Distribution(this, "Cdn", {
      defaultRootObject: "index.html",
      httpVersion: cf.HttpVersion.HTTP2_AND_3,
      priceClass: cf.PriceClass.PRICE_CLASS_200, // includes India edge locations
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(site),
        viewerProtocolPolicy: cf.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        responseHeadersPolicy: headers,
        functionAssociations: [{ function: spaRewrite, eventType: cf.FunctionEventType.VIEWER_REQUEST }],
      },
      additionalBehaviors: {
        "/api/*": {
          origin: new origins.HttpOrigin(apiDomain, { protocolPolicy: cf.OriginProtocolPolicy.HTTPS_ONLY }),
          viewerProtocolPolicy: cf.ViewerProtocolPolicy.HTTPS_ONLY,
          allowedMethods: cf.AllowedMethods.ALLOW_ALL,
          cachePolicy: cf.CachePolicy.CACHING_DISABLED,
          originRequestPolicy: cf.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
          responseHeadersPolicy: headers,
        },
      },
    });

    if (fs.existsSync(path.join(DIST, "index.html"))) {
      new s3deploy.BucketDeployment(this, "DeploySite", {
        sources: [s3deploy.Source.asset(DIST)],
        destinationBucket: site,
        distribution: dist,
        distributionPaths: ["/*"],
      });
    }

    new CfnOutput(this, "AppUrl", { value: `https://${dist.distributionDomainName}` });
    new CfnOutput(this, "SiteBucket", { value: site.bucketName });
  }
}
