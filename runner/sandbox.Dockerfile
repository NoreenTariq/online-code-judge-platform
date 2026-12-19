FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libc6-dev \
    openjdk-17-jdk-headless \
    nodejs \
    tar \
    && rm -rf /var/lib/apt/lists/*

COPY ocj-entry.c /tmp/ocj-entry.c
RUN gcc -O2 -Wall -Wextra -Werror /tmp/ocj-entry.c -o /usr/local/bin/ocj-entry \
    && chmod 0755 /usr/local/bin/ocj-entry \
    && rm -f /tmp/ocj-entry.c

# Verify exact binary paths expected by ocj-entry
RUN test -x /usr/local/bin/python3 \
    && test -x /usr/bin/gcc \
    && test -x /usr/bin/g++ \
    && test -x /usr/bin/javac \
    && test -x /usr/bin/java \
    && test -x /usr/bin/node \
    && test -x /bin/tar

RUN mkdir -p /work && chown 65534:65534 /work
USER 65534:65534
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/ocj-entry"]
