# SatGoNetEm Docker Images

This directory defines the Docker images used by SatGoNetEm for both satellite
and ground station containers:

- `jariassuarez/sgnt:satellite` (`--target satellite`)
- `jariassuarez/sgnt:ground-station` (`--target ground-station`)

## Included software

Both images share a Debian `trixie-slim` base with everything needed to run all
SatGoNetEm features:

- **Dynamic routing (FRR):** `frr` and `frr-pythontools` with `zebra`, `ospfd`,
  `ospf6d`, `isisd`, `bfdd`, `bgpd`, `ldpd`, and `staticd` enabled in
  `/etc/frr/daemons` (replacing BIRD). Daemons are started on demand by
  SatGoNetEm's routing modules via `/usr/lib/frr/frrinit.sh`.
- **Networking, MPLS, and QoS:** `iproute2` (`ip`, `tc`), `kmod` (`modprobe`),
  `procps` (`sysctl`, `pgrep`, `pkill`), `ethtool`, `iptables`, `net-tools`.
- **Traffic generation and diagnostics:** `iperf3`, `iperf` (iPerf2), `hping3`,
  `iputils-ping`, `iputils-tracepath`, `traceroute`, `tcpdump`, `curl`,
  `netcat-openbsd`.
- **Container lifecycle:** `/usr/bin/iinit.py` runs as PID 1 and handles
  `SIGTERM`/`SIGINT` cleanly for GoNetEm.
- **Link-usage sampler:** `/usr/local/bin/sgnl-net-logger` (compiled from
  `docker/src/net_logger.c` in a multi-stage build) samples `eth*` byte
  counters directly in C with zero subprocess forks per tick.

## Building images

From the repository root, use the `Makefile`:

```bash
# Build both satellite and ground-station images
make

# Build a single image
make docker-satellite
make docker-ground-station

# Override image repository or tags
make IMAGE_REPO=myorg/satgonetem SATELLITE_TAG=sat GROUND_STATION_TAG=gs

# Push images to the configured registry
make docker-push
```
