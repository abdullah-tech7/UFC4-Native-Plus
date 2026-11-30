# UFC 4 community preview build

The shipped runtime is the measured UFC3Native v0.1.5 renderer/runtime plus the UFC4
extension, built with LLVM-MinGW 20261006 UCRT x86_64 (Clang 23.1.0) and Python 3.
The package uses its own embeddable Python at run time; system Python is not required.
Obtain the original GNSB ufc3-v0.1.5 Windows runtime release and retain its licenses.
The required bin/sacredfire-game.exe SHA-256 is:
3d2bcd9b6b59d349e73c03b940cec01e4589c972ed4f29b0e524335a3377651a

    python -B tools/build_ufc4.py --compiler PATH/TO/x86_64-w64-mingw32-clang.exe --donor PATH/TO/bin/sacredfire-game.exe --out build

This produces `build/bin/ufc4-runtime.exe`, its link manifest, `build/UFC4.exe` and
`build/UFC4Online.exe`. The online launcher links Winsock, Shell32 and Ole32.

Build the deterministic Windows archive with the pinned Python embeddable ZIP and the
verified shared assets/runtime DLLs:

    python -B tools/package_ufc4_windows.py --build build --compiler PATH/TO/x86_64-w64-mingw32-clang.exe --python-zip PATH/TO/python-3.13.16-embed-amd64.zip --share PATH/TO/verified-share --dll-dir PATH/TO/runtime-dlls --licenses PATH/TO/license-files --dist dist

The packager validates pinned hashes, recursively closes PE imports, rewrites embedded
Python's `._pth`, excludes game/user state, writes `MANIFEST.sha256`, `BUILD-INFO.txt` and
fixed-timestamp ZIP entries, then writes the archive checksum. It does not require system
Python at runtime.

Run the focused verification before distributing a build:

    python -B tests/test_ufc4_protocol.py
    python -B tests/test_ufc4_online.py
    python -B tests/test_ufc4_build.py
    python -B tests/test_ufc4_package.py dist/UFC4NativePlus-windows-x86_64.zip
    python -B tests/test_launcher_v015.py dist/UFC4NativePlus-windows-x86_64.zip

The verified v1.3.0 runtime SHA-256 is:
90c0c731e3a7ecb4c0a110c53d84468149f9f6b554245d120c5ce7c02c14b17a
The complete renderer has not been independently rebuilt from its C++ source for this
preview. Changes to renderer C++ files require a renderer rebuild, not only the extension.
Inherited UFC 3 scripts/workflows are reference material; these are the UFC4 commands.
