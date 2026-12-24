# Use the same measured official Python and UV images as the agent environment.
ARG UV_IMAGE=ghcr.io/astral-sh/uv@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0
ARG PYTHON_IMAGE=python@sha256:aa943ce411423c7582288f18707ff66eddcbaeb510502d747a72aeb34f30d159
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_IMAGE}
COPY --from=uv /uv /usr/local/bin/uv
COPY task-verifier /opt/task-verifier
# Preserve the original verifier's exact pytest dependency protocol and UV hashes.
RUN uv sync --project /opt/task-verifier --locked --no-dev --no-python-downloads
COPY test.sh test_run.py grade.py pytest.ini /tests/
RUN chmod 755 /tests/test.sh && mkdir -p /work
WORKDIR /work
