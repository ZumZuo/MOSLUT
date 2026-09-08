"""
gm/ID lookup-table toolkit for analog IC design.

Layers, lowest first:

    lut          MOSLUT: the characterized device, queried by bias or
                 by gm/ID
    design       DesignKit and the device-level primitives every block
                 shares
    blocks       closed-form analysis of circuit topologies
    search       constrained sweeps, optimization and Pareto fronts
    compare      NFET versus PFET
    plotting     matplotlib helpers for all of the above
    characterize building a LUT from an ngspice RAW sweep
"""

from .design import (
    AVT_NFET_03V3,
    AVT_PFET_03V3,
    ABETA_NFET_03V3,
    ABETA_PFET_03V3,
    DesignKit,
    diode_bias,
    print_design,
)
from .lut import MOSLUT

__all__ = [
    "MOSLUT",
    "DesignKit",
    "diode_bias",
    "print_design",
    "AVT_NFET_03V3",
    "AVT_PFET_03V3",
    "ABETA_NFET_03V3",
    "ABETA_PFET_03V3",
]
