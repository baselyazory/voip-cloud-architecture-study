#!/usr/bin/env bash
# Run INSIDE the Ubuntu 22.04 VM (as root / with sudo). Gives the VM the same software as the container.
set -e
apt-get update
apt-get install -y --no-install-recommends kamailio python3
cp "$(dirname "$0")/kamailio.cfg" /etc/kamailio/kamailio.cfg
cp "$(dirname "$0")/monitor.py" /opt/monitor.py
systemctl enable kamailio
systemctl restart kamailio
sleep 1
systemctl --no-pager status kamailio | head -5
echo "VM ready. SIP is on UDP 5060. IP address(es):"; hostname -I
