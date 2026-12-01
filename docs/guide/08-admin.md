## Notifications {#notifications}

Under **Notifications**, add one or more channels. Every channel gets a message when a
connection or transformation **starts** failing, and one more when it **works again**.
Repeated failures in between send nothing, so a schedule of every 15 minutes cannot flood
the chat.

- **Saving checks the settings without posting anything.** Use **Send test message** to
  see a real message.
- **Delivery status:** the list shows when the last message was delivered, or why it was
  not.
- **Links:** set `PIPECRATE_PUBLIC_URL` (for example `https://data.example.com`) and each
  message links to the run. Without it, messages have no link.

### Email {#channel-email}

| Field | What to enter |
|---|---|
| SMTP server, Port, Security | See the table below |
| Username, Password | The mailbox that sends; leave blank if the server needs no sign-in |
| From | The sender address, usually the same mailbox |
| To | One or more addresses, separated by commas |

| Provider | SMTP server | Port | Security |
|---|---|---|---|
| Gmail and Google Workspace | `smtp.gmail.com` | 587 | `starttls` |
| Microsoft 365 | `smtp.office365.com` | 587 | `starttls` |
| Amazon SES | `email-smtp.<region>.amazonaws.com` | 587 | `starttls` |
| Port 465 servers | as given | 465 | `ssl` |

#### Password or app password {#email-password}

