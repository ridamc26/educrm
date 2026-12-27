# EduCRM

An admissions CRM that runs inside the office. Counsellors reach students by phone, WhatsApp, SMS, email, web chat, video and at the front desk, all on one timeline. Staff never see a saved phone number.

**[Try it in your browser](https://ridamc26.github.io/educrm/).** The whole program runs inside the page, with invented students. There is nothing to install and no login. There are also [ten slides](https://ridamc26.github.io/educrm/slides/) and a [short video](https://ridamc26.github.io/educrm/video/).

Built by Ridam Chowdhary for TAWG Creatology's problem statement at the NOVA '26 AI Hackathon, IIM Bangalore.

![A counsellor's day: who is waiting, one student's timeline, and contacts under black bars](docs/screens/my-day.png)

## Try it in five minutes

Open the [live link](https://ridamc26.github.io/educrm/). The first load is about 16 MB. A yellow guide at the top leads you through, with the student's phone beside the office. What to look for:

1. **Numbers stay hidden.** Aarav's number and email are under black bars, for the counsellor, the team lead and the manager.
2. **One timeline.** Send a WhatsApp from Aarav's phone with a number in it. It reaches Priya at once, with the number blacked out.
3. **Drafts name open questions.** Press **Write a reply**. The draft uses the programme sheet and approved answers. A yellow strip names the question that nobody has answered yet.
4. **No personal phones.** Let Priya send her own number, in digits, in words, in Hindi or in two halves. EduCRM stops it.
5. **Calls without a number.** Press **Call**, answer on the phone, and record the call with two taps.
6. **One answer for everybody.** Kavita, the team lead, approves an answer once. From then on every draft can use it.
7. **Only in the office.** Open **From home**. It is refused, and the manager gets an alert.
8. **Break in.** Run the break-in test as Meera, the manager. Twenty attacks run against the copy in front of you.
9. **Lose a computer.** See whose records it opened, and shut it out.
10. **Use your own phone.** Scan the code, as described below.

### Use your own phone

On the live link, click **Use a real phone** and scan the code with a phone's camera. There is nothing to install. Your phone becomes a student's phone: ask the college a question, write as Aarav, let it ring when Priya calls, then try to open EduCRM from it.

What you send crosses a public message relay, sealed with AES-256-GCM. The key is only in the code, so the relay sees sealed notes and nothing else. Please use an invented name and number. This exists only in the online demo. The office version has no relay.

## Run it on your own computer

You need Python 3.10 or newer. Nothing else: no database server, no Node, no cloud account. Download this repository (**Code**, then **Download ZIP**), extract it and open the folder.

| Windows | macOS or Linux |
|---|---|
| Double-click `start.bat` | `sh start.sh` |

The first start takes about a minute, because it fetches three packages. Then your browser opens, registers this computer and asks who you are. Pick a person: the demo password is filled in.

- **The student's phone:** on Aarav's page, click **…**, then **Hold this student's phone**. Or open <http://localhost:8471/phone>.
- **A connection from home:** open <http://localhost:8472>.
- **Fresh demo data:** sign in as Meera, open the menu at the bottom left and choose **Start the demo again**. With EduCRM closed, `start-fresh.bat` or `sh start.sh --fresh` does the same.

Everyone in the demo is invented. Their numbers start with 5, which no Indian mobile number does.

| A question no draft can answer yet | The answer book |
|---|---|
| ![The reply box points out one open question](docs/screens/open-question.png) | ![Answers to approve, open questions and answers in use](docs/screens/answers.png) |
| **Trying to open it from home** | **The manager's overview** |
| ![EduCRM opens only in the office](docs/screens/from-home.png) | ![Totals for the manager](docs/screens/overview.png) |
| **The break-in test** | **The pipeline** |
| ![Twenty of twenty attacks stopped](docs/screens/break-in-test.png) | ![Each student by stage](docs/screens/pipeline.png) |

## What is real, and what is simulated

- **Works now:** the server, its database and encryption, the network and computer checks, the log, web chat, the enquiry form, video, the front desk, drafts, the answer book, allocation, the pipeline and backups.
- **Simulated in the demo:** WhatsApp, SMS, email and phone calls reach a pretend phone on the screen. The connection from home is a third port on the same computer.
- **Written, but not used with live accounts yet:** WhatsApp through Meta's Cloud API, SMS and calls through Exotel, and ordinary mailboxes. They follow the providers' documents and are tested against stand-ins. Two were also tested with real servers on the same machine: calls with Asterisk, and email with Postfix and Dovecot.
- **Not there yet:** opening the files that students send. The timeline shows that a file arrived and that EduCRM cannot open it. Encrypted file storage comes first on the list of what is next. Video between two networks may need a relay (TURN) server.

## Cost

**₹7.69 a seat a month on a PC the office already has. ₹15.28 with a refurbished server bought for it.** Both are for 50 counsellors, with GST. They cover backup drives, a battery, electricity and a web address. With the server, it falls to ₹3.82 at 200 seats, because one computer carries them all: 200 simulated counsellors used about 15% of one processor core on a test server.

Not included, and listed apart: messages and calls, about ₹610 a seat at 40 replies and 90 call minutes a day, and IT time. Two hours of IT time a month at ₹500 would add ₹20 a seat.

Open [docs/cost-per-seat.xlsx](docs/cost-per-seat.xlsx) and change the blue cells to your own figures. Every price in the ₹15.28 has a source and a date. The call price is an assumption to confirm with a telecom company.

## What the case asked for

| Requirement | Where it is |
|---|---|
| Only registered office devices, on the office network | Four checks on every request: network, computer, sign-in, role. Each request is signed by a key the browser will not hand over. `educrm/gate.py`, `educrm/doors/office.py` |
| Contacts stay masked | Once a number is saved, no screen, role or button shows it. One typed at the front desk is masked as soon as the field is left. The server dials and sends. `educrm/vault.py`, `educrm/contacts.py`, `educrm/spotting.py` |
| Bulk export is blocked | There is no export function. Lists show 25 rows, or 25 for each pipeline stage. Opening more than 40 different students in 10 minutes pauses the account, and a hidden number cannot be found by trying |
| Every view is logged | Each time a record is opened, in a chained log that shows any edit, removal or cut-off end. `educrm/logbook.py` |
| One gateway, one timeline | Calls, WhatsApp, SMS, email, web chat, video and walk-ins. A missed call gets a message at once. `educrm/gateway/` |
| Lead capture and allocation | Website form, missed calls, messages, walk-ins and CSV lists. A new lead goes first to someone who is signed in, on the right team, who speaks the student's language, with the reason shown. `educrm/leads.py` |
| Counselling pipeline | From new enquiry to enrolled, with one clear next step for each student. `educrm/assist.py` |
| Role-based views | Counsellors see their students, team leads their team, managers the totals. `educrm/office_api.py` |

## How it works

![Architecture: students reach the public door, staff reach the office door, and one gateway joins every channel to one timeline](docs/architecture.png)

One Python program opens two doors. The **office door** serves the CRM and lets in only registered computers on the office network. The **public door** takes in messages, the enquiry form, web chat and private links. It has no sign-in and no search, and a private link shows students only their own copy. Behind both is one SQLite file in which contacts and messages are sealed.

A student's message goes through these steps:

1. WhatsApp, SMS, email or chat reaches the gateway. It checks Meta's signature or Exotel's secret key, and drops repeats.
2. The sender's number becomes a keyed fingerprint, which finds the student or adds a new one.
3. Numbers and addresses in the text are blacked out before anyone reads it, also when they are in words or split over several messages. One that is written plainly is saved as a sealed contact.
4. The counsellor's screen updates at once. If nobody replies in time, a new lead moves to someone else.

**Reply drafts** are written on the same server, with rules and word lists. Each message is split into its questions, in English, Hindi or Hindi typed in English letters. Fees, dates, scholarships, eligibility, the length of the course and the hostel price come from the **programme sheet**. Everything else comes from the **answer book**, where counsellors write answers and a team lead approves them. A question that neither covers is shown beside the reply, and stays on the student's page until somebody answers it. The rules will sometimes misread a question, so a person checks every draft before it goes. `educrm/questions.py`, `educrm/answers.py`

If you install [Ollama](https://ollama.com) on the server, a local model can reword the draft. A rewrite that changes a number, or answers an open question by itself, is thrown away. This has been tested only against a stand-in for Ollama. EduCRM calls no cloud model, because that would send students' conversations out of the office.

## Security

Read the [one-page security note](docs/security-note.pdf): what was built, what was tried against it, how it maps to the DPDP Rules, and what it cannot do. Two limits to know first: a phone camera can copy a screen, and EduCRM cannot notice a VPN or SSH tunnel that runs on a registered office computer. Block those at the firewall.

The break-in test runs twenty attacks. Eighteen send real requests to the running server, and two attack the database file. In the online demo they are function calls inside the tab, and the home address is simulated.

## Tests

```
.venv/bin/python -m unittest discover -s tests -t .
```

Run `sh start.sh` once first: it makes the `.venv` folder. On Windows, write `.venv\Scripts\python` instead of `.venv/bin/python`, here and below.

- **188 server tests** cover the vault, log, network and computer checks, every channel, consent, allocation, drafts, backups and HTTPS, and what happens when many people act at the same moment.
- **21 browser journeys** follow a counsellor, team lead, manager, student and parent through the app, and check that every word stands out from its background.
- **4 online demo tests** follow the guide, and join with a second browser as the phone, before each new version is published.
- **After every change, GitHub** runs all 188 server tests on Linux, with a real phone server and a real mail server, and 178 of them on Windows. The browser journeys run in Chrome on Linux and in Microsoft Edge on Windows. The live demo's guide is followed from start to end in Firefox and in WebKit, the engine of Safari.
- **Reading questions** is tested on more than 770 invented messages, each labelled with what it asks (`tests/questions.txt`). The word lists were tuned on them, so new wording will sometimes be misread.
- **Phone calls** run through a real [Asterisk](https://www.asterisk.org) server in both directions, and **email** through a real [Postfix](https://www.postfix.org) and [Dovecot](https://www.dovecot.org) mail server. These tests are skipped where the servers are not installed. The email test also needs root.
- **Load and age:** `tools/load_test.py` and `tools/year_test.py` produce the figures in the cost sheet.

The browser journeys need Playwright:

```
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python -m unittest tests.browser.test_journeys
```

**Not tested:** live WhatsApp, Exotel, telephone line and mailbox accounts, and a real language model.

## The online demo

<https://ridamc26.github.io/educrm/> is for people who cannot visit an office. The page loads Python for browsers ([Pyodide](https://pyodide.org)), then this same server, its database and its screens, and runs them inside one tab. What you type stays in your browser, unless you choose to add a real phone. Closing the tab removes it. `online_demo/` (the slides and the video are on the `media` branch)

An institute does not use it. There, the server runs on a computer in the office, as above. The main differences in the page:

- every screen shares one computer's key;
- messages and calls reach only the pretend phone, or a phone that scanned the code;
- the attack that sends all its requests together has to send them one by one, because a browser tab has a single thread;
- screens lock after four quiet hours, not after 20 minutes.

## Commands

| | |
|---|---|
| `.venv/bin/python -m educrm serve --lan` | Let other office computers connect, over HTTPS |
| `.venv/bin/python -m educrm break-in` | Run the twenty attacks against the running server |
| `.venv/bin/python -m educrm check-log` | Check that no log entry was changed or removed |
| `.venv/bin/python -m educrm backup` | Write an encrypted backup |
| `.venv/bin/python -m educrm restore FILE` | Bring a backup back. Stop EduCRM first |
| `.venv/bin/python -m educrm reset` | Reload the synthetic data |

To run it with real students, follow [docs/going-live.md](docs/going-live.md).

## Folders

```
educrm/          the server: gate, vault, logbook, leads, questions, answers, drafts, demo data
  doors/         office door and public door
  gateway/       one gateway, and an adapter for each provider
web/             the screens, in plain JavaScript with no build step
online_demo/     the same program, packed to run inside a browser tab
tests/  tools/   tests, load test, one-year test
deploy/          Asterisk settings for calls through your own phone line
docs/            diagram, security note, cost sheet, going-live guide, credits
```

## Credits

**AI used to build this:** Claude, by Anthropic, for research, code, tests, documents, slides and the video. Kokoro-82M for the voice in the video. Google Gemini for one planning chat about the case.

**Borrowed parts:** Python, SQLite, Starlette, Uvicorn, cryptography and the Anek typeface. The online demo adds Pyodide and public MQTT relays by EMQX, HiveMQ and shiftr.io. Asterisk and Ollama are separate programs that you install only if you want them. [docs/credits.md](docs/credits.md) lists every part with its licence.
