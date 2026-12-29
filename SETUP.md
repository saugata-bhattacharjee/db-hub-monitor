# Set up the real data collection

About 45 minutes, once. Every day without the collector is a day of data that cannot be recovered, so do steps 1 to 4 first.

## 1. Put the project on GitHub (5 min)

1. In VS Code: **File > Open Folder** and choose `db-hub-monitor`.
2. Open the Source Control panel, choose **Publish to GitHub**, name it `db-hub-monitor` and pick **public**.

Public is recommended: the server and the hosted app can then read it without extra logins. The data is open anyway and your keys are never part of it.

## 2. Get the DB key (10 min)

1. Register at [developers.deutschebahn.com](https://developers.deutschebahn.com) and create an application. Copy the **Client ID** and the **API key** right away, the key is shown only once.
2. In the catalogue, search for **Timetables**, open the API and subscribe your application to the free plan (**Abonnieren**).

Keep both values to yourself. Do not put them in a chat, in the code or on GitHub.

## 3. Start the Azure server (15 min)

1. Claim **Azure for Students** through your [GitHub Student Pack](https://education.github.com/pack).
2. Open [shell.azure.com](https://shell.azure.com) and choose **Bash**. If it asks about storage, choose "No storage account required".
3. Paste this:

```bash
git clone https://github.com/saugata-bhattacharjee/db-hub-monitor
cd db-hub-monitor && bash azure/setup.sh
```

The script asks for your two DB values, tests them before it creates anything, looks for a region that offers a small server, installs the collector and tells you which line to paste into GitHub. If it stops, run it again. It continues where it was and deletes nothing.

4. Set a spending alert: Azure portal, search **Budgets**, add one with **20 USD per month** and your email address. The server size is on Azure's free list for new customers, but the public IP address and other extras can use up some credit.

## 4. Check it (2 min, after 10 minutes and again the next day)

```bash
bash azure/manage.sh status
```

It should say **HEALTHY**. The next morning, `data/live/raw` on GitHub has its first files. The first day is always incomplete.

Optional: create a free check at [healthchecks.io](https://healthchecks.io) to get an email when collecting stops, and add its address as `HEALTHCHECK_URL=` to `collector/.env` on the server.

## 5. Put the app online (5 min)

1. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub and choose **Create app**.
2. Pick the repository, branch `main`, file `app.py`, and Python 3.12.

The app updates itself after each nightly build. On the free plan it falls asleep when nobody uses it, so open it ten minutes before you present.

## 6. Before the deadline (15 February)

| When | What |
|---|---|
| Around 8 February | Freeze: note the last day of data. All figures in the slides come from this version |
| Same day | `git pull`, start the app on your laptop and check that it runs **without internet** as a backup |
| After presenting | `bash azure/manage.sh stop` to pause, or `delete` to remove the server |

## If something goes wrong

| Problem | What to do |
|---|---|
| "Key rejected" | The application is not subscribed to Timetables yet, or the key was copied incompletely |
| "No region offered a small server" | Read the message above it. If your subscription has no quota, use a small Ubuntu server elsewhere (Hetzner or IONOS, a few euros a month). On that server: clone the repository to `~/hub`, create `collector/.env`, run `bash azure/on_server.sh YOUR-NAME/db-hub-monitor`, then add the key from `~/.ssh/id_ed25519.pub` to GitHub |
| Status says "STOPPED?" | `bash azure/manage.sh logs`, then `bash azure/manage.sh update` to restart |
| The nightly build is red on GitHub | Open it and read the line starting with FAIL. The app keeps showing the last good version |
