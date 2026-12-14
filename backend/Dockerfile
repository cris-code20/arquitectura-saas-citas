FROM python:3.13-slim AS trust
ADD --checksum=sha256:90a6f1a7978a1b1b096dca6c57511ca48d3b8cf052f8e704baf358f34ea2f21b https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem /rds-ca.pem
RUN chmod 444 /rds-ca.pem
FROM python:3.13-slim AS api
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter
ENV AWS_LWA_PORT=8080 AWS_LWA_READINESS_CHECK_PATH=/health
WORKDIR /opt/turno
COPY --from=trust /rds-ca.pem /opt/rds-ca.pem
ENV RDS_CA=/opt/rds-ca.pem
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8080"]

FROM public.ecr.aws/lambda/python:3.13 AS tasks
COPY --from=trust /rds-ca.pem /opt/rds-ca.pem
ENV RDS_CA=/opt/rds-ca.pem
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt --target "${LAMBDA_TASK_ROOT}"
COPY app ./app
COPY migrations ./migrations
CMD ["app.jobs.run"]
