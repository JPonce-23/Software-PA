FROM postgis/postgis:15-3.7-alpine@sha256:f25844f2c7ce28c001ffebd34f966be1965d7c9a3aaf004ce0761667b5de254d

# Keep the upstream entrypoint contract without gosu's affected moby/sys/user.
# https://github.com/moby/sys/security/advisories/GHSA-ffh6-8jcg-cjmw
RUN apk add --no-cache su-exec=0.3-r0 \
    && rm /usr/local/bin/gosu /usr/local/bin/su-exec \
    && ln -s /sbin/su-exec /usr/local/bin/gosu \
    && test "$(gosu postgres id -un)" = postgres
