# F133 head unit rework

Rework of the user interface of Allwinner F133-based head units: tools to dump, unpack, emulate and reskin the Melis RTOS firmware.

![The reworked radio screen running in the emulator](docs/radio-screen.png)

This project reworks the user interface of low-cost car head units built on the Allwinner F133 (D1s) chip running Melis RTOS. It started as an effort to make one such unit fit a classic car's interior, and grew into a small toolkit:

- **Dump** the 16 MB SPI flash over USB in FEL mode, with no programmer needed.
- **Unpack and repack** the MINFS file system and the `DATAV1.0` screen files as ordinary PNGs. An unmodified round trip is byte-identical.
- **Rearrange** the screens: move, resize, hide or re-target elements by editing the layout data, without touching the firmware's code.
- **Emulate** the firmware on a PC in a purpose-built RISC-V emulator, with a live view in the browser and mouse-as-touch.
- **Redesign**: example scripts that generate a complete retro-style radio screen.

**No firmware is included.** You need a dump from your own unit.

## Status

- Developed against one unit and one firmware version (`JST-WIRED.4-628.18-5605C-UI3-20260519-1438`, 1280x480 screen, 16 MB SPI NOR). Other F133 units may differ.
- Modified images boot and respond to touch **in the emulator**. At the time of writing, a modified image has **not yet been flashed to the real unit**. Keep your original dump; it can always be written back over FEL.
- Only the radio screen has been rearranged so far. Other screens are recoloured only.

## Requirements

- Python 3 with Pillow (`pip install pillow`)
- [xfel](https://github.com/xboot/xfel) for reading and writing the flash
- gcc on Linux or WSL, for the emulator

## 1. Dump the firmware

Put the unit into FEL mode. On the unit this was developed on there is no FEL button: briefly connect pin 1 (CS) of the 8-pin SPI flash to ground while powering on or pressing reset, then remove the link. Use a USB A-to-A cable on the port that enumerates as `1f3a:efe8`.

```
xfel version
xfel spinor
xfel spinor read 0 16777216 dump1.bin
xfel spinor read 0 16777216 dump2.bin
```

Compare the two files' hashes. If they match, keep one as your backup.

## 2. Unpack

```
python hu_tool.py unpack dump1.bin unpacked
```

This writes every file of the root file system to `unpacked/rootfs` and every UI image to `unpacked/ui/<Screen>/NNN.png`.

## 3. Build

Rebuild the reworked image in one step:

```
python build.py
```

This regenerates the `build` folder, which holds only the files that differ from the original, and writes `modified.bin`. It runs three things in order:

- `reskin.py`: every screen gets the new colours, segment digits and keys.
- `minimal_radio.py`: the rearranged radio screen, with the top bar reduced to a pull-down handle.
- `hu_tool.py pack`: patches the result into a copy of your dump.

To change the design, edit those scripts and run `build.py` again. You can also edit PNGs in `unpacked/ui` by hand (same pixel size) and pack that folder directly with `python hu_tool.py pack dump1.bin unpacked modified.bin`.

`layout.py <file.data>` prints the element tree of a screen file with positions and sizes. `minimal_radio.py` shows how to move elements, change their images and re-target buttons.

The tool always starts from the original dump and patches in only what changed. With no changes the output is identical to the input.

## 4. Try it in the emulator

```
cd emulator
gcc -O3 -o rvemu rvemu.c -lm
python3 prep.py ../dump1.bin
./rvemu melis.bin 0 cfg.bin@43000200 -f../modified.bin -p8765
```

Open `http://localhost:8765` in a browser. The screen appears after about 20 seconds; click or drag on it to touch.

The emulator covers the CPU, memory, timer, interrupt controller, serial console, SPI flash, DMA, I2C with a GT911 touch controller, and just enough of the display, G2D and SD blocks for the firmware to carry on. The tuner, Bluetooth, audio, USB, camera input, the unit's microcontroller and the phone links are not emulated.

## 5. Flash

In FEL mode:

```
xfel spinor write 0 modified.bin
```

To go back, write `dump1.bin` the same way.

## What is in this repository

| File | Purpose |
|---|---|
| `hu_tool.py` | Unpack and repack the flash image, file system and screen images |
| `layout.py` | Read and edit element positions in `DATAV1.0` screen files |
| `build.py` | Rebuilds `build/` and `modified.bin` in one step |
| `reskin.py` | Base reskin for every screen: digits, keys, accent colours |
| `gp_radio.py` | An earlier rearranged radio layout, kept as an example |
| `minimal_radio.py` | The current radio screen |
| `emulator/rvemu.c` | The emulator |
| `emulator/prep.py` | Extracts the kernel and board config from a dump for the emulator |
| `fonts/` | Inter, the fallback for key legends (SIL Open Font License, see `fonts/Inter-LICENSE.txt`). For DIN 1451 legends, copy `bahnschrift.ttf` from `C:\\Windows\\Fonts` into this folder; it is a Windows system font and is not included. |

## Notes on the firmware

- Flash layout: boot0 at `0x0`, GPT at `0xC000`, kernel package at `0x10000`, MINFS root file system at `0x1A0000`, mirrored FAT16 settings partition at `0xF90000`.
- UI images are zlib-compressed: 32-bit BGRA, RGB565, or RGB565 plus a 5-bit alpha byte, with rows padded to 4 bytes.
- Buttons carry a numeric command code, so an existing button can be given a different function by changing that code.
- The settings partition can hold phone pairing data. Do not publish dumps.

## Licence

GPL-3.0, see `LICENSE`. The Inter font files are under the SIL Open Font License 1.1.
