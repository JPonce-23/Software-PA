FROM nginx:stable-alpine@sha256:e34b30a4e3653605a212b827a52133b54fb40b187547e5899ecd5f0cbe5f9e90
COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY headers.conf /etc/nginx/security-headers.conf
COPY proxy.conf /etc/nginx/proxy-settings.conf
COPY validate-host.sh /docker-entrypoint.d/19-validate-host.sh
RUN chmod 755 /docker-entrypoint.d/19-validate-host.sh && chmod 644 /etc/nginx/templates/default.conf.template /etc/nginx/*-headers.conf /etc/nginx/proxy-settings.conf
CMD ["nginx", "-g", "daemon off;"]
