# Third-party notices

This file is an engineering inventory, not legal advice. Project-owned material is offered under `GPL-3.0-only`; see `LICENSE` and `LICENSE-SCOPE.md`. The source archive declares but does not vendor Python or PlatformIO packages. The separate Mac app **does** bundle CPython 3.11.15 and its wheels. Their exact package/version inventory is `APP_COMPONENTS.json`, and the wheel lock is `requirements-py311-macos-arm64.lock`; the CPython license and available wheel notice files are retained inside the app. Some upstream wheel metadata leaves the license field blank or incomplete, so this inventory is not a license opinion. The prior Python 3.9/macOS ARM64 source-install lock is `requirements-py39-macos-arm64.lock`; `SBOM.json` records that earlier dependency audit snapshot. Standard upstream texts available in the audit cache are under `LICENSES/`.

## Firmware dependencies

| Component | Version | SPDX conclusion | Notes |
|---|---:|---|---|
| GxEPD2 | 1.6.9 | GPL-3.0-only | Local tag license is GPL v3; no project-specific “or later” grant was found. Appendix sample text is not treated as a grant. |
| WebSockets | 2.7.3 | LGPL-2.1-or-later | Source headers explicitly allow 2.1 or later; bundled libb64 notice is retained separately. |
| Adafruit GFX | 1.12.6 | BSD-3-Clause | Required directly; includes separately-noticed font/sample material upstream. |
| Adafruit BusIO | 1.17.4 | MIT | Transitive through GFX, explicitly pinned for reproducibility. |
| ArduinoJson | 7.4.3 | MIT | Required directly. |
| NimBLE-Arduino | 2.5.1 | Apache-2.0 plus bundled notices | Required directly; upstream tree contains additional component notices. |
| Arduino-ESP32 | local package snapshot | LGPL-2.1-or-later plus component licenses | Framework fetched by PlatformIO; not included in the source ZIP. |

## Optional firmware preparation tools (local test.13 candidate)

The nested esptool Python dependencies have their own `requirements-esptool-py311-macos-arm64.lock` (9 exact wheels with SHA256). The fixed esptool hook is replaced by this locked wheel installation; other unapproved package lifecycle commands are refused, without modifying downloaded upstream source/notices. The locks cover CPython3.11/macOS ARM64 only, not arbitrary hosts.

These tools are not embedded in the public App or source ZIP. After an explicit user action, the private preparation environment downloads PlatformIO Core6.1.19 using the separate Python3.11/macOS ARM64 SHA256 wheel lock, `requirements-firmware-py311-macos-arm64.lock`. Platform/platform-package/library versions are pinned in `shared/firmware/platformio.ini`; preparation verifies required versions and records local payload SHA256 values. This is not a cross-platform lock or an upstream legal certification.

The fixed baseline is espressif32 7.1.0, Arduino framework3.20017.241212+sha.dcc1105b, esptool package2.41100.260830, Xtensa-S3/RISC-V8.4.0+2021r2-patch5 and SCons4.40801.0, plus the six libraries above. Each downloaded package retains its upstream licenses/notices (compiler/runtime subcomponents may have different licenses or exceptions). No project-wide GPL grant replaces them. A private build containing a font or private configuration is not a public redistribution artifact. Future redistribution of any toolchain or binary requires a new component/license inventory and applicable source/notice review; the earlier `SBOM.json` must not be mistaken for this on-demand environment's manifest.

## Python date dependency

| Component | Version | SPDX conclusion | Notes |
|---|---:|---|---|
| lunar-python | 1.4.8 | MIT | Required for lunar calendar and solar-term calculations; pure Python and installable on the verified macOS ARM64 baseline. |

## Fonts and visual resources

MiSans raw fonts, generated headers, glyph data and firmware binaries are excluded. Only the explicitly approved raster demo outputs under `docs/images/` are included; their provenance, synthetic data and scope are documented there. Raster text output does not distribute the font files. Users fetch MiSans only from [Xiaomi's official MiSans page](https://hyperos.mi.com/font/) and run the local importer. Noto Serif SC, Inter and Lora are fetched from Google Fonts and identified there as OFL-1.1; no font files are distributed. The historical WenQuanYi mirror has no authoritative license file, so the public setup script no longer downloads it and uses the OFL vector-font fallback. Unverified historical icon PNGs remain excluded. The sole permitted project icon is the owner-approved B2 Is original with a pinned SHA-256; its provenance and GPL scope are documented in [the asset notice](shared/tools/app/macos/assets/README.md). It contains no redistributed font file and does not imply OpenAI affiliation.

## Adapted and upstream source

The codebase identifies `datascale-ai/inksight` as its upstream, whose repository is MIT-licensed; that exact upstream notice is retained under `LICENSES/InkSight-upstream-MIT.txt`. At revision `ea73138e8f69b8632d39295afeab32c3560d92c4`, 124 candidate files have exact Git-blob matches, including `epd_wft.h`, `epd4in2_wft.h`, built-in modes and the robot bitmap. That original audit snapshot had no Git metadata; the current public repository history does not retroactively establish its upstream fork point or ownership of later additions.

`EPD_4in26.*` and `DEV_Config.*` retain Waveshare's MIT-style file headers. They were compared with Waveshare e-Paper revision `a794fbc39656b0f93938d1ffb3fdc77eaed9e9fc`; local files include ESP32/Arduino adaptation and timeout/configuration changes, so they are not represented as byte-identical upstream copies.

## Project daily messages and runtime sources

The source candidate distributes four publisher-approved, AI-assisted project
daily messages under `GPL-3.0-only`. The release builder places them at
`shared/backend/data/daily_messages.json`; it does not distribute the separate
12-entry production corpus labelled `CC0-1.0`. The publisher states that the four
messages were mainly generated through this project's Codex/DeepSeek tasks and
that no third-party content was separately introduced. This is a publisher
statement, not independent proof of originality, non-infringement, or ownership
of all rights.

Runtime use of third-party news feeds is governed separately. Release defaults
disable every remote source; an operator must review current source terms before
enabling one. See the phase 14 source policy and matrix.

## Public reset replay excerpts

`shared/backend/tests/fixtures/reset_v3/november_tibo.json` contains brief original-post excerpts by Tibo (@thsottiaux), preserved with original links and publication times solely for regression replay. The excerpts are third-party material, not project-authored GPL text; no profile, media, credentials or account data is bundled.
