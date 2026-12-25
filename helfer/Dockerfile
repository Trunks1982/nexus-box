FROM docker.io/library/docker:cli
RUN apk add --no-cache bash coreutils
COPY helfer.sh teile.yaml teile.amd.yaml teile.nvidia.yaml teile.nvidia570.yaml teile.prozessor.yaml /helfer/
ENTRYPOINT ["bash", "/helfer/helfer.sh"]