- **Gmail:** the normal password does not work. Turn on **2-Step Verification** for the
  Google account, open [App passwords](https://myaccount.google.com/apppasswords), create
  one named `PipeCrate`, and paste the 16 letters as the password. Workspace
  administrators can turn app passwords off.
- **Amazon SES:** use the **SMTP credentials** created in the SES console, not IAM access
  keys.

> [!WARNING]
> Microsoft is retiring password sign-in (Basic authentication) for SMTP in Microsoft 365.
> If your tenant has turned it off, or **Authenticated SMTP** is off for the mailbox,
> sign-in fails. Send through another SMTP service in that case.

### Slack {#channel-slack}

#### Create the webhook {#slack-webhook}

1. Open [Slack API: Your apps](https://api.slack.com/apps) and press **Create New App**,
   **From scratch**. Name it `PipeCrate`, choose the workspace and press **Create App**.
2. Open **Incoming Webhooks** and switch **Activate Incoming Webhooks** on.
3. Press **Add New Webhook**, choose the channel and press **Allow**.
4. Copy the **Webhook URL** (`https://hooks.slack.com/services/…`) into PipeCrate.

> [!NOTE]
> Some workspaces need an administrator to approve new apps. The webhook decides the
> channel; **Channel name** in PipeCrate is only a reminder for you.

### Telegram {#channel-telegram}

#### Create the bot {#telegram-bot}

1. In Telegram, open **@BotFather** and send `/newbot`.
2. Give the bot a name, then a username that ends in `bot`, such as `shop_data_bot`.
3. BotFather replies with a token such as `123456789:AAH…`. Paste it as the **Bot token**.

#### Find the chat

1. **Private chat:** open the bot and press **Start**. **Group:** add the bot to the group
   and send `/start@your_bot_name` there.
2. In PipeCrate, press **Find chats**, then **Use** next to the chat.

> [!TIP]
> In groups, Telegram bots see only commands by default, so a plain message may not
> appear in **Find chats**. Send `/start@your_bot_name`.

## Secrets {#secrets}

| Variable | Used for |
|---|---|
| `PIPECRATE_ADMIN_PASSWORD` | Password of the first admin, used on first start only |
| `PIPECRATE_SECRET_KEY` | Encrypts stored source, destination and channel credentials |

> [!WARNING]
> Back up `PIPECRATE_SECRET_KEY`. If it changes or is lost, stored credentials cannot be
> decrypted and must be entered again.

## Users and roles {#users-and-roles}

An Admin opens **Users** and selects **Add user** to create an account. Copy the temporary
password shown after creation and share it securely. The user chooses a new password
at first sign-in.

| Access | Admin | Editor | Viewer |
| --- | --- | --- | --- |
| Manage users, notifications, sources and destinations | Yes | | |
| Create, edit and run connections and transformations | Yes | Yes | |
| Use SQL and notebooks | Yes | Yes | |
| Create and edit dashboards | Yes | Yes | |
| View dashboards | Yes | Yes | Yes |
| View run history | Yes | Yes | |

Editors can select existing sources and destinations and discover source tables in the
Connection editor. Users change their own password under **Account**. Changing a role or
resetting a password in **Users** signs the affected user out. Reset issues a new temporary
password. To step down as the last Admin, first promote another user.

## Forgot the password {#forgot-the-password}

```bash
docker compose -f deploy/compose.yaml --env-file deploy/.env \
  exec pipecrate pipecrate reset-password admin
```

This also signs the user out on every device.

## Troubleshooting {#troubleshooting}

| Message or symptom | What to do |
|---|---|
| *Could not connect* / *timed out* | Check the host and port. `localhost` means the PipeCrate container: see [Reaching servers from PipeCrate](#reaching-servers-from-pipecrate). Add the PipeCrate machine's IP to the server's firewall or allow list |
| *Wrong username or password* | Check the user, and that it may sign in to that database |
| *No tables visible* | The user lacks read permission on the schema, or the database name is wrong |
| *The … API is turned off in Google Cloud project …* | Open the link in the message, press **Enable**, wait a minute, and test again |
| *No GA4 property is shared with …* / *This GA4 property is not shared with …* | [Add the service account to the GA4 property](#ga4-share) as a Viewer |
| *Share the spreadsheet with …* | [Share the spreadsheet](#sheets-share) with the service account as Viewer |
| *Access denied to database …_staging* (MySQL) | Create the staging database and grant the user on it: see [MySQL / MariaDB](#destination-mysql) |
| Sign-in to Azure or Fabric fails after months | The client secret expired: [create a new one](#entra-app) and paste it into the destination |
| *data row N has no value in key column* | Fill in the key in that row of the sheet, or choose another key column |
| A successful run loads zero rows | An incremental run found no rows newer than its saved cursor, or the selected tab is empty |
| A menu item is missing | Check your role in [Users and roles](#users-and-roles) |
| The SQL page cannot find a loaded table | Check the table prefix and the destination's schema. The SQL page reads the built-in Lakehouse only |

## Security notes {#security-notes}

- Sessions use an HttpOnly, SameSite=Strict cookie. Only a hash of the session token is
  stored.
- Five failed sign-ins for one user from one address block that user from that address
  for up to 15 minutes. Twenty failures block the address for every user.
- Ports bind to `PIPECRATE_BIND` (default `127.0.0.1`). To reach the app from other
  machines, put it behind a reverse proxy with HTTPS and set
  `PIPECRATE_SECURE_COOKIES=true`.
- Notifications need outbound internet access: Slack (`hooks.slack.com`), Telegram
  (`api.telegram.org`), or your mail server. Slack webhook URLs and bot tokens are stored
  encrypted like passwords, and are masked in error messages.

## Limitations {#limitations}

- Admins can run connection tests and email checks. The platform reaches the host and
  port entered in the form.
- Platform destinations use the PostgreSQL admin role. Least-privilege loader roles come
  later.
- One timezone for the whole app. Notifications go to every channel; you cannot route a
  connection to one channel yet.
- Removing a table from a connection, or changing its prefix, leaves the old destination
  table in place. Drop it yourself if you no longer need it.
- Rows deleted in the source are not deleted in the destination, except with Replace or a
  full reload.
- Dashboards have no shared filters yet, and tiles move with arrows rather than by
  dragging.
- Transformations cannot depend on each other yet, and an "Update by key" transformation
  does not delete rows that left the query; use Replace for that.
- Notebook Python sessions share one container. Grant the Admin and Editor roles to people
  trusted with all notebooks. Results appear when a cell finishes.
- The app's own data needs the bundled PostgreSQL; no other metadata database is
  supported.
