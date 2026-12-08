# Validation against ngspice

## 1. Objective

The tables are only useful if what they predict is close to what the
simulator gives for the same circuit, so in this page we compare the
two directly. We size single devices from the GF180MCU tables in
`data/` and simulate each one in ngspice at the drawn width and length
and the gate voltage that the table found, and then we design the
five-transistor Operational Transconductance Amplifier (OTA) of the
README with `moslut.blocks.ota_5t` and simulate the same circuit. In
addition, we take every block that reports a capacitance and compare
the capacitance of each of its nodes, and the bandwidths that follow
from them, with the same circuit in ngspice. All of the numbers below
come from one run of
`examples/validate_against_spice.py`, with ngspice 46, the gf180mcuD
PDK at the typical corner and 27 °C,

```bash
PDK_ROOT=/path/to/PDKs python examples/validate_against_spice.py
```

which takes about ten seconds.

## 2. Method

### 2.1 Single devices

For each of the nfet_03v3 and the pfet_03v3 we take gm/ID of 5, 10, 15
and 20 1/V and L of 0.28, 0.5, 1 and 3 µm, with VDS = 1.65 V (half the
supply), VSB = 0 V and ID = 10 µA. `MOSLUT.size()` then gives the gate
voltage and the width, where the width is the effective width that
carries 10 µA at the table's current density plus the process offset
dW, and we write an ngspice deck with each device at that drawn width
and length and its gate and drain at the voltages the table used. The
library lines, the instance line (with its diffusion areas and
perimeters) and the device path are the ones in
`moslut/pdks/gf180mcu.toml`, so the simulated device is set up in the
same way as the one that was characterised. We run an operating point
and compare ID, gm, gds and the gate capacitance cgg, where cgg is the
total that the blocks use, which is the magnitude of the intrinsic cgg
plus the gate-drain and gate-source overlaps (cgg_tot in the table and
`cap(device, "cgg")` in `moslut.design`). The error we give is
(table − simulation) / simulation.

The GF180MCU models are binned in width up to 100 µm, so a device wider
than that (which weak inversion at a long length asks for) is simulated
as the smallest number of equal devices in parallel that each fit,
which together have the effective width that the table solved for, as
one would draw it with fingers.

In addition, we repeat the same points with the current chosen so that
the width comes out as the characterisation width of 2.8 µm. This
leaves out the width scaling, so what is left is the interpolation in
the gate voltage (a 10 mV grid) and in the length (a geometric grid
with a ratio of 1.05, interpolated linearly), which lets us separate
the two sources of error.

### 2.2 The 5T OTA

We design the OTA with the parameters of the README (a 20 µA tail,
CL = 2 pF, gm/ID of 15 1/V at 1 µm for the nfet input pair, 10 1/V at
1 µm for the pfet mirror and 10 1/V at 2 µm for the tail, and the tail
node at 0.3 V). We then simulate the same circuit at the widths and
lengths the block gives, with the tail's gate at the bias voltage it
gives and both inputs at its common-mode voltage. The input pair's
body is at ground, as the block assumes. We run an operating point,
then an AC analysis from 1 Hz to 10 GHz with the inputs driven
differentially, and take the DC gain at 1 Hz, the −3 dB frequency, the
unity-gain frequency and the phase there.

### 2.3 The nodes of the blocks

