FROM docker.io/library/docker:cli
RUN apk add --no-cache bash coreutils
COPY helfer.sh teile*.yaml /helfer/
ENTRYPOINT ["bash", "/helfer/helfer.sh"]
