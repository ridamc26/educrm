# Credits

What EduCRM uses that somebody else made, with its licence, and which AI helped. Everything else in this repository was written for the NOVA '26 AI Hackathon.

## AI used

| Tool | What it was used for |
|---|---|
| Claude, by Anthropic | Research, code, tests, documents, slides and the video |
| Kokoro-82M, an open text-to-speech model (Apache-2.0) | The voice in the video |
| Google Gemini | One planning chat about the case, on 27 December 2026 |

EduCRM itself calls no cloud model. An optional local model, through [Ollama](https://ollama.com), can reword a draft. That was tested only against a stand-in.

## In the program

| Part | Licence | Used for |
|---|---|---|
| Python | PSF-2.0 | The server |
| SQLite, which comes with Python | Public domain | The database |
| Starlette | BSD-3-Clause | Web pages and addresses |
| Uvicorn | BSD-3-Clause | The web server |
| cryptography | Apache-2.0 or BSD-3-Clause | Sealing, signatures, certificates |
| OpenSSL, inside cryptography | Apache-2.0 | The same |
| anyio, h11 | MIT | Needed by Starlette and Uvicorn |
| idna, click | BSD-3-Clause | The same |
| typing_extensions | PSF-2.0 | The same |
| cffi | MIT, or MIT-0 in newer versions | Needed by cryptography |
| pycparser | BSD-3-Clause | The same |
| Anek typeface, by Ek Type | OFL-1.1, text in `web/shared/fonts/OFL.txt` | Every screen |

The icons were drawn for EduCRM. The screens use no JavaScript library.

## Only in the online demo

| Part | Licence or owner | Used for |
|---|---|---|
| Pyodide | MPL-2.0 | Python inside the browser |
| sniffio | MIT or Apache-2.0 | Needed by anyio there |
| six | MIT | Comes with Pyodide's packages |
| Public MQTT relays | Run by EMQX, HiveMQ and shiftr.io | Carry sealed notes between the page and a real phone |
| GitHub Pages | Run by GitHub | Hosts the page |

## Separate programs, installed only if you want them

| Part | Licence | Used for |
|---|---|---|
| Asterisk | GPL-2.0 | Calls through your own phone line. Not included here |
| Ollama | MIT | A local model that rewords drafts. Not included here |

## For the tests, slides and video

| Part | Licence | Used for |
|---|---|---|
| Postfix, Dovecot | EPL-2.0 or IPL-1.0, MIT and LGPL-2.1 | A real mail server for the email test. Not included here |
| Playwright | Apache-2.0 | Tests in a real browser |
| PptxGenJS, sharp | MIT, Apache-2.0 | Making the slides |
| Carlito typeface | OFL-1.1 | Pictures of the slides |
| FFmpeg, OpenCV, Pillow, openpyxl | Open source, not included here | Making the video and the cost sheet |

## Documents that were followed

The message formats come from the providers' own pages: Meta's WhatsApp Business Platform, Exotel, and Asterisk. Prices and their sources are in the [cost sheet](cost-per-seat.xlsx). The DPDP Rules are from the Gazette of India, G.S.R. 846(E), 13 November 2025.
