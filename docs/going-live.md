# Taking EduCRM live

From the demo to a real office. Allow a day, plus the waiting time for WhatsApp and SMS registration.

## Before any real student data

- [ ] Have someone other than the author test the security. The break-in test was written together with the program.
- [ ] Read “What it cannot do” in the [security note](security-note.pdf), and decide who owns each item.
- [ ] Ask your legal adviser about the notice, parental consent and how long to keep records. The DPDP Rules apply from 13 May 2027.

## 1. The server

1. Use a small computer that stays on, in a locked room, with a battery backup. The cost sheet prices one.
2. Install Ubuntu Server 24.04 and choose **full-disk encryption**. Student names are readable inside the database, so the disk itself must be locked.
3. Copy this folder to it. In the folder, run:

```
sudo apt install python3-venv
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

4. Open `.env` and set:

```
EDUCRM_MODE=office
EDUCRM_INSTITUTE=Your institute
EDUCRM_INSTITUTE_DOMAIN=yourcollege.ac.in
EDUCRM_LAN=true
EDUCRM_KEY_FILE=/media/key/educrm.key
EDUCRM_BACKUP_DIR=/media/backup
```

Keep the key on a different drive from the backups. **Without the key, nobody can open a backup, including you**, so print it or store a second copy in a safe.

5. Create the first manager: `.venv/bin/python -m educrm init`
6. Start it: `.venv/bin/python -m educrm serve`. To start it with the computer, copy `deploy/educrm.service` to `/etc/systemd/system/`, edit the two paths, then run `sudo systemctl enable --now educrm`.

## 2. The office computers

EduCRM runs over HTTPS with the office's own certificate authority. On each computer, install the authority file that the server prints at start (`data/keys/office-authority.crt`), then open `https://<server address>:8470`. The computer shows a six-digit code, and the manager approves it under Security, Computers.

Each computer's key works at one address at a time. If the same key is used at a second address, EduCRM refuses it and alerts the manager, because the key may have been copied.

At the firewall, block:

- remote-control apps such as AnyDesk and TeamViewer;
- VPN, SSH and other tunnels to and from the office computers.

EduCRM cannot see either of them. To the server, somebody who comes in through a registered office computer looks like that computer.

## 3. The public door

Students' messages and private links need an address on the internet. The office door must never have one.

1. Run a tunnel on the server that points only to port **8471**. With Cloudflare Tunnel: `cloudflared tunnel --url https://localhost:8471 --no-tls-verify` for a trial, then a named tunnel for daily use.
2. In `.env`, set `EDUCRM_PUBLIC_URL=https://admissions.yourcollege.in` and `EDUCRM_VISITOR_HEADER=CF-Connecting-IP`.

Never point a tunnel at port **8470**. If someone does it by mistake, EduCRM refuses what a web tunnel passes on, because web tunnels mark each request. A plain TCP tunnel adds no mark, so EduCRM cannot tell.

The tunnel company can read what passes through the public door: enquiries, web chat, private links and incoming WhatsApp and SMS. List it among your processors, beside Meta, the phone company and the mail host.

## 4. The channels

Each channel works on its own. Leave a channel's lines blank and its button stays off. These adapters have been tested against stand-ins, and calls and email also with a real phone server and mail server on the same machine. None has used a live account yet, so try each one with your own phone first.

| Channel | What you need | Where messages arrive |
|---|---|---|
| WhatsApp | A Meta business account, a number, and approved templates | `https://…/hooks/whatsapp` |
| SMS | Your institute, header and templates registered on DLT, and an Exotel account | `https://…/hooks/sms?key=<EDUCRM_EXOTEL_HOOK_SECRET>` |
| Calls | A SIP trunk and Asterisk ([guide](../deploy/asterisk/README.md)), or Exotel | Asterisk: on the server. Exotel: `/hooks/call` and `/hooks/call-status`, with the same key |
| Email | The admissions mailbox, with an app password | Collected every 30 seconds |
| Web chat, form, video, walk-ins | Nothing | Built in |

Meta signs each message with your app secret, and EduCRM checks the signature. Exotel does not sign, so EduCRM checks the secret key in the address instead. Keep that address private.

Students send marksheets and photos. EduCRM cannot open files yet: the timeline shows that one arrived. Ask for such papers through your application form for now.

Besides your own templates, register the five that EduCRM sends by itself: `permission_request`, `data_copy`, `chat_code`, `video_link` and `missed_call`. Their wording is in `educrm/gateway/`. You can turn the reply to missed calls off in Set-up, Sharing leads.

Staff may not call students from ordinary mobile numbers for marketing (TRAI, February 2025). Ask your operator which number series your calls must use.

## 5. The first week

1. Set-up, Programmes: enter fees, dates and eligibility. Every draft uses them. Then open Answers and write the replies you give most often. From then on, a counsellor's new answer waits for a team lead's approval.
2. Set-up, People: add staff, their languages and their desk phone extensions.
3. Set-up, Bring in a list: paste your existing leads, up to 500 at a time, then delete the old spreadsheets. A team lead can bring in 2,000 students a day, a manager 20,000.
4. Security: run the break-in test, press “Back up now”, and restore that backup once on a spare computer to prove it works. Copy the key file there first.
