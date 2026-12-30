"""Log in, print your available cash, then stream NIFTY 50 for a few seconds. Places no orders."""

import getpass
import os
import time

from kite_cli_login import login

session = login(
    os.environ.get("KITE_USER_ID") or input("Kite user ID: "),
    os.environ.get("KITE_PASSWORD") or getpass.getpass("Kite password: "),
    totp_secret=os.environ.get("KITE_TOTP_SECRET"),
)
print(f"Logged in as {session.user_id} until {session.expires_at:%d %b %H:%M} IST")

kite = session.kite()
print("Available cash:", kite.margins("equity")["available"]["live_balance"])

NIFTY_50 = 256265
ticker = session.ticker()


def on_connect(ws, response):
    ws.subscribe([NIFTY_50])


def on_ticks(ws, ticks):
    print("NIFTY 50:", ticks[0]["last_price"])


ticker.on_connect = on_connect
ticker.on_ticks = on_ticks
ticker.connect(threaded=True)
time.sleep(10)
ticker.close()
