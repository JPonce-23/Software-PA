FROM postgis/postgis:15-3.7-alpine@sha256:f25844f2c7ce28c001ffebd34f966be1965d7c9a3aaf004ce0761667b5de254d

# Keep the upstream entrypoint contract without gosu's affected moby/sys/user.
# https://github.com/moby/sys/security/advisories/GHSA-ffh6-8jcg-cjmw
ADD --checksum=sha256:4003163f58cd4a75df79973171d25e4912df4284d8bac9850ac267b58b969be5 \
    https://dl-cdn.alpinelinux.org/alpine/v3.24/main/x86_64/su-exec-0.3-r0.apk /tmp/su-exec.apk
RUN apk add --no-network /tmp/su-exec.apk \
    && rm /tmp/su-exec.apk /usr/local/bin/gosu /usr/local/bin/su-exec \
    && ln -s /sbin/su-exec /usr/local/bin/gosu \
    && test "$(gosu postgres id -un)" = postgres
