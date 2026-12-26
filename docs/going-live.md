# Taking EduCRM live

From the demo to a real office. Allow a day, plus the waiting time for WhatsApp and SMS registration.

## Before any real student data

- [ ] Have someone other than the author test the security.
- [ ] Read “What it cannot do” in the [security note](security-note.pdf), and decide who owns each item.
- [ ] Ask your legal adviser about the notice, parental consent and how long to keep records. The DPDP Rules apply from 13 May 2027.

## 1. The server

1. Use a small computer that stays on, in a locked room, with a battery backup. The cost sheet prices one.
2. Install Ubuntu Server 24.04 and choose **full-disk encryption**. Student names are readable inside the database, so the disk itself must be locked.
3. Copy this folder to it and run `cp .env.example .env`. Set:

```
EDUCRM_MODE=office
EDUCRM_INSTITUTE=Your institute
EDUCRM_INSTITUTE_DOMAIN=yourcollege.ac.in
EDUCRM_LAN=true
EDUCRM_KEY_FILE=/media/key/educrm.key
EDUCRM_BACKUP_DIR=/media/backup
```

Keep the key on a different drive from the backups. **Without the key, nobody can open a backup, including you**, so print it or store a second copy in a safe.

4. Create the first manager: `.venv/bin/python -m educrm init`
5. Start it: `.venv/bin/python -m educrm serve`. To start it with the computer, copy `deploy/educrm.service` to `/etc/systemd/system/`, edit the two paths, then run `sudo systemctl enable --now educrm`.

## 2. The office computers

EduCRM runs over HTTPS with the office's own certificate authority. On each computer, install the authority file that the server prints at start (`data/keys/office-authority.crt`), then open `https://<server address>:8470`. The computer shows a six-digit code, and the manager approves it under Security, Computers.

At the firewall, block remote-control apps such as AnyDesk and TeamViewer. EduCRM cannot see them.

## 3. The public door

Students' messages and private links need an address on the internet. The office door must never have one.

1. Run a tunnel on the server that points only to port **8471**. With Cloudflare Tunnel: `cloudflared tunnel --url https://localhost:8471 --no-tls-verify` for a trial, then a named tunnel for daily use.
2. In `.env`, set `EDUCRM_PUBLIC_URL=https://admissions.yourcollege.in` and `EDUCRM_VISITOR_HEADER=CF-Connecting-IP`.

If someone points a tunnel at the office door by mistake, EduCRM refuses everything that comes through it. The tunnel company can read what passes through the public door, so list it among your processors.

## 4. The channels

Each channel works on its own. Leave a channel's lines blank and its button stays off.

| Channel | What you need | Where messages arrive |
|---|---|---|
| WhatsApp | A Meta business account, a number, and approved templates | `https://…/hooks/whatsapp` |
| SMS | Your institute, header and templates registered on DLT, and an Exotel account | `https://…/hooks/sms?key=<EDUCRM_EXOTEL_HOOK_SECRET>` |
| Calls | A SIP trunk and Asterisk ([guide](../deploy/asterisk/README.md)), or Exotel | Asterisk: on the server. Exotel: `/hooks/call` and `/hooks/call-status`, with the same key |
| Email | The admissions mailbox, with an app password | Collected every 30 seconds |
| Web chat, form, video, walk-ins | Nothing | Built in |

Besides your own templates, register the five that EduCRM sends by itself: `permission_request`, `data_copy`, `chat_code`, `video_link` and `missed_call`. Their wording is in `educrm/gateway/`. You can turn the reply to missed calls off in Set-up, Sharing leads.

Staff may not call students from ordinary mobile numbers for marketing (TRAI, February 2025). Ask your operator which number series your calls must use.

## 5. The first week

1. Set-up, Programmes: enter fees, dates and eligibility. Every draft uses them. Then open Answers and write the replies you give most often. From then on, a counsellor's new answer waits for a team lead's approval.
2. Set-up, People: add staff, their languages and their desk phone extensions.
3. Set-up, Bring in a list: paste your existing leads, then delete the old spreadsheets.
4. Security: run the break-in test, press “Back up now”, and restore that backup once on a spare computer to prove it works. Copy the key file there first.
