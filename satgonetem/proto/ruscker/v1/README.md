# Ruscker v0.4.0 gRPC protocol

These `.proto` files are copied verbatim from the ruscker **v0.4.0** tag
(`https://github.com/jariassuarez/ruscker`, `proto/ruscker/v1/`). They define
the contract used by `RusckerLauncher`; `netem.proto` is unrelated and belongs
to GoNetEm.

Only `node.proto`, `link.proto`, and `image.proto` are vendored because the
launcher does not use `NetworkService` or `VolumeService`.

The `*_pb2.py` and `*_pb2_grpc.py` modules are generated code and must not be
edited by hand. Regenerate them from the repository root with the same tool
version as the GoNetEm stubs (grpcio-tools 1.80.0):

```bash
uvx --from grpcio-tools==1.80.0 python -m grpc_tools.protoc \
  -I. --python_out=. --grpc_python_out=. \
  satgonetem/proto/ruscker/v1/node.proto \
  satgonetem/proto/ruscker/v1/link.proto \
  satgonetem/proto/ruscker/v1/image.proto
```

The generated modules validate protobuf 6.31.1 and gRPC Python 1.80.0 at
import time, matching the `protobuf`/`grpcio` lower bounds in `pyproject.toml`.
