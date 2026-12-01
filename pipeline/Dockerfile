# Container for the Snakemake pipeline (pipeline/), so it runs the same way on any host.
#
#   docker build -t geneset_pipeline pipeline/
#   docker run --rm -v $PWD:/code -w /code/pipeline geneset_pipeline snakemake -c4 go_current
#
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
