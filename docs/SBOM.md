# Parts list

Python packages with exact versions and download hashes: `requirements.lock`. The hashes were taken from PyPI on 22 December 2026 and cover this kind of laptop only (64-bit Windows, Python 3.12). All came from PyPI. Python 3.12.16 came through uv from the python-build-standalone project. Speech models with hashes: `get_models.py`. `build_env.ps1` puts all of it in place again.

| Part | Source | Licence | Check |
|---|---|---|---|
| Speaker model (3D-Speaker CAM++, zh/en) | k2-fsa/sherpa-onnx releases, from the 3D-Speaker project | see the 3D-Speaker project | Matches the digest GitHub publishes: `53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b` |
| Wake-word model (gigaspeech 3.3M) | k2-fsa/sherpa-onnx releases | see its README | No published hash. Recorded: `f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a` |
| English voice (Piper, LJSpeech) | same | recordings are public domain | Published hash matched |
| English voice (Piper, Jenny, British) | same | see github.com/dioco-group/jenny-tts-dataset: attribution; not used for videos | Published hash matched |
| Hindi voice (Piper, Priyamvada) | same | CC BY-NC-SA 4.0: personal use only, blocked for videos | Published hash matched |
| Face finder (YuNet) | OpenCV Zoo | MIT | Matches the digest GitHub publishes: `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` |
| Face comparison (SFace) | OpenCV Zoo | Apache-2.0 | Matches the digest GitHub publishes: `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79` |
| Speech detection (Silero) | same | MIT | Published hash matched |
| espeak-ng (inside sherpa-onnx 1.x) | same | GPL-3.0: matters if you ever distribute SHADOW | n/a |
| FFmpeg (inside imageio-ffmpeg) | PyPI | GPL build: same remark | n/a |

**Known advisory (22 December 2026):** Pillow 13.0.0, CVE-2026-137940, a crash in `ImageMath`. No fixed version exists yet. SHADOW does not use `ImageMath`. All 36 packages, `truststore` included, were checked against the OSV database on that day; this was the only finding.

The six packages added for documents (pypdfium2, python-docx, openpyxl, python-pptx, et-xmlfile, xlsxwriter) had no known advisory at osv.dev on the same day.

## Python packages

| Package | Version | Licence stated by the package |
|---|---|---|
| aiohappyeyeballs | 2.7.1 | PSF-2.0 |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT |
| aiosignal | 1.4.0 | Apache-2.0 |
| attrs | 26.1.0 | MIT |
| beautifulsoup4 | 4.15.0 | MIT |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.1 | BSD-3-Clause |
| colorama | 0.4.6 | BSD |
| comtypes | 1.5.0 | MIT |
| ddgs | 9.16.1 | MIT |
| frozenlist | 1.8.0 | Apache-2.0 |
| greenlet | 3.5.6 | MIT AND PSF-2.0 |
| idna | 3.22 | BSD-3-Clause |
| imageio-ffmpeg | 0.8.2 | BSD |
| iniconfig | 2.3.1 | MIT |
| lxml | 6.2.1 | BSD-3-Clause |
| multidict | 7.3.0 | Apache-2.0 |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| opencv-python-headless | 5.1.0.95 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pillow | 13.0.0 | MIT-CMU |
| playwright | 1.66.1 | Apache-2.0 |
| pluggy | 1.7.0 | MIT |
| primp | 2.0.2 | MIT |
| propcache | 0.5.4 | Apache-2.0 |
| psutil | 7.2.2 | BSD-3-Clause |
| pycparser | 3.12 | BSD-3-Clause |
| pygments | 2.21.0 | BSD-2-Clause |
| pytest | 9.2.0 | MIT |
| sherpa-onnx | 1.13.8 | Apache-2.0 |
| sherpa-onnx-core | 1.13.8 | Apache-2.0 |
| sounddevice | 0.5.6 | MIT |
| soupsieve | 4.1.6 | MIT |
| truststore | 0.10.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| tzdata | 2026.6 | Apache-2.0 |
| pypdfium2 | 5.16.0 | Apache-2.0 OR BSD-3-Clause (contains PDFium) |
| python-docx | 1.2.0 | MIT |
| openpyxl | 3.1.5 | MIT |
| python-pptx | 1.0.2 | MIT |
| et-xmlfile | 2.0.0 | MIT |
| xlsxwriter | 3.3.7 | BSD-2-Clause |
| yarl | 1.25.1 | Apache-2.0 |

The wheels of numpy, opencv, lxml, Pillow and playwright also contain other free software; its licences are inside the installed packages.

sherpa-onnx is held below version 2 because 2.x no longer includes the pronunciation engine these voices need.
