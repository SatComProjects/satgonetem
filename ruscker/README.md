# Ruscker node images

This directory builds the rootfs image used by the Ruscker launcher
(`NetworkConfig(network_launcher="RUSCKER")`). Ruscker does not run Docker at
runtime: it imports a rootfs tarball into its content-addressed store. Docker
is only the convenient build tool for that rootfs.

## What the image contains

- **FRR 10.x** (`zebra`, `bgpd`, `ospfd`, `ospf6d`, `isisd`, `bfdd`,
  `staticd`, `vtysh`) — deliberately **not** BIRD.
- `iproute2` (`ip`, `tc`), `iputils-ping`, `iperf3`, `iperf` (v2), `hping3`,
  `tcpdump`, `procps` (`sysctl`, `pkill`, `ps`), `kmod`, `net-tools`,
  `ethtool`, `traceroute`, `python3`, `bash`, and `coreutils`.
- `sgn-agent`, a small command agent that runs as the node PID 1 with
  `CAP_NET_ADMIN` (see below).
- `sgn-exec`, the capability-restricted client that forwards commands to the
  agent over a Unix socket inside the node. It still runs as root, but under
  Ruscker's fixed `Exec` profile without `CAP_NET_ADMIN`.

Nothing starts the FRR daemons automatically: PID 1 is the command agent. A
routing daemon (or a manual `vtysh`/`zebra`/`ospfd` command through the agent)
starts the required subset.

### Why a command agent?

Ruscker v0.4.0 runs `NodeService.Exec` processes with its fixed default
capability profile, which excludes `CAP_NET_ADMIN`. SatGoNetEm configures
addresses, routes, qdiscs, and routing daemons inside each node, so those
commands need the capability. The custom image starts `sgn-agent` as PID 1
with `--cap-add NET_ADMIN`; the launcher still calls `NodeService.Exec` for
every command, but that call runs `sgn-exec`, which forwards the command to the
agent. The transport stays gRPC; only the capability gap is bridged.

Configuration applied by the launcher:

- image: `satgonetem-ruscker:latest` (override with `ruscker_image` or
  `node.image`)
- command: `/usr/local/bin/sgn-agent`
- bind mount: host `/tmp` → node `/tmp` (net logger and temp traffic files)
- security: `cap_add=["NET_ADMIN"]`

## Build and import

Prerequisites: Docker, a running `rusckerd` (root, overlayfs, netlink, cgroup
v2), the `ruscker` CLI on `PATH`, and `tc`/`ip` on the **daemon host** (rusckerd
shells out to `tc` for `LinkService.UpdateLink`). The image installs
`iproute2` for use *inside* nodes; it cannot provide the daemon host's tools.

```bash
# Build the rootfs, export it, and import it as satgonetem-ruscker:latest
ruscker/build-ruscker-images.sh

# Custom image reference / endpoint
IMAGE=satgonetem-ruscker:v1 \
RUSCKER_ENDPOINT=unix:///tmp/rusckerd.sock \
  ruscker/build-ruscker-images.sh
```

Run the script on the same host as `rusckerd`: the daemon reads the exported
tarball from its own filesystem, so a remote Docker/daemon split would need the
tarball copied to the daemon host first.

The script performs:

```bash
docker build -t satgonetem-ruscker:latest ruscker/
cid=$(docker create satgonetem-ruscker:latest)
docker export "$cid" -o /tmp/satgonetem-ruscker.tar
docker rm "$cid"
ruscker --endpoint unix:///run/ruscker/rusckerd.sock \
  image import /tmp/satgonetem-ruscker.tar satgonetem-ruscker:latest
```

Verify the imported image:

```bash
ruscker --endpoint unix:///run/ruscker/rusckerd.sock image ls
```

## Run under SatGoNetEm

```python
from satgonetem.services.network_config import NetworkConfig
from satgonetem.services.topology_satcom import TopologyManager

config = NetworkConfig(
    network_launcher="RUSCKER",
    ruscker_endpoint="unix:///run/ruscker/rusckerd.sock",
    ruscker_image="satgonetem-ruscker:latest",
    routing="static",  # or "sr-mpls"; dynamic-ospf/dynamic-isis need BIRD
)
topology = TopologyManager.from_file(
    "topology_files/iridium_topology.json", network_config=config
)
topology.fast_start(routing_method="static")
```

`TopologyManager(...)` or `TopologyManager.from_file(..., network_config=...)`
applies the config before the address plan is built.

## Manual smoke test

These `ruscker` CLI commands are illustrative. The launcher path above is the
one covered by the live integration test; `image import`/`image ls` are also
exercised by the build script.

```bash
ruscker --endpoint unix:///run/ruscker/rusckerd.sock run \
  --name sgn-test --image satgonetem-ruscker:latest --cap-add NET_ADMIN

ruscker --endpoint unix:///run/ruscker/rusckerd.sock \
  exec sgn-test /usr/local/bin/sgn-exec --ping

payload=$(printf '{"command":["sh","-c","ip addr add 10.0.0.1/32 dev lo && ip -brief addr show lo"]}' | base64 -w0)
ruscker --endpoint unix:///run/ruscker/rusckerd.sock \
  exec sgn-test /usr/local/bin/sgn-exec "$payload"

ruscker --endpoint unix:///run/ruscker/rusckerd.sock rm -f sgn-test
```

`--cap-add NET_ADMIN` is what makes `sgn-agent` able to apply addresses,
routes, and qdiscs.

## Limitations

- The image contains FRR, not BIRD. SatGoNetEm's `dynamic-ospf` and
  `dynamic-isis` daemons shell out to `bird`/`birdc`; they are unavailable
  with this image. `static` and `sr-mpls` routing use only `ip` and work.
- FRR daemons are installed but must be started by a routing integration (or
  manually); no systemd/init is present.
- MPLS kernel features (`sr-mpls` routing) are provided by the host kernel;
  `modprobe` is blocked in nodes by Ruscker's seccomp profile, so load
  `mpls_router`/`mpls_iptunnel` (and set the relevant sysctls on the host) before
  using that routing method.
- The daemon host must provide `tc` and `ip`; `rusckerd` shells out to `tc` for
  `LinkService.UpdateLink`, outside the node image.
