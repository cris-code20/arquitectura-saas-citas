const {
  App,
  CustomResource,
  custom_resources: cr,
  aws_sns: sns,
  aws_sns_subscriptions: subscriptions,
  aws_cloudwatch_actions: actions,
  Stack,
  Duration,
  RemovalPolicy,
  CfnOutput,
  Fn,
  Aws,
  aws_ec2: ec2,
  aws_rds: rds,
  aws_cognito: cognito,
  aws_lambda: lambda,
  aws_logs: logs,
  aws_apigatewayv2: gateway,
  aws_apigatewayv2_integrations: integrations,
  aws_apigatewayv2_authorizers: auth,
  aws_sqs: sqs,
  aws_lambda_event_sources: sources,
  aws_secretsmanager: sm,
  aws_s3: s3,
  aws_iam: iam,
  aws_scheduler: scheduler,
  aws_cloudwatch: cw,
  aws_amplify: amplify,
} = require("aws-cdk-lib");
const path = require("node:path");
const app = new App();
const stage = app.node.tryGetContext("stage") || "dev";
if (!["dev", "staging", "prod"].includes(stage))
  throw Error("stage incorrecto");
const prod = stage === "prod";
const stack = new Stack(app, "Turno-" + stage);
const web = app.node.tryGetContext("web") || "https://turno.example.invalid";
const operatorEmail = app.node.tryGetContext("alarmEmail");
if (
  stage !== "dev" &&
  (!operatorEmail ||
    !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(operatorEmail) ||
    !/^https:\/\/[a-z0-9.-]+$/i.test(web) ||
    web.endsWith(".invalid"))
)
  throw Error("Configura web HTTPS y alarmEmail para staging y prod");
const alerts = new sns.Topic(stack, "Alertas", { enforceSSL: true });
if (operatorEmail)
  alerts.addSubscription(new subscriptions.EmailSubscription(operatorEmail));
const vpc = new ec2.Vpc(stack, "Red", {
  maxAzs: 2,
  natGateways: prod ? 2 : 1,
  subnetConfiguration: [
    { name: "public", subnetType: ec2.SubnetType.PUBLIC },
    { name: "backend", subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS },
    { name: "datos", subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
  ],
});
const group = new ec2.SecurityGroup(stack, "Backend", { vpc });
const db = new rds.DatabaseInstance(stack, "Citas", {
  vpc,
  vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
  engine: rds.DatabaseInstanceEngine.postgres({
    version: rds.PostgresEngineVersion.of("17", "17"),
  }),
  databaseName: "turno",
  credentials: rds.Credentials.fromGeneratedSecret("turno_owner"),
  allocatedStorage: 25,
  instanceType: ec2.InstanceType.of(
    ec2.InstanceClass.T4G,
    prod ? ec2.InstanceSize.MEDIUM : ec2.InstanceSize.MICRO,
  ),
  storageEncrypted: true,
  publiclyAccessible: false,
  multiAz: prod,
  backupRetention: Duration.days(prod ? 30 : 7),
  removalPolicy: RemovalPolicy.SNAPSHOT,
  deletionProtection: prod,
});
db.connections.allowDefaultPortFrom(group);
const runtime = new sm.Secret(stack, "Runtime", {
  generateSecretString: {
    secretStringTemplate: JSON.stringify({ username: "turno_runtime" }),
    generateStringKey: "password",
    excludePunctuation: true,
    passwordLength: 40,
  },
});
const bucket = new s3.Bucket(stack, "Privado", {
  blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
  enforceSSL: true,
  encryption: s3.BucketEncryption.KMS_MANAGED,
  versioned: true,
  cors: [
    {
      allowedMethods: [s3.HttpMethods.POST],
      allowedOrigins: [web],
      allowedHeaders: ["*"],
    },
  ],
});
const pool = new cognito.UserPool(stack, "Usuarios", {
  signInAliases: { email: true },
  selfSignUpEnabled: true,
  deletionProtection: prod,
  removalPolicy: RemovalPolicy.RETAIN,
  autoVerify: { email: true },
  mfa: cognito.Mfa.REQUIRED,
  mfaSecondFactor: { otp: true, sms: false },
  accountRecovery: cognito.AccountRecovery.EMAIL_ONLY,
});
new cognito.CfnUserPoolGroup(stack, "Operadores", {
  userPoolId: pool.userPoolId,
  groupName: "superadmin",
});
const domain = pool.addDomain("Login", {
  cognitoDomain: {
    domainPrefix: Fn.join("-", ["turno", stage, Aws.ACCOUNT_ID, Aws.REGION]),
  },
});
function client(name, redirect) {
  return pool.addClient(name, {
    generateSecret: false,
    preventUserExistenceErrors: true,
    oAuth: {
      flows: { authorizationCodeGrant: true },
      scopes: [
        cognito.OAuthScope.OPENID,
        cognito.OAuthScope.EMAIL,
        cognito.OAuthScope.PHONE,
      ],
      callbackUrls: [redirect],
      logoutUrls: [redirect],
    },
  }).userPoolClientId;
}
const webId = client("Web", web + "/"),
  mobile = client("Movil", "turnocitas://callback");
const dlq = new sqs.Queue(stack, "Errores", {
  retentionPeriod: Duration.days(14),
  enforceSSL: true,
});
const queue = new sqs.Queue(stack, "Avisos", {
  visibilityTimeout: Duration.seconds(360),
  deadLetterQueue: { queue: dlq, maxReceiveCount: 5 },
  enforceSSL: true,
});
function fn(name, handler, env, concurrency) {
  const code = lambda.DockerImageCode.fromImageAsset(
    path.join(__dirname, "../backend"),
    handler ? { target: "tasks", cmd: [handler] } : { target: "api" },
  );
  const func = new lambda.DockerImageFunction(stack, name, {
    code,
    vpc,
    securityGroups: [group],
    vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS },
    environment: {
      STAGE: stage,
      DATABASE_SECRET: runtime.secretArn,
      DB_HOST: db.dbInstanceEndpointAddress,
      ...env,
    },
    timeout: Duration.seconds(handler ? 60 : 28),
    memorySize: 512,
    reservedConcurrentExecutions: concurrency,
    logGroup: new logs.LogGroup(stack, name + "Logs", {
      retention: logs.RetentionDays.ONE_MONTH,
    }),
  });
  runtime.grantRead(func);
  return func;
}
const migration = fn(
  "Migrar",
  "app.db.handler",
  { ADMIN_SECRET: db.secret.secretArn },
  1,
);
db.secret.grantRead(migration);
const provider = new cr.Provider(stack, "SchemaProvider", {
  onEventHandler: migration,
});
const crypto = require("node:crypto"),
  fs = require("node:fs");
