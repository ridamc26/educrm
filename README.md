# EduCRM

An admissions CRM that runs inside the office. Counsellors talk to students by phone, WhatsApp, SMS, email, web chat, video and at the front desk, all on one timeline, and never see a phone number.

**[Try it in your browser](https://ridamc26.github.io/educrm/).** The whole program runs inside the page, with invented students. There is nothing to install and no login. There are also [ten slides](https://ridamc26.github.io/educrm/slides/) and a [video](https://ridamc26.github.io/educrm/video/) of two and a half minutes.

Built for TAWG Creatology's problem statement at the NOVA '26 AI Hackathon, IIM Bangalore.

![A counsellor's day: who is waiting, one student's timeline, and contacts under black bars](docs/screens/my-day.png)

## Start it on your own computer

You need Python 3.10 or newer. Nothing else: no database server, no Node, no cloud account.

| Windows | macOS or Linux |
|---|---|
| Double-click `start.bat` | `sh start.sh` |

The first start takes about a minute. Your browser opens, registers this computer and asks who you are. Pick a person: the demo password is filled in.

Everyone in the demo is invented, and their numbers start with 5, which no Indian mobile number does.

## Try these seven things

First put a student's phone beside the office: on Aarav's page, click **…**, then **Hold this student's phone**. You can also open <http://localhost:8471/phone>.

1. **Send a WhatsApp as Aarav** with a phone number in it. It reaches Priya's timeline in about a second, with the number blacked out.
2. **Press “Write a reply” as Priya.** The draft answers what he asked, using only the programme sheet and answers the team lead has approved.
3. **Ask as Aarav: “Is there wifi in the hostel?”** No ready answer covers that, so EduCRM says so instead of guessing. Write the answer once, approve it as Kavita, and every draft can use it.
4. **Type a mobile number into your reply**, in digits or in words. EduCRM will not send it.
5. **Press Call**, and answer on the student's phone. Neither side sees the other's number.
6. **Open <http://localhost:8472>**, which behaves like a connection from home. It is refused, and the manager gets an alert.
7. **Sign in as Meera, open Security, run the break-in test.** Twenty real attacks run against the server in front of you.

To start again with fresh demo data, sign in as Meera and choose **Start the demo again** from the menu at the bottom left. `start-fresh.bat` and `sh start.sh --fresh` do the same when EduCRM is closed.

| A question no draft can answer yet | The answer book |
|---|---|
| ![The reply box points out one open question](docs/screens/open-question.png) | ![Answers to approve, open questions and answers in use](docs/screens/answers.png) |
| **Trying to open it from home** | **The manager's overview** |
| ![EduCRM opens only in the office](docs/screens/from-home.png) | ![Totals for the manager](docs/screens/overview.png) |
| **The break-in test** | **The pipeline** |
| ![Twenty of twenty attacks stopped](docs/screens/break-in-test.png) | ![Each student by stage](docs/screens/pipeline.png) |

## What the case asked for

| Requirement | Where it is |
|---|---|
| Only registered office devices, on the office network | Every request is signed by a key the browser will not hand over, and the connection's own address is checked first. `educrm/gate.py`, `educrm/doors/office.py` |
| Contacts stay masked | No screen, role or button shows a number or address. The server dials and sends. `educrm/vault.py`, `educrm/contacts.py` |
| Bulk export is blocked | There is no export function. Lists stop at 25 rows, opening more than 40 different students in 10 minutes pauses the account, and a hidden number cannot be found by trying |
| Every view is logged | A chained log that shows any edit, removal or cut-off end. `educrm/logbook.py` |
| One gateway, one timeline | Calls, WhatsApp, SMS, email, web chat, video and walk-ins. A missed call gets a message at once. `educrm/gateway/` |
| Lead capture and allocation | Website form, missed calls, messages, walk-ins and CSV lists. Each lead goes to a counsellor by team, language and room, with the reason shown. `educrm/leads.py` |
| Counselling pipeline | From new enquiry to enrolled, with one clear next step for each student. `educrm/assist.py` |
| Role-based views | Counsellors see their students, team leads their team, managers the totals. `educrm/office_api.py` |

## How it works

![Architecture: students reach the public door, staff reach the office door, and one gateway joins every channel to one timeline](docs/architecture.png)

One Python program opens two doors. The **office door** serves the CRM and lets in only registered computers on the office network. The **public door** takes in signed messages, the enquiry form, web chat and private links, and has no way to open a student's record. Behind both is one SQLite file in which contacts and messages are sealed.

A student's question goes through these steps:

1. WhatsApp, SMS, email or chat reaches the gateway, which checks the signature and drops repeats.
2. The sender's number becomes a keyed fingerprint, which finds the student or adds a new one.
3. Numbers and addresses in the text are saved as sealed contacts and blacked out on screen.
4. The counsellor's screen updates at once. If nobody replies in time, a new lead moves to someone else.

**Reply drafts** are written on the same server. Each message is split into its questions, in English, Hindi or Hindi typed in English letters. A line of the programme sheet counts as an answer only if it deals with every word that matters in the question, so “Is there wifi in the hostel?” is not answered with the hostel fee. What no line covers is looked up in the **answer book**, where counsellors write answers and a team lead approves them. What is still open is shown beside the reply, and stays on the student's page until somebody answers it. `educrm/questions.py`, `educrm/answers.py`

If you install [Ollama](https://ollama.com) on the server, a local model can polish the wording. A rewrite that changes a number, or answers an open question by itself, is thrown away. No cloud model is used, because that would send students' conversations out of the office.

## Security

Read the [one-page security note](docs/security-note.pdf): what was built, what was tried against it, how it maps to the DPDP Rules, and what it cannot do.

## Cost

**₹15.28 a seat each month for 50 counsellors, with GST.** That covers a refurbished mini PC, backup drives, a battery, electricity and a web address. It falls to ₹3.82 at 200 seats, because the same server carries them all: 200 simulated counsellors used about 20% of one processor core. WhatsApp, SMS and call charges are listed apart, since every CRM pays them.

Open [docs/cost-per-seat.xlsx](docs/cost-per-seat.xlsx) and change the blue cells to your own figures. Every price has a source and a date, and the two call prices that could not be confirmed are marked.

## Tests

```
.venv/bin/python -m unittest discover -s tests -t .     # Windows: .venv\Scripts\python
```

- **170 server tests** cover the vault, log, network and device checks, every channel, consent, allocation, drafts, backups and HTTPS, and what happens when many people act at the same moment. They pass on Linux with Python 3.10 to 3.14, and on Windows 11 with Python 3.15. GitHub runs them again on both systems after every push.
- **Reading questions** is tested on 775 invented messages, each labelled with what it asks (`tests/questions.txt`). The word lists were tuned on them, so new wording will sometimes be misread: of the last 50 messages, before any tuning on them, 41 were read exactly as labelled, and two questions were passed over.
- **Phone calls** are tested through a real [Asterisk](https://www.asterisk.org) server in both directions. These nine tests are skipped if Asterisk is not installed.
- **18 browser journeys** follow a counsellor, team lead, manager, student and parent through the app, and check that every word stands out from its background: `pip install playwright`, `playwright install chromium`, then `python -m unittest tests.browser.test_journeys`. Three more follow the online demo's guide before each new version of it is published.
- **Load and age:** `tools/load_test.py` and `tools/year_test.py` produce the figures in the cost sheet.

**Not tested yet:** live WhatsApp, Exotel, SIP trunk and mailbox accounts, which need the institute's own registrations. Their adapters follow the providers' documents and are tested against local stand-ins. Video between two networks may need a relay (TURN) server.

## The online demo

<https://ridamc26.github.io/educrm/> is for people who cannot visit an office. The page loads Python for browsers ([Pyodide](https://pyodide.org)), then this same server, its database and its screens, and runs them inside one tab. Nothing you type leaves your browser, and closing the tab removes it. It was tested in Chrome, Firefox and WebKit, the engine of Safari.

An institute does not use it. There, the server runs on a computer in the office, as above. Three things differ in the page: every screen shares one computer's key, messages and calls reach only the simulated phone, and the attack that sends all its requests together has to send them one by one, because a browser tab has a single thread. `online_demo/` (the slides and the video are on the `media` branch)

## Commands

| | |
|---|---|
| `python -m educrm serve --lan` | Let other office computers connect, over HTTPS |
| `python -m educrm break-in` | Run the twenty attacks against the running server |
| `python -m educrm check-log` | Check that no log entry was changed or removed |
| `python -m educrm backup` / `restore FILE` | Encrypted backup, and back again |
| `python -m educrm reset` | Reload the synthetic data |

## Folders

```
educrm/          the server: gate, vault, logbook, leads, questions, answers, drafts, demo data
  doors/         office door and public door
  gateway/       one gateway, and an adapter for each provider
web/             the screens, in plain JavaScript with no build step
online_demo/     the same program, packed to run inside a browser tab
tests/  tools/   tests, load test, one-year test
deploy/          Asterisk settings for calls through your own phone line
docs/            diagram, security note, cost sheet, going-live guide
```

To run it with real students, follow [docs/going-live.md](docs/going-live.md).

## Licences of what it uses

Python (PSF), SQLite (public domain), Starlette and Uvicorn (BSD-3-Clause), cryptography (Apache-2.0 or BSD-3-Clause), and the Anek typeface by Ek Type (SIL Open Font License, text in `web/shared/fonts/OFL.txt`). The online demo adds Pyodide (MPL-2.0). Asterisk (GPL-2.0) is a separate program that you install only if you want it.
