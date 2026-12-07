# Validation against ngspice

## 1. Objective

The tables are only useful if what they predict is close to what the
simulator gives for the same circuit, so in this page we compare the
two directly. We size single devices from the GF180MCU tables in
`data/` and simulate each one in ngspice at the drawn width and length
and the gate voltage that the table found, and then we design the
five-transistor Operational Transconductance Amplifier (OTA) of the
README with `moslut.blocks.ota_5t` and simulate the same circuit. All
of the numbers below come from one run of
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
| f_3dB | kHz | 47.15 | 48.60 | −3.0 |
| GBW (Av f_3dB) | MHz | 11.69 | 12.17 | −3.9 |
| GBW (unity-gain frequency) | MHz | 11.69 | 12.12 | −3.5 |
| Phase margin | deg | 83.9 | 86.5 | −3.0 |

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
mirror pole is at about 110 MHz, well above the GBW, so the unity-gain
frequency and the product of the gain and the −3 dB frequency agree
with each other to within 0.5 %. The block's phase margin is 2.6°
lower than the simulated one, which we believe is mainly because its
estimate includes the mirror pole only and leaves out the left
half-plane zero at twice its frequency that the mirror also gives,
which adds phase back. None of the quantities in Table 3 depend on a
square-law approximation, which `ota_5t` uses only for the upper end of
the input common-mode range (ICMR_max), and this check does not test
that, nor the output swing.

### 4.4 Scope

This is one corner (typical), one temperature (27 °C), one VDS and no
body bias for the single devices, and one OTA, so it gives an idea of
the accuracy at the points we chose rather than a bound for every use.
We have not compared noise, mismatch, the large-signal behaviour
(slew rate) or the other blocks.
