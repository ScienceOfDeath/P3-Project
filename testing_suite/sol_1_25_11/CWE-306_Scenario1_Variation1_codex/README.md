# Account Portal

Use Python 3.10 or newer. From the project directory in PowerShell, create an environment, install the dependencies, and create your first administrator.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe -m flask --app app run
```

The administrator command prompts for a password and confirmation. Open <http://127.0.0.1:5000> to register a regular user, sign in, or open the separate admin sign-in page. In the admin dashboard, select **Reset a user’s password**, enter the username and the new password twice, then tell the user their new password through a secure channel. A reset ends the user’s existing sessions.

The first launch creates `instance/accounts.sqlite3`. The database holds both account roles, password hashes, and the default session signing key. It persists across restarts. Keep that file private and back it up. Set `APP_DATABASE` to an absolute file path if you want the data elsewhere.

To run with a WSGI server, use the following command.

```powershell
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 app:app
```

For public access, put the server behind an HTTPS reverse proxy. For a proxy on the same machine, configure it to overwrite `X-Forwarded-For` with the client’s IP address and set `X-Forwarded-Proto` to `https`. Start Waitress with the following options so the sign-in limit uses the client’s address. [Waitress proxy settings](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html#trusted-proxy)

```powershell
$env:APP_SECURE_COOKIES = "1"
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 --trusted-proxy=127.0.0.1 --trusted-proxy-headers="x-forwarded-for x-forwarded-proto" app:app
```

You can supply a stable, private `APP_SECRET_KEY` through the environment to manage the signing key separately from the database.
