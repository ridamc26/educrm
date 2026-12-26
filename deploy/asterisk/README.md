# Calls through your own phone server

Use this to pay only the telephone company: one SIP trunk, no per-seat telephony plan.

1. On the EduCRM computer (Ubuntu or Debian): `sudo apt install asterisk`
2. Copy the two `*_educrm.conf` files to `/etc/asterisk/` and include them as each file says.
3. Set up your SIP trunk as a PJSIP endpoint named `trunk`, using the settings from your operator, and send its incoming calls to the context `educrm-in`.
4. Give each counsellor a desk phone or softphone registered as their extension, such as `PJSIP/1004`. The extension is the one set for them in EduCRM.
5. Turn off Asterisk's own call records, so numbers are not kept twice: in `/etc/asterisk/cdr.conf` set `enable=no`.
6. In EduCRM's `.env`:

```
EDUCRM_ASTERISK_HOST=127.0.0.1:5038
EDUCRM_ASTERISK_USER=educrm
EDUCRM_ASTERISK_SECRET=the secret from manager_educrm.conf
EDUCRM_ASTERISK_LINE=your published number
```

Outgoing: Call rings the counsellor's desk phone, then the student. Both see the institute's number.
Incoming: the student hears ringing while EduCRM shows the call to their counsellor. Answer brings it to the desk phone.

Buy the trunk from a licensed operator and ask which number series your calls must use. Promotional calls belong on the 140 series (TRAI).
