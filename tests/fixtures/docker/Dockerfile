# The Self-test's image for docker.yml's build: a static file server on 8765 that answers /healthz, and starts only
# when the start check passes it FLEET_SMOKE=on (smoke-env), so the check fails if the variables don't reach it.
# With FLEET_SMOKE_DB=host:port (smoke-env, beside smoke-postgres) it also starts only if it can connect there.
FROM mirror.gcr.io/library/busybox:1.37.0
ARG VERSION=""
RUN mkdir -p /www && echo ok > /www/healthz && echo "${VERSION}" > /www/version
USER 65534:65534
EXPOSE 8765
HEALTHCHECK NONE
CMD ["sh", "-c", "[ \"$FLEET_SMOKE\" = on ] || { echo 'FLEET_SMOKE is not on' >&2; exit 1; }; [ -z \"$FLEET_SMOKE_DB\" ] || nc -w 3 \"${FLEET_SMOKE_DB%:*}\" \"${FLEET_SMOKE_DB#*:}\" </dev/null || { echo 'cannot reach the database' >&2; exit 1; }; exec httpd -f -p 8765 -h /www"]