const sqlDir = path.join(__dirname, "../backend/migrations");
const digest = crypto.createHash("sha256");
for (const filename of fs
  .readdirSync(sqlDir)
  .filter((x) => x.endsWith(".sql"))
  .sort())
  digest.update(filename).update(fs.readFileSync(path.join(sqlDir, filename)));
const schema = new CustomResource(stack, "Schema", {
  serviceToken: provider.serviceToken,
  properties: {
    Version: digest.digest("hex"),
    Secret: runtime.secretArn,
    Instance: db.instanceIdentifier,
  },
});
const email = app.node.tryGetContext("email");
const waArn = app.node.tryGetContext("waArn");
const whatsApp =
  waArn &&
  ["waId", "waTemplate", "waVersion"].every((k) => app.node.tryGetContext(k));

const api = fn(
  "API",
  null,
  {
    AUTH_DOMAIN: domain.baseUrl(),
    EMAIL_ENABLED: email ? "1" : "",
    WA_ENABLED: whatsApp ? "1" : "",
    ISSUER: pool.userPoolProviderUrl,
    CLIENT_IDS: Fn.join(",", [webId, mobile]),
    WEB_ORIGIN: web,
    BUCKET: bucket.bucketName,
  },
  5,
);
api.node.addDependency(schema);
bucket.grantPut(api);
bucket.grantRead(api);
const jobs = fn("Tareas", "app.jobs.run", { QUEUE_URL: queue.queueUrl }, 1);
queue.grantSendMessages(jobs);
const worker = fn(
  "Entregas",
  "app.jobs.worker",
  {
    SES_FROM: app.node.tryGetContext("email") || "",
    WA_ID: app.node.tryGetContext("waId") || "",
    WA_TEMPLATE: app.node.tryGetContext("waTemplate") || "",
    WA_VERSION: app.node.tryGetContext("waVersion") || "",
  },
  3,
);
worker.addEventSource(
  new sources.SqsEventSource(queue, {
    batchSize: 3,
    reportBatchItemFailures: true,
    maxConcurrency: 3,
  }),
);

