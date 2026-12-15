# Zabbix Agent 2 + Oracle Instant Client (the Oracle plugin is built into agent 2 but dlopen()s libclntsh at runtime).
# Lab only. Instant Client is downloaded at build time from Oracle (OTN licence) - it is NOT stored in this repository.
ARG ZBX_VERSION=7.0-latest
FROM zabbix/zabbix-agent2:ubuntu-${ZBX_VERSION}
USER root
ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends curl unzip ca-certificates libaio1t64 \
 && case "${TARGETARCH:-amd64}" in arm64) A=arm64;; *) A=x64;; esac \
 && curl -fsSL -o /tmp/ic.zip "https://download.oracle.com/otn_software/linux/instantclient/instantclient-basiclite-linux-${A}.zip" \
 && mkdir -p /opt/oracle && unzip -q /tmp/ic.zip -d /opt/oracle && rm /tmp/ic.zip \
 && ln -s "$(ls -d /opt/oracle/instantclient_*)" /opt/oracle/instantclient \
 && ln -sf /usr/lib/*-linux-gnu/libaio.so.1t64 /opt/oracle/instantclient/libaio.so.1 \
 && echo /opt/oracle/instantclient > /etc/ld.so.conf.d/oracle-ic.conf && ldconfig \
 && apt-get purge -y curl unzip && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*
ENV LD_LIBRARY_PATH=/opt/oracle/instantclient
USER 1997
