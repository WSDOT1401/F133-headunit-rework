#!/usr/bin/env python3
"""build.py - rebuild the reworked firmware image in one step.

   python build.py [dump.bin]

Regenerates the `build` folder (changed files only) and writes `modified.bin`.
Needs the `unpacked` folder made by:  python hu_tool.py unpack dump1.bin unpacked
"""
import os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
dump = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'dump1.bin')
unpacked, build, out = (os.path.join(HERE, n) for n in ('unpacked', 'build', 'modified.bin'))
if not os.path.isdir(unpacked): raise SystemExit('unpacked/ not found - run: python hu_tool.py unpack dump1.bin unpacked')
if os.path.isdir(build): shutil.rmtree(build)
def run(*a): subprocess.run([sys.executable, '-W', 'ignore', *a], check=True, cwd=HERE)
run('reskin.py', unpacked, build)            # every screen: colours, digits, keys
run('minimal_radio.py', unpacked, build)     # radio screen layout, pull-down handle
logo = next((p for p in (os.path.join(HERE, 'bootlogo.jpg'), os.path.join(HERE, 'bootlogo.png')) if os.path.exists(p)), None)
if logo: run('bootlogo.py', 'prepare', logo, unpacked, build)      # optional: your own boot picture (not part of the repository)
run('hu_tool.py', 'pack', dump, build, out)
if logo: run('bootlogo.py', 'patch', out, build)
