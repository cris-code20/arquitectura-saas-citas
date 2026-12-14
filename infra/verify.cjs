const fs = require("node:fs");
const assert = require("node:assert/strict");
const stage = process.argv[2] || "dev";
const template = JSON.parse(
  fs.readFileSync("cdk.out/Turno-" + stage + ".template.json"),
);
const all = Object.values(template.Resources);
const of = (type) => all.filter((r) => r.Type === "AWS::" + type);
const one = (type) => {
  assert.equal(of(type).length, 1, type);
  return of(type)[0].Properties;
};
const db = one("RDS::DBInstance");
assert.equal(db.PubliclyAccessible, false);
assert.ok(db.StorageEncrypted);
assert.ok(db.BackupRetentionPeriod >= 7);
if (stage === "prod") {
  assert.ok(db.MultiAZ);
  assert.ok(db.DeletionProtection);
}
assert.equal(one("Cognito::UserPool").MfaConfiguration, "ON");
for (const client of of("Cognito::UserPoolClient")) {
  assert.deepEqual(client.Properties.AllowedOAuthFlows, ["code"]);
  assert.ok(!client.Properties.GenerateSecret);
}
const routes = of("ApiGatewayV2::Route").map((r) => r.Properties);
assert.deepEqual(
  routes
    .filter((r) => r.AuthorizationType === "NONE")
    .map((r) => r.RouteKey)
    .sort(),
  [
    "GET /companies",
    "GET /companies/{tid}/catalog",
    "GET /companies/{tid}/slots",
    "GET /health",
  ],
);
assert.ok(
  routes.some(
    (r) =>
      r.RouteKey === "ANY /{proxy+}" &&
      r.AuthorizationType === "JWT" &&
      r.AuthorizationScopes.includes("openid"),
  ),
);
assert.equal(of("SQS::Queue").length, 2);
assert.ok(of("SQS::Queue").some((q) => q.Properties.RedrivePolicy));
assert.deepEqual(one("Lambda::EventSourceMapping").FunctionResponseTypes, [
  "ReportBatchItemFailures",
]);
const images = of("Lambda::Function").filter(
  (x) => x.Properties.PackageType === "Image",
);
assert.equal(images.length, 4);
for (const fn of images) {
  assert.ok(fn.Properties.VpcConfig.SubnetIds.length >= 2);
  const env = fn.Properties.Environment.Variables;
  assert.ok(
    !env.TURNO_DEMO && !env.ADMIN_URL && !env.DATABASE_URL && !env.WEBHOOK_KEY,
  );
  assert.equal(env.STAGE, stage);
  if (env.ISSUER) assert.ok(fn.DependsOn.includes("Schema"));
}
assert.equal(
  images.filter((f) => f.Properties.Environment.Variables.ADMIN_SECRET).length,
  1,
);
assert.ok(of("Scheduler::Schedule")[0].DependsOn.includes("Schema"));
assert.ok(of("CloudWatch::Alarm").length >= 7);
for (const alarm of of("CloudWatch::Alarm"))
  assert.ok(alarm.Properties.AlarmActions.length);
assert.ok(
  Object.values(one("S3::Bucket").PublicAccessBlockConfiguration).every(
    Boolean,
  ),
);
console.log("Controles de infraestructura verificados para " + stage);