if (email)
  worker.addToRolePolicy(
    new iam.PolicyStatement({
      actions: ["ses:SendEmail"],
      resources: [
        stack.formatArn({
          service: "ses",
          resource: "identity",
          resourceName: email,
        }),
      ],
    }),
  );

if (waArn)
  worker.addToRolePolicy(
    new iam.PolicyStatement({
      actions: ["social-messaging:SendWhatsAppMessage"],
      resources: [waArn],
    }),
  );
const invoke = new iam.Role(stack, "Cron", {
  assumedBy: new iam.ServicePrincipal("scheduler.amazonaws.com"),
});
jobs.grantInvoke(invoke);
worker.node.addDependency(schema);
const schedule = new scheduler.CfnSchedule(stack, "CadaMinuto", {
  scheduleExpression: "rate(1 minute)",
  flexibleTimeWindow: { mode: "OFF" },
  target: {
    arn: jobs.functionArn,
    roleArn: invoke.roleArn,
    retryPolicy: { maximumRetryAttempts: 2 },
  },
});
schedule.node.addDependency(schema);
const jwt = new auth.HttpJwtAuthorizer("Cognito", pool.userPoolProviderUrl, {
  jwtAudience: [webId, mobile],
});
const http = new gateway.HttpApi(stack, "Http", {
  defaultAuthorizer: jwt,
  corsPreflight: {
    allowOrigins: [web],
    allowHeaders: ["Authorization", "Content-Type", "Idempotency-Key"],
    allowMethods: [gateway.CorsHttpMethod.ANY],
  },
});
const integration = new integrations.HttpLambdaIntegration("FastAPI", api);
http.addRoutes({
  path: "/{proxy+}",
  methods: [gateway.HttpMethod.ANY],
  integration,
  authorizationScopes: ["openid"],
});
for (const route of [
  "/health",
  "/companies",
  "/companies/{tid}/catalog",
  "/companies/{tid}/slots",
]) {
  http.addRoutes({
    path: route,
    methods: [gateway.HttpMethod.GET],
    integration,
    authorizer: new gateway.HttpNoneAuthorizer(),
  });
}
const defaultStage = http.defaultStage.node.defaultChild;
defaultStage.defaultRouteSettings = {
  throttlingBurstLimit: 40,
  throttlingRateLimit: 20,
};
for (const [name, metric, threshold] of [
  ["DLQ", dlq.metricApproximateNumberOfMessagesVisible(), 1],
  ["Retraso", queue.metricApproximateAgeOfOldestMessage(), 300],
  ["ApiError", api.metricErrors(), 1],
  ["TareasError", jobs.metricErrors(), 1],
  ["WorkerError", worker.metricErrors(), 1],
  ["Conexiones", db.metricDatabaseConnections(), 40],
]) {
  const alarm = new cw.Alarm(stack, name, {
    metric,
    threshold,
    evaluationPeriods: 1,
    comparisonOperator:
      cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
  });
  alarm.addAlarmAction(new actions.SnsAction(alerts));
}
const storage = new cw.Alarm(stack, "EspacioLibre", {
  metric: db.metricFreeStorageSpace(),
  threshold: 5 * 1024 ** 3,
  evaluationPeriods: 2,
  comparisonOperator: cw.ComparisonOperator.LESS_THAN_THRESHOLD,
});
storage.addAlarmAction(new actions.SnsAction(alerts));
const website = new amplify.CfnApp(stack, "WebHosting", {
  name: "turno-" + stage,
  platform: "WEB_COMPUTE",
  environmentVariables: Object.entries({
    AMPLIFY_MONOREPO_APP_ROOT: "web",
    NEXT_PUBLIC_API: http.apiEndpoint,
    NEXT_PUBLIC_CLIENT_ID: webId,
    NEXT_PUBLIC_DOMAIN: domain.baseUrl(),
    NEXT_PUBLIC_ISSUER: pool.userPoolProviderUrl,
  }).map(([name, value]) => ({ name, value })),
});
for (const [name, value] of Object.entries({
  Alerts: alerts.topicArn,
  Hosting: website.attrAppId,
  ApiUrl: http.apiEndpoint,
  Issuer: pool.userPoolProviderUrl,
  LoginUrl: domain.baseUrl(),
  WebClient: webId,
  MobileClient: mobile,
  Migration: migration.functionName,
})) {
  new CfnOutput(stack, name, { value });
}
