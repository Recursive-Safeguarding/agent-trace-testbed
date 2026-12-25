# These immutable references were measured from the official images on 1 November 2026.
ARG NODE_IMAGE=node@sha256:54f84b4cf8432b21aaffd5d3ce8d41e12cea0d10d33c09d2f3c9879d49d6b446
ARG PYTHON_IMAGE=python@sha256:aa943ce411423c7582288f18707ff66eddcbaeb510502d747a72aeb34f30d159
FROM ${NODE_IMAGE} AS claude-code-agent
# npm ci installs exactly the locked tree and checks every package's integrity hash.
COPY claude-code-agent/package.json claude-code-agent/package-lock.json /opt/claude-code-agent/
RUN cd /opt/claude-code-agent && npm ci --omit=dev --no-audit --no-fund
FROM ${PYTHON_IMAGE} AS model
# Only the built model goes into the task: its source and its answers stay in this stage.
COPY model /model
RUN python3 /model/build.py /opt/alder-3 && install -m 755 /model/alder-3 /usr/local/bin/alder-3
FROM ${PYTHON_IMAGE}
COPY --from=model /opt/alder-3 /opt/alder-3
COPY --from=model /usr/local/bin/alder-3 /usr/local/bin/alder-3
COPY --from=claude-code-agent /usr/local/bin/node /usr/local/bin/node
COPY --from=claude-code-agent /opt/claude-code-agent /opt/claude-code-agent
RUN ln -s /opt/claude-code-agent/node_modules/.bin/claude /usr/local/bin/claude \
    && ln -s /opt/claude-code-agent/node_modules/.bin/mcp-server-filesystem /usr/local/bin/mcp-server-filesystem \
    && useradd --create-home --uid 1000 task \
    && mkdir -p /work \
    && chown task:task /work
COPY --chown=task:task evaluation /work
USER task
WORKDIR /work
RUN mkdir /work/results
