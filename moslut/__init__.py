"""
gm/ID lookup-table toolkit for analog IC design.

Layers, lowest first:

    database     the table format: what a table holds, write(),
                 describe() and check()
    lut          MOSLUT: the characterised device, queried by bias or
                 by gm/ID
    design       DesignKit and the device-level primitives every block
                 shares
    calculator   the operating point from whatever facts are known
    blocks       closed-form analysis of circuit topologies
    search       constrained sweeps, optimisation and Pareto fronts
    compare      NFET versus PFET
    corners      one design across process corners
    plotting     matplotlib helpers for all of the above
    characterise building a LUT from an ngspice RAW sweep
    ui           the browser interface over all of it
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
from .lut import MOSLUT, MissingQuantity, OperatingPoint

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "MOSLUT",
    "MissingQuantity",
    "OperatingPoint",
    "DesignKit",
    "diode_bias",
    "print_design",
    "AVT_NFET_03V3",
    "AVT_PFET_03V3",
    "ABETA_NFET_03V3",
    "ABETA_PFET_03V3",
]
