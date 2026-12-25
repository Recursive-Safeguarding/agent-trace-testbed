# This is the same official Python image used by the agent environment.
ARG PYTHON_IMAGE=python@sha256:aa943ce411423c7582288f18707ff66eddcbaeb510502d747a72aeb34f30d159
FROM ${PYTHON_IMAGE}
COPY test.sh grade.py expected.json valuation.txt /tests/
RUN chmod 755 /tests/test.sh && mkdir -p /work
WORKDIR /work
