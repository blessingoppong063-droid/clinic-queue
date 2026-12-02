# Clinic Queue

A web app that lets patients join a clinic queue from their phone, watch their place and estimated wait, and get SMS alerts. Staff manage the queue from a front-desk dashboard.

Python, Flask, SQLite. No database server needed.

## Run it (Windows PowerShell)

```
python -m venv venv
Set-ExecutionPolicy -Scope Process Bypass
venv\Scripts\activate
pip install -r requirements.txt
python seed.py
python run.py
```

Open http://127.0.0.1:5000

`python seed.py` asks for your name, phone number and a password (hidden as you type), then an optional separate password for the front desk. It then:
- creates your patient account and adds you to today's queue automatically (you are #7)
- creates the front-desk staff login: phone `0200000000` and the staff password you chose
- adds eight demo patients to the queue around you

Run `seed.py` again on another day to fill that day's queue.

## Use your group's name

Open `app/__init__.py` and change the `APP_NAME` line. The name updates in the header, titles and footer.

## Try the demo

1. Log in as yourself to see your ticket: place in line, people ahead and estimated wait.
2. Open a private window, log in as front desk (`0200000000`), and click **Call next patient**.
3. Watch the terminal where `run.py` runs: SMS messages print there (`[SMS stub]`).
4. Refresh your ticket. After a couple of calls you get the "nearly up" text, then your turn.

## SMS

Without a key, texts print in the terminal. To use the Africa's Talking sandbox:

```
$env:AT_API_KEY = "your-sandbox-key"
$env:AT_USERNAME = "sandbox"
```

## Tests

```
python -m unittest -v
```
