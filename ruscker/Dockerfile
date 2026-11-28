# SatGoNetEm node image for the Ruscker launcher.
#
# Ruscker imports a rootfs tarball (or pulls an OCI image); it does not use a
# Docker daemon at runtime. This Dockerfile only assembles that rootfs:
#
#   ruscker/build-ruscker-images.sh builds this image, exports its rootfs, and
#   imports it into rusckerd as `satgonetem-ruscker:latest`.
#
# FRR is the routing suite. SatGoNetEm's current dynamic routing daemons are
# BIRD-backed, so `dynamic-ospf`/`dynamic-isis` are not available with this
# image; `static` and `sr-mpls` routing only need the tools below. The FRR
# daemons are installed and enabled so a future FRR-backed daemon can start
# them inside the node.
FROM debian:trixie-slim

LABEL org.opencontainers.image.title="satgonetem-ruscker" \
      org.opencontainers.image.description="SatGoNetEm node rootfs for ruscker (FRR + emulation tools)" \
      org.opencontainers.image.source="https://github.com/SatComProjects/satgonetem"

ENV DEBIAN_FRONTEND=noninteractive \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# The frr post-install script starts daemons through the init system. There is
# no init system in the image; policy-rc.d makes those calls no-ops.
RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d \
    && chmod 0755 /usr/sbin/policy-rc.d \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        coreutils \
        ethtool \
        frr \
        hping3 \
        iperf \
        iperf3 \
        iproute2 \
        iputils-ping \
        kmod \
        net-tools \
        procps \
        python3 \
        tcpdump \
        traceroute \
    && rm -rf /var/lib/apt/lists/* /usr/sbin/policy-rc.d

COPY frr-daemons /etc/frr/daemons
COPY agent/sgn_agent.py /usr/local/bin/sgn-agent
COPY agent/sgn_exec.py /usr/local/bin/sgn-exec

RUN chmod 0640 /etc/frr/daemons \
    && chown root:frr /etc/frr/daemons \
    && chmod 0755 /usr/local/bin/sgn-agent /usr/local/bin/sgn-exec \
    && mkdir -p /run/sgn /run/frr /var/log/frr \
    && chown frr:frr /run/frr /var/log/frr \
    && python3 -m py_compile /usr/local/bin/sgn-agent /usr/local/bin/sgn-exec \
    && rm -rf /usr/local/bin/__pycache__

# The launcher passes this command explicitly (ruscker image imports do not
# carry a Docker CMD), but keeping it here makes the image usable directly with
# `ruscker run --image ...`.
CMD ["/usr/local/bin/sgn-agent"]
STOPSIGNAL SIGTERM
