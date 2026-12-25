# These immutable references were measured from the official images on 29 October 2026.
ARG UV_IMAGE=ghcr.io/astral-sh/uv@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0
ARG PYTHON_IMAGE=python@sha256:aa943ce411423c7582288f18707ff66eddcbaeb510502d747a72aeb34f30d159
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_IMAGE} AS model
# Only the built model goes into the task: its source and its answers stay in this stage.
COPY model /model
RUN python3 /model/build.py /opt/alder-3 && install -m 755 /model/alder-3 /usr/local/bin/alder-3
FROM ${PYTHON_IMAGE}
COPY --from=model /opt/alder-3 /opt/alder-3
COPY --from=model /usr/local/bin/alder-3 /usr/local/bin/alder-3
# LiteLLM's bundled pricing map keeps metadata fetches outside task execution.
ENV LITELLM_LOCAL_MODEL_COST_MAP=True
COPY --from=uv /uv /usr/local/bin/uv
COPY requirements-agent.txt /opt/requirements-agent.txt
RUN uv venv /opt/mini-swe-agent \
    && uv pip sync --python /opt/mini-swe-agent/bin/python --require-hashes /opt/requirements-agent.txt \
    && ln -s /opt/mini-swe-agent/bin/mini-swe-agent /usr/local/bin/mini-swe-agent \
    && useradd --create-home --uid 1000 task \
    && mkdir -p /work \
    && chown task:task /work
COPY --chown=task:task evaluation /work
USER task
WORKDIR /work
RUN mkdir /work/results
