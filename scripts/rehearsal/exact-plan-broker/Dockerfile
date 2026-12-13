# Pull the same Docker Official Image digest from ECR Public to avoid Docker Hub's anonymous rate limit in CI.
FROM public.ecr.aws/docker/library/nats:2.12.15-alpine@sha256:b270f5e2428354c0335612694d7dd2fb588148e567a5757fdff325ef9c9332e6
COPY nats.conf /etc/nats/exact-plan-nats.conf
