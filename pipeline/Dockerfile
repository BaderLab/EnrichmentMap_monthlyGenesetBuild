# Container for the Snakemake pipeline (pipeline/), so it runs the same way on any host.
#
#   docker build --build-arg IMAGE_TAG=$(git rev-parse --short HEAD) -t geneset_pipeline:$(git rev-parse --short HEAD) pipeline/
#   docker run --rm -v $PWD:/code -w /code/pipeline \
#       -e PIPELINE_IMAGE_DIGEST=$(docker image inspect -f '{{.Id}}' geneset_pipeline:<tag>) \
#       geneset_pipeline:<tag> snakemake -c4 go_current
#
# PIPELINE_IMAGE (and the digest passed at run time) go into every GMT manifest (Aim 1.3).
#
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ARG IMAGE_TAG=dev
ENV PIPELINE_IMAGE=geneset_pipeline:${IMAGE_TAG}