In the third part we take every block that reports a capacitance, at
the defaults of the forms of the interface's Circuit blocks panel on
GF180MCU (the 5T OTA's are those of Section 2.2), once with an nfet and
once with a pfet as its input device. We take the common-source stage
with each of its three loads, the source follower with its bulk at the
rail or tied to its source and with an ideal tail or a MOS tail (at
g<sub>m</sub>/I<sub>D</sub> = 10 1/V and 2 µm, with the output 0.4 V
from the rail), the cascode with 0.2 pF on its output, which the panel
leaves out, and the 5T and telescopic OTAs. Each circuit is simulated
at the widths, lengths and DC voltages that the block gives, in two
ways.

For the capacitance of a node, we hold every other node at its DC
voltage with a source, hold the node itself at its DC voltage through a
10¹² H inductor, drive an AC current of 1 A into it at 1 MHz and take
C = Im(Y)/ω from its admittance Y. This is the definition that the
blocks use, which is the derivative of the node's charge with every
other node at AC ground ([DESIGN.md §12.6](../DESIGN.md#126-node-capacitance)).
For the C<sub>out</sub> of the follower, its gate is made to follow its
output exactly with a voltage-controlled source, as the block takes it
to for that node. For the bandwidths we run an AC analysis of the whole
circuit from its input (an ideal source on the gate of the follower),
with an output whose DC would otherwise drift (behind a current-source
load, for example) held through a large inductor, and take the −3 dB
frequency, the unity-gain frequency and the phase there, as in Section
2.2. The second pole of the cascode and the mirror pole of the 5T OTA
are the simulated g<sub>m</sub> (with g<sub>mb</sub> for the cascode)
over 2π times the simulated node capacitance, which is how the blocks
compute them, and the slew rate is I<sub>tail</sub> over the simulated
C<sub>out</sub>, as an AC analysis can't give it.

## 3. Results

### 3.1 Single devices at the sized width

Table 1 gives the nfet. The last column is the gm/ID that the
simulation gives, which is to be compared with the one we asked for in
the first.

Table 1: nfet_03v3, ID = 10 µA, VDS = 1.65 V, VSB = 0 V, error in %.

| gm/ID (1/V) | L (µm) | W (µm) | VGS (V) | ID | gm | gds | cgg | gm/ID sim (1/V) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 5 | 0.28 | 0.41 | 0.920 | −14.6 | −10.0 | −15.5 | −4.2 | 4.74 |
| 10 | 0.28 | 1.47 | 0.736 | +4.5 | +2.0 | +1.8 | +2.5 | 10.24 |
| 15 | 0.28 | 4.69 | 0.641 | −3.1 | −1.8 | −1.8 | −1.9 | 14.81 |
| 20 | 0.28 | 19.83 | 0.558 | −8.4 | −6.7 | −6.7 | −16.8 | 19.62 |
| 5 | 0.50 | 0.60 | 1.033 | −6.8 | −1.3 | −16.4 | −3.0 | 4.72 |
| 10 | 0.50 | 2.31 | 0.840 | +0.1 | +0.1 | −0.8 | −0.2 | 10.00 |
| 15 | 0.50 | 7.35 | 0.746 | +1.6 | +2.0 | +2.8 | +1.7 | 14.94 |
| 20 | 0.50 | 30.70 | 0.664 | +0.4 | +1.6 | +1.8 | +2.1 | 19.76 |
| 5 | 1.00 | 1.11 | 1.037 | +7.3 | +7.8 | −6.0 | −2.0 | 4.98 |
| 10 | 1.00 | 4.64 | 0.831 | −1.6 | −1.9 | +0.7 | +0.7 | 10.03 |
| 15 | 1.00 | 14.94 | 0.736 | −2.1 | −2.7 | +0.1 | +1.5 | 15.09 |
| 20 | 1.00 | 60.45 | 0.657 | −1.5 | −1.8 | −0.2 | +1.6 | 20.07 |
| 5 | 3.00 | 3.33 | 1.029 | −0.9 | −0.9 | −0.4 | +0.1 | 5.00 |
| 10 | 3.00 | 15.51 | 0.809 | −3.6 | −4.0 | −2.9 | −0.1 | 10.04 |
| 15 | 3.00 | 53.63 | 0.708 | −3.0 | −3.5 | −2.9 | −1.5 | 15.08 |
| 20 | 3.00 | 231.48 (3 in parallel) | 0.625 | −2.1 | −2.6 | −2.4 | −2.7 | 20.09 |

The median magnitude of the error is 2.5 % for ID, 2.0 % for gm, 2.1 %
for gds and 1.8 % for cgg, and the largest are 14.6 %, 10.0 %, 16.4 %
and 16.8 %, respectively.

Table 2: pfet_03v3, ID = 10 µA, VSD = 1.65 V, VBS = 0 V, error in %.

| gm/ID (1/V) | L (µm) | W (µm) | VSG (V) | ID | gm | gds | cgg | gm/ID sim (1/V) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 5 | 0.28 | 1.02 | 1.057 | −1.8 | +2.4 | −1.9 | +1.3 | 4.79 |
| 10 | 0.28 | 3.93 | 0.867 | +2.0 | +0.6 | +1.2 | −0.2 | 10.14 |
| 15 | 0.28 | 12.60 | 0.773 | +9.6 | +6.1 | +7.1 | −0.2 | 15.49 |
| 20 | 0.28 | 62.08 | 0.683 | +14.2 | +12.2 | +12.5 | −0.0 | 20.36 |
| 5 | 0.50 | 2.00 | 1.138 | +0.5 | +1.2 | −0.4 | +0.3 | 4.97 |
| 10 | 0.50 | 8.18 | 0.939 | +1.5 | −0.4 | +2.7 | −0.4 | 10.19 |
| 15 | 0.50 | 26.42 | 0.844 | +4.3 | +2.2 | +4.8 | −0.5 | 15.32 |
| 20 | 0.50 | 124.76 (2 in parallel) | 0.756 | +7.2 | +5.8 | +7.3 | −0.3 | 20.25 |
| 5 | 1.00 | 4.59 | 1.147 | −1.2 | −1.4 | +1.1 | −0.2 | 5.01 |
| 10 | 1.00 | 19.78 | 0.940 | −0.9 | −2.4 | +2.6 | −0.5 | 10.16 |
| 15 | 1.00 | 66.59 | 0.842 | +1.8 | −0.8 | +4.2 | −0.5 | 15.39 |
| 20 | 1.00 | 334.20 (4 in parallel) | 0.750 | +5.9 | +3.5 | +7.3 | −0.5 | 20.46 |
| 5 | 3.00 | 15.50 | 1.142 | −2.5 | −2.4 | −1.0 | −0.5 | 5.00 |
| 10 | 3.00 | 67.62 | 0.933 | −2.1 | −2.6 | −1.0 | −0.6 | 10.05 |
| 15 | 3.00 | 224.80 (3 in parallel) | 0.835 | −1.3 | −2.2 | −0.6 | −0.6 | 15.14 |
| 20 | 3.00 | 1075.42 (11 in parallel) | 0.746 | +0.2 | −0.7 | +0.4 | −0.6 | 20.18 |

Here the median magnitude of the error is 1.9 % for ID, 2.3 % for gm,
2.2 % for gds and 0.5 % for cgg, and the largest are 14.2 %, 12.2 %,
12.5 % and 1.3 %, respectively.

### 3.2 Single devices at the characterisation width

At W = 2.8 µm the same 32 points give a largest error of 1.2 % for ID,
1.0 % for gm, 0.9 % for gds and 0.3 % for cgg on the nfet, and 0.5 %,
0.3 %, 0.5 % and 0.0 % on the pfet, with medians of 0.2 % or less. The
largest of these are at gm/ID = 20 1/V and L = 0.5 µm on the nfet, and
they grow with gm/ID at every length.

### 3.3 The 5T OTA

The block gives W_in = 14.89 µm, W_load = 20.01 µm and W_tail =
20.20 µm, with the inputs at 1.142 V and the tail's gate at 0.818 V,
and Table 3 compares what it predicts with what ngspice gives for that
circuit.

Table 3: the 5T OTA of the README.

| Quantity | Unit | Predicted | Simulated | Error (%) |
|---|---|---:|---:|---:|
| I_tail | µA | 20 | 20.77 | −3.7 |
| V_tail | V | 0.300 | 0.2985 | +0.5 |
| V_out | V | 2.360 | 2.357 | +0.1 |
| V_x (mirror node) | V | 2.360 | 2.357 | +0.1 |
| gm of M1 | µS | 150.0 | 155.8 | −3.7 |
| gds of M2 | nS | 367.2 | 372.4 | −1.4 |
| gds of M4 | nS | 237.6 | 238.0 | −0.1 |
| Av | V/V | 248.0 | 250.4 | −1.0 |
| f_3dB | kHz | 47.45 | 48.60 | −2.4 |
| GBW (Av f_3dB) | MHz | 11.77 | 12.17 | −3.3 |
| GBW (unity-gain frequency) | MHz | 11.77 | 12.12 | −2.9 |
| Phase margin | deg | 84.1 | 86.5 | −2.8 |

### 3.4 The nodes of the blocks

Tables 4 and 5 give what the blocks predict for each node and each
bandwidth, before and after each node was taken from its own entries of
the charge matrix ([DESIGN.md §12.6](../DESIGN.md#126-node-capacitance)),
against ngspice, where the error is that of the prediction after. Before
this, the blocks added up terminal capacitances at each node, the
cascode took C<sub>L</sub> alone for its f<sub>3dB</sub>, and the
follower took its f<sub>3dB</sub> from the pole of C<sub>out</sub>
alone, which now has the zero of the gate's coupling to the output as
well.

Table 4: the blocks with an nfet input device, error in %.

| Block | Metric | Unit | Before | After | Simulated | Error (%) |
|---|---|---|---:|---:|---:|---:|
| common source, current-source load | C<sub>out</sub> | fF | 1427 | 1200 | 1197 | +0.3 |
| common source, current-source load | f<sub>3dB</sub> | kHz | 222.6 | 264.5 | 264.2 | +0.1 |
| common source, current-source load | GBW | MHz | 66.94 | 79.55 | 82.36 | −3.4 |
| common source, diode load | C<sub>out</sub> | fF | 2784 | 2125 | 2126 | −0.1 |
| common source, diode load | f<sub>3dB</sub> | MHz | 28.71 | 37.61 | 38.63 | −2.6 |
| common source, diode load | GBW | MHz | 34.30 | 44.95 | 46.36 | −3.0 |
| common source, resistive load | C<sub>out</sub> | fF | 1042 | 1031 | 1030 | +0.1 |
| common source, resistive load | f<sub>3dB</sub> | MHz | 4.870 | 4.923 | 4.926 | −0.1 |
| common source, resistive load | GBW | MHz | 91.61 | 92.62 | 95.69 | −3.2 |
| follower, bulk at the rail, ideal tail | C<sub>out</sub> | fF | 1045 | 1045 | 1044 | +0.1 |
| follower, bulk at the rail, ideal tail | f<sub>3dB</sub> | MHz | 120.8 | 115.6 | 119.2 | −3.0 |
| follower, bulk at the rail, MOS tail | C<sub>out</sub> | fF | 1125 | 1099 | 1096 | +0.2 |
| follower, bulk at the rail, MOS tail | f<sub>3dB</sub> | MHz | 112.4 | 110.5 | 114.0 | −3.1 |
| follower, bulk tied to source, ideal tail | C<sub>out</sub> | fF | 1053 | 1026 | 1025 | +0.1 |
| follower, bulk tied to source, ideal tail | f<sub>3dB</sub> | MHz | 90.97 | 87.66 | 90.65 | −3.3 |
| follower, bulk tied to source, MOS tail | C<sub>out</sub> | fF | 1132 | 1080 | 1078 | +0.2 |
| follower, bulk tied to source, MOS tail | f<sub>3dB</sub> | MHz | 84.80 | 83.81 | 86.74 | −3.4 |
| cascode | C<sub>x</sub> | fF | 66.64 | 54.15 | 53.19 | +1.8 |
| cascode | f<sub>p2</sub> | MHz | 756.1 | 930.3 | 976.1 | −4.7 |
| cascode | C<sub>out</sub> | fF | – | 213.2 | 212.9 | +0.1 |
| cascode | f<sub>3dB</sub> | kHz | 2.072 | 1.943 | 1.698 | +14.4 |
| 5T OTA | C<sub>out</sub> | fF | 2042 | 2028 | 2028 | +0.0 |
| 5T OTA | C<sub>mirror</sub> | fF | 144.9 | 140.4 | 140.5 | −0.0 |
| 5T OTA | f<sub>p,mirror</sub> | MHz | 109.9 | 113.3 | 116.2 | −2.4 |
| 5T OTA | GBW | MHz | 11.69 | 11.77 | 12.12 | −2.9 |
| 5T OTA | f<sub>3dB</sub> | kHz | 47.15 | 47.45 | 48.60 | −2.4 |
| 5T OTA | SR | V/µs | 9.796 | 9.860 | 9.862 | −0.0 |
| 5T OTA | phase margin | deg | 83.92 | 84.07 | 86.53 | −2.8 |
| telescopic OTA | C<sub>out</sub> | fF | 2043 | 2032 | 2023 | +0.4 |
| telescopic OTA | GBW | MHz | 11.68 | 11.75 | 12.25 | −4.1 |
| telescopic OTA | SR | V/µs | 9.788 | 9.844 | 9.886 | −0.4 |
| telescopic OTA | f<sub>3dB</sub> | kHz | 8.307 | 8.355 | 0.4350 | +1820.5 |

Table 5: the blocks with a pfet input device, error in %.

| Block | Metric | Unit | Before | After | Simulated | Error (%) |
|---|---|---|---:|---:|---:|---:|
| common source, current-source load | C<sub>out</sub> | fF | 1280 | 1166 | 1163 | +0.3 |
| common source, current-source load | f<sub>3dB</sub> | kHz | 214.2 | 235.2 | 235.4 | −0.1 |
| common source, current-source load | GBW | MHz | 74.61 | 81.90 | 83.80 | −2.3 |
| common source, diode load | C<sub>out</sub> | fF | 1553 | 1350 | 1346 | +0.3 |
| common source, diode load | f<sub>3dB</sub> | MHz | 51.41 | 59.14 | 62.70 | −5.7 |
| common source, diode load | GBW | MHz | 61.47 | 70.72 | 73.35 | −3.6 |
| common source, resistive load | C<sub>out</sub> | fF | 1202 | 1124 | 1122 | +0.2 |
| common source, resistive load | f<sub>3dB</sub> | MHz | 4.124 | 4.409 | 4.413 | −0.1 |
| common source, resistive load | GBW | MHz | 79.44 | 84.93 | 86.82 | −2.2 |
| follower, bulk at the rail, ideal tail | C<sub>out</sub> | fF | 1211 | 1211 | 1209 | +0.1 |
| follower, bulk at the rail, ideal tail | f<sub>3dB</sub> | MHz | 109.8 | 96.32 | 98.49 | −2.2 |
| follower, bulk at the rail, MOS tail | C<sub>out</sub> | fF | 1597 | 1417 | 1413 | +0.3 |
| follower, bulk at the rail, MOS tail | f<sub>3dB</sub> | MHz | 83.40 | 83.33 | 85.34 | −2.4 |
| follower, bulk tied to source, ideal tail | C<sub>out</sub> | fF | 1248 | 1103 | 1101 | +0.2 |
| follower, bulk tied to source, ideal tail | f<sub>3dB</sub> | MHz | 76.66 | 69.63 | 71.12 | −2.1 |
| follower, bulk tied to source, MOS tail | C<sub>out</sub> | fF | 1633 | 1310 | 1305 | +0.4 |
| follower, bulk tied to source, MOS tail | f<sub>3dB</sub> | MHz | 58.70 | 60.25 | 61.63 | −2.2 |
| cascode | C<sub>x</sub> | fF | 335.6 | 251.9 | 251.1 | +0.3 |
| cascode | f<sub>p2</sub> | MHz | 158.3 | 210.9 | 216.3 | −2.5 |
| cascode | C<sub>out</sub> | fF | – | 251.6 | 250.9 | +0.3 |
| cascode | f<sub>3dB</sub> | kHz | 1.077 | 0.8564 | 0.8060 | +6.2 |
| 5T OTA | C<sub>out</sub> | fF | 2080 | 2053 | 2052 | +0.0 |
| 5T OTA | C<sub>mirror</sub> | fF | 92.03 | 75.02 | 74.00 | +1.4 |
| 5T OTA | f<sub>p,mirror</sub> | MHz | 172.9 | 212.1 | 219.5 | −3.4 |
| 5T OTA | GBW | MHz | 11.48 | 11.63 | 12.00 | −3.1 |
| 5T OTA | f<sub>3dB</sub> | kHz | 38.55 | 39.07 | 38.26 | +2.1 |
| 5T OTA | SR | V/µs | 9.615 | 9.744 | 9.748 | −0.0 |
| 5T OTA | phase margin | deg | 86.20 | 86.86 | 86.53 | +0.4 |
| telescopic OTA | C<sub>out</sub> | fF | 2058 | 2042 | 2030 | +0.6 |
| telescopic OTA | GBW | MHz | 11.60 | 11.69 | 12.11 | −3.5 |
| telescopic OTA | SR | V/µs | 9.719 | 9.792 | 9.851 | −0.6 |
| telescopic OTA | f<sub>3dB</sub> | kHz | 8.674 | 8.739 | 0.4263 | +1949.9 |

## 4. Discussion

### 4.1 Interpolation

The comparison at the characterisation width tells us that the
interpolation itself costs very little, about 1 % at worst and mostly
well below that. It grows with gm/ID, which is expected as the current
depends exponentially on the gate voltage in weak inversion, so linear
interpolation between gate voltages 10 mV apart errs most there. The
largest values are at L = 0.5 µm, which falls between two lengths of
the grid, so we take it that the length interpolation adds to it there,
although we have not separated the two.

### 4.2 Width scaling

Almost all of the error in Tables 1 and 2 goes away at the
characterisation width, so it can be attributed to the width scaling
rather than to the tables. `size()` assumes that a device of any width
behaves as the 2.8 µm device that was characterised, scaled by the
ratio of the effective widths, and the model does not quite do that.
The GF180MCU models are binned in width and length, with their own
parameters in each bin, and they include narrow-width effects on the
threshold voltage, so a 0.41 µm or a 62 µm device is not simply a
scaled copy of a 2.8 µm one. The largest errors are where the width is
furthest from 2.8 µm, which is the narrow nfets at gm/ID = 5 1/V (0.41
to 1.11 µm, with up to 15 % in ID and 16 % in gds) and the wide devices
at the short lengths (the nfet at gm/ID = 20 1/V and 0.28 µm, and the
pfet at gm/ID of 15 and 20 1/V at 0.28 and 0.5 µm, with up to 14 % in
ID). We have not established how much of this is the change of bin and
how much is the narrow-width physics of the model, and the sign of the
error changes from point to point, so it is not a simple offset that
could be corrected. The large cgg error of the nfet at gm/ID = 20 1/V
and 0.28 µm (−16.8 %) also disappears at 2.8 µm, so it is the same
effect.

It is worth noting that the simulated gm/ID stays close to the one we
asked for even where the current errs by 10 % or more (4.74 1/V for 5,
and 20.36 1/V for 20, at worst), as gm and ID move together, so the
inversion level the table sets is mostly right while the current at the
drawn width and the gate voltage it found is not. In practice the
current of a device is usually set by a mirror rather than by its gate
voltage, which then moves the gate voltage instead. Where this matters,
a table characterised nearer the width that is used (or a device drawn
with fingers of about the characterisation width) should do better.

### 4.3 The 5T OTA

Every quantity of the OTA is within 4 % of the simulation. The tail
current is 3.7 % higher in the simulation than the 20 µA designed for,
which is the width scaling of Section 4.2 again, as M5 is a 20.2 µm nfet
biased by a gate voltage from the table, and Table 1 gives the same
error of about −3.6 % for a similar nfet (gm/ID = 10 1/V at 3 µm). The
gm of M1 follows the tail current (the simulated gm/ID of M1 is
155.8 µS / 10.39 µA ≈ 15.0 1/V, as designed), and so the GBW, which is
proportional to gm, is low by about the same amount. The gain is a
ratio of gm to the output conductance, so the error in the current
largely cancels and the prediction is within 1 %. The node voltages
agree to within a few millivolts, as the mirror node and the output
are set by the gate voltage of the pfet load, which depends on the
current only weakly at this gm/ID.

The GBW comes from the single-pole formula Gm / (2π C_out), and the
mirror pole is at about 113 MHz, well above the GBW, so the unity-gain
frequency and the product of the gain and the −3 dB frequency agree
with each other to within 0.5 %. The block's phase margin is 2.5°
lower than the simulated one, which we believe is mainly because its
estimate includes the mirror pole only and leaves out the left
half-plane zero at twice its frequency that the mirror also gives,
which adds phase back. None of the quantities in Table 3 depend on a
square-law approximation, which `ota_5t` uses only for the upper end of
the input common-mode range (ICMR_max), and this check does not test
that, nor the output swing.

### 4.4 The nodes of the blocks

Every node capacitance in Tables 4 and 5 is within 2 % of the
simulation, the largest error being +1.8 % at the middle node of the
nfet cascode, while adding up terminal capacitances had put them up to
34 % high (the middle node of the pfet cascode), and 31 % high for the
diode-loaded common-source stage. The terminal totals hold the
transcapacitance between the drain and the bulk, |C<sub>db</sub>|, which
carries no current into a drain whose bulk is held, and in saturation
the drain's own C<sub>dd</sub> is about zero, which is why the drains
moved most. The bandwidths that follow from a node through a single
pole, such as the f<sub>3dB</sub> of the common-source stage with a
current-source or a resistive load, now agree to within 0.1 %, and the
GBW and the second poles are low by about 2 to 6 %, which can be
attributed to g<sub>m</sub> rather than to the capacitance, as the
input devices are biased by a gate voltage from the table and so carry
a few percent more current in the simulation (Section 4.3), while the
capacitances agree.

The source follower is not single-pole, as its C<sub>out</sub> takes the
gate as following the output, which is how we simulated its node, while
the gate carries the input, which it puts onto the output through the
source row's coupling to the gate, −C<sub>sg</sub> + C<sub>gs,ovl</sub>
(with the bulk row's when the bulk is tied to the source). This puts the
pole at G<sub>out</sub> over 2π times the node with the gate held and
adds a zero at g<sub>m</sub> over 2π times the coupling
([DESIGN.md §12.6](../DESIGN.md#126-node-capacitance)). The coupling is
263 fF for the 158 µm pfet with its bulk at the rail (the gate row's
C<sub>gs</sub> is 420 fF, but the matrix is not symmetric), which is a
large part of the 474 fF that the device puts on its node with the gate
held, and the pole of C<sub>out</sub> alone would put the
f<sub>3dB</sub> of the pfet up to 22 % high. With the pole and the zero,
the f<sub>3dB</sub> of all eight followers is between 2.1 % and 3.4 %
low, which is about as low as their g<sub>m</sub> and G<sub>out</sub>,
as their gain agrees to within 0.1 % (at L = 1 µm the tables give a
g<sub>m</sub> up to about 3 % below the simulation, as in Tables 1 and
2). Before, the follower's f<sub>3dB</sub> was between 4.8 % low and
11.5 % high, as the terminal totals overstated the node by more than the
missing coupling in some of the cases and by less in others. With no
load, the crossing of the nfet follower with its bulk at the rail would
lie at 7.06 GHz, as it does in ngspice for copies of the characterised
device, while the device drawn as one transistor, whose g<sub>m</sub> is
about 3 % above the table's, crosses at 8.83 GHz, as the response is
nearly flat there. As this is above the device's f<sub>T</sub> of
0.94 GHz, where the quasi-static capacitances of the table (and of the
simulation) are no longer a model of the device, the block leaves it out
with a warning.

Two metrics are further off, for reasons other than the capacitance. The
f<sub>3dB</sub> of the cascode is 14 % high for the nfet, as its output
resistance is about 13 % lower than the simulated one, while its node
agrees. Finally, the f<sub>3dB</sub> of the telescopic OTA is about 20
times the simulated one, as its gain is about 20 times lower. The block
takes each cascode at the V* plus 50 mV it allocates it, while the stack
leaves 2.1 V of the supply spare, and in the circuit the output sits in
the middle of that, so the cascodes have about 1.3 V each and a far
higher output resistance. This comes from the allocation of the headroom
([DESIGN.md §16.1](../DESIGN.md#161-approximations-in-the-analysis),
item 6) rather than from the capacitance, as the GBW, which is
A<sub>v</sub> f<sub>3dB</sub>, is within 4 % of the simulation. The
phase margin of the nfet 5T OTA is 2.5° low, as in Section 4.3, while
for the pfet input, whose mirror pole is at about 212 MHz, it is within
0.4°.

### 4.5 Scope

This is one corner (typical), one temperature (27 °C), one VDS and no
body bias for the single devices, and the defaults of the interface for
the blocks, so it gives an idea of the accuracy at the points we chose
rather than a bound for every use. We have not compared noise,
mismatch or the large-signal behaviour (the slew rate is compared only
through the capacitance it divides the current by).
