# UFC4 Native Plus — Windows x86-64

This archive contains the UFC4 compatibility runtime, an offline launcher, a private-online
setup window, embedded Python, preparation scripts, runtime DLLs, licenses and checksums.
It does not contain EA SPORTS UFC 4, updates, DLC, saves, caches or other game data.

## Requirements

- A legally obtained, extracted copy of EA SPORTS UFC 4.
- Supported EU executable: `CUSA14209`, game update `28.00`.
- Windows 10/11 x86-64 and a Vulkan-capable graphics driver.
- The folder `python/`, `scripts/`, `tools/`, `bin/` and `share/` must stay beside the executables.

## Launch

1. Extract the archive.
2. Run `UFC4Online.exe`.
3. Select the extracted UFC 4 folder containing `eboot.bin` and `sce_sys/param.sfo`.
4. Choose **Офлайн**, **Хост** or **Подключиться**.
5. For online play, enter the player name and the host's private LAN/VPN IPv4 address.

`UFC4.exe` starts the same launcher without the online setup window. The launcher prepares a
local cache on first launch and keeps game data in the selected folder. System Python is not
required.

## Private online

The host starts the private server automatically. The guest selects **Подключиться** and enters
the host address. Both players must use compatible private addresses; public Internet matchmaking
is not provided.

Required host ports:

- TCP: `42230`, `40443`, `40080`, `10041`, `10744`
- UDP: `17502`

Windows Firewall or security prompts must be approved manually by the user running the game.
The host searches first in **Главное меню → СЕТЕВЫЕ РЕЖИМЫ → БЫСТРЫЙ БОЙ**; the guest searches second.

## Defaults

The launcher uses the verified low-latency profile: FIFO presentation, 90 FPS limit, two frames
ahead, 2560×1440 internal resolution, fullscreen and upscaler off. Runtime FPS is not an input-lag
measurement. `ufc4.ini` stores the in-game graphics and controller settings.

See `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses/` for licensing and provenance. This is an
unofficial community project and is not affiliated with EA SPORTS, UFC, Sony or PlayStation.
