from satgonetem.routing.base_daemon import RoutingContext, RoutingDaemon
from satgonetem.routing.frr_daemon import FRRRoutingDaemon
from satgonetem.routing.isis_sr_daemon import ISISSRDaemon
from satgonetem.routing.ospf_daemon import OSPFDaemon
from satgonetem.routing.registry import register_builtin
from satgonetem.routing.srmpls_daemon import SRMPLSDaemon
from satgonetem.routing.static_daemon import StaticRoutingDaemon

register_builtin("static", StaticRoutingDaemon)
register_builtin("dynamic-ospf", OSPFDaemon)
register_builtin("dynamic-isis", ISISSRDaemon)
register_builtin("sr-mpls", SRMPLSDaemon)

__all__ = [
    "FRRRoutingDaemon",
    "ISISSRDaemon",
    "OSPFDaemon",
    "RoutingContext",
    "RoutingDaemon",
    "SRMPLSDaemon",
    "StaticRoutingDaemon",
]
