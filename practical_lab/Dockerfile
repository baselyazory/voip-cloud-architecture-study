# Same Ubuntu user-space as the VM so that only the virtualization layer differs.
FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends kamailio python3 && rm -rf /var/lib/apt/lists/*
COPY kamailio.cfg /etc/kamailio/kamailio.cfg
COPY monitor.py /opt/monitor.py
EXPOSE 5060/udp
# -DD = stay in foreground (required for containers), -E = log to stderr
CMD ["kamailio", "-f", "/etc/kamailio/kamailio.cfg", "-DD", "-E"]
