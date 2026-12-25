# The same official Python image as in the agent's environment.
ARG PYTHON_IMAGE=python@sha256:aa943ce411423c7582288f18707ff66eddcbaeb510502d747a72aeb34f30d159
FROM ${PYTHON_IMAGE}
COPY alder_3.py general.json /model/
COPY answers /model/answers
CMD ["python3", "/model/alder_3.py", "/run/alder-3/socket"]
