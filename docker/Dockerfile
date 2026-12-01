# SatGoNetEm Docker images for satellites and ground stations.
#
# Build targets:
#   - satellite      (default tag: jariassuarez/sgnt:satellite)
#   - ground-station (default tag: jariassuarez/sgnt:ground-station)
#
# Both roles share the same base image containing FRR (replacing BIRD) and all
# networking, MPLS, QoS, traffic generation, and diagnostic tools required by
# SatGoNetEm.

FROM debian:trixie-slim AS net-logger-builder

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

COPY src/net_logger.c /tmp/net_logger.c
RUN gcc -std=c11 -O2 -Wall -Wextra -Werror /tmp/net_logger.c -o /usr/local/bin/sgnl-net-logger \
    && strip /usr/local/bin/sgnl-net-logger

FROM debian:trixie-slim AS base

LABEL org.opencontainers.image.source="https://github.com/SatComProjects/satgonetem" \
      org.opencontainers.image.licenses="GPL-3.0-only"

ENV DEBIAN_FRONTEND=noninteractive \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# Prevent post-install scripts (notably frr) from invoking an init system
# during image build.
RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d \
    && chmod 0755 /usr/sbin/policy-rc.d \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        coreutils \
        curl \
        dnsutils \
        ethtool \
        frr \
        frr-pythontools \
        hping3 \
        htop \
        iperf \
        iperf3 \
        iproute2 \
        iptables \
        iputils-ping \
        iputils-tracepath \
        kmod \
        net-tools \
        netcat-openbsd \
        nmap \
        procps \
        python3 \
        python3-scapy \
        tcpdump \
        traceroute \
    && rm -rf /var/lib/apt/lists/* /usr/sbin/policy-rc.d

COPY --from=net-logger-builder /usr/local/bin/sgnl-net-logger /usr/local/bin/sgnl-net-logger
COPY frr/daemons /etc/frr/daemons
COPY frr/frr.conf /etc/frr/frr.conf
COPY scripts/iinit.py /usr/bin/iinit.py

RUN chown -R frr:frr /etc/frr \
    && chmod 0640 /etc/frr/daemons /etc/frr/frr.conf \
    && mkdir -p /run/frr /var/log/frr \
    && chown frr:frr /run/frr /var/log/frr \
    && gpasswd -a root frr \
    && gpasswd -a root frrvty \
    && chmod 0755 /usr/bin/iinit.py

WORKDIR /root
CMD ["/usr/bin/iinit.py"]
STOPSIGNAL SIGTERM

FROM base AS satellite
LABEL org.opencontainers.image.title="satgonetem-satellite" \
      org.opencontainers.image.description="SatGoNetEm satellite node image (FRR + emulation tools)"
ENV SATGONETEM_ROLE=satellite

FROM base AS ground-station
LABEL org.opencontainers.image.title="satgonetem-ground-station" \
      org.opencontainers.image.description="SatGoNetEm ground station node image (FRR + emulation tools)"
ENV SATGONETEM_ROLE=ground-station
