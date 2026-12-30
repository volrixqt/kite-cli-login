# kite-cli-login

Log in to Zerodha Kite with your user ID, password and a verification code, the way Zerodha's
[kite-cli](https://github.com/zerodha/kite-cli) does. Then use the official
[kiteconnect](https://github.com/zerodha/pykiteconnect) library as usual. You don't need a Kite Connect app.

> **Unofficial.** This isn't made or supported by Zerodha. It uses the same login API as kite-cli, which
> Zerodha can change at any time.

## Install

```bash
pip install "kite-cli-login[kiteconnect] @ git+https://github.com/volrixqt/kite-cli-login"
```

Needs Python 3.9 or newer. Checked on a real account with kiteconnect 5.2.2.

## Use it

```python
from kite_cli_login import login

session = login("AB1234", password)  # asks for the code in the terminal

kite = session.kite()  # an official KiteConnect client
print(kite.holdings())

ticker = session.ticker()  # an official KiteTicker
```

**Already using kiteconnect?** Only the login changes:

```python
kite = KiteConnect(api_key=session.api_key, access_token=session.access_token, root=session.api_url)
ticker = KiteTicker(session.api_key, session.access_token)
```

You no longer need `generate_session`, an API secret or a redirect URL.

`root` sends requests to `https://api-mobile.kite.trade`, the API kite-cli uses. `session.kite()` sets it for you. The
live feed is `wss://ws.kite.trade` for both.

[examples/quickstart.py](examples/quickstart.py) logs in, shows your cash and streams NIFTY 50. It places no orders.

### Log in without typing a code

Turn on external TOTP in Kite, and pass the key it shows you:

```python
import os

session = login(
    os.environ["KITE_USER_ID"],
    os.environ["KITE_PASSWORD"],
    totp_secret=os.environ["KITE_TOTP_SECRET"],
)
```

### Build your own login screen

```python
from kite_cli_login import KiteLogin

flow = KiteLogin("AB1234", app_uuid=saved_uuid)  # app_uuid is optional
challenge = flow.start(password)
print(challenge.methods)  # such as ("app_code", "sms") or ("totp", "sms")

flow.send_code(challenge)  # only for SMS or email
session = flow.finish(challenge, code, method="sms")

flow.logout(session)  # ends the session
```

`app_uuid` identifies your installation to Kite. Save one UUID and reuse it. Without it, a new one is made each time.

## Good to know

- **Sessions end around 06:00 IST every day.** Log in again after that. `session.expires_at` has the time.
- **Errors** are raised as `KiteLoginError`, with Kite's message, `error_type` and `status`.
- **Kite's limits** on requests, orders and live-feed connections still apply.

## Keep your login safe

- Nothing is saved to disk or logged, and your password is only sent to `api-mobile.kite.trade`.
- Anyone with your access token can trade on your account until it expires. Don't print it, commit it or share it.
- Your password and TOTP key together are a full login. Keep them in a secret store or environment variables, not in code.

## License

[MIT](LICENSE). The login steps follow Zerodha's kite-cli, also MIT ([notice](THIRD_PARTY_LICENSES)).
