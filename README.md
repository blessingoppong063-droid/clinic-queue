# Clinic Queue

A web app that lets patients join a clinic queue from their phone, track their place and estimated wait, and get SMS alerts. Staff manage the queue from a dashboard.

Built with Python, Flask and SQLite. SMS via the Africa's Talking sandbox.

## Run it (Windows)

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python seed.py
python run.py
```

Open http://127.0.0.1:5000

Demo staff login: phone `0200000000`, password `staff123`.

## SMS

Without a key, texts print in the terminal. To use the Africa's Talking sandbox:

```
set AT_API_KEY=your-sandbox-key
set AT_USERNAME=sandbox
```

## Tests

```
python -m unittest -v
```
