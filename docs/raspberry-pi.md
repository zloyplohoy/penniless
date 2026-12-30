# Run Penniless on a Raspberry Pi

Do the steps from top to bottom. You type every command **on your Mac**. You never have to log in to the Pi.

At the end you have:

- Penniless on your Pi, always on, at your own address, such as `https://money.example.com`
- an encrypted backup on Google Drive every night

**In every command, replace `pi` with the user of your Pi, `raspberrypi.local` with its name, and `money.example.com`
with your own address.**

| Part | When you need it |
|---|---|
| [1. Prepare the Pi](#1-prepare-the-pi) | First time |
| [2. Prepare your address](#2-prepare-your-address) | First time |
| [3. Install Penniless](#3-install-penniless) | First time |
| [4. Turn on backups](#4-turn-on-backups) | First time |
| [5. Everyday use](#5-everyday-use) | Read it once |
| [6. Restore a backup](#6-restore-a-backup) | When something breaks |
| [7. When something goes wrong](#7-when-something-goes-wrong) | When you see an error |

---

## 1. Prepare the Pi

You need a Raspberry Pi 3 or newer, an SD card, and a password manager.

**1.1** On the Mac, open Terminal and look for your SSH key:

```sh
cat ~/.ssh/id_ed25519.pub
```

- You see a line that starts with `ssh-ed25519`: copy the whole line.
- You see `No such file`: run `ssh-keygen -t ed25519`, press Enter for each question, and run the command above again.

**1.2** Install [Raspberry Pi Imager](https://www.raspberrypi.com/software/) and open it. Put the SD card into the Mac.

**1.3** Choose your Pi model, then **Raspberry Pi OS Lite (64-bit)**, then your SD card. It must be the **64-bit** one.

**1.4** When Imager asks for settings, fill in:

| Setting | Value |
|---|---|
| Hostname | `raspberrypi` |
| Username | `pi` |
| Password | a new one. Save it in your password manager |
| Wi-Fi | your network and its password |
| SSH | on, with **public key**. Paste the line from step 1.1 |

**1.5** Write the card. This erases it. Then put it into the Pi and connect the power. Wait 5 minutes.

**1.6** Check the connection:

```sh
ssh pi@raspberrypi.local uname -m
```

Type `yes` if it asks about the fingerprint.

✅ It prints `aarch64`.

---

## 2. Prepare your address

You need a domain at GoDaddy that uses the nameservers of GoDaddy.

> **Penniless has no password yet.** Never open a port for it on your router, and never point the name to your public
> internet address. It must work only at home.

**2.1** Find the address of the Pi in your home network:

```sh
ssh pi@raspberrypi.local hostname -I
```

Use the first number, such as `192.168.1.50`.

**2.2** In your router, reserve this number for the Pi, so that it never changes. The setting is often called **DHCP
reservation** or **static lease**.

**2.3** At GoDaddy, open the DNS page of your domain and add a record:

| Type | Name | Value |
|---|---|---|
| A | `money` | the number from step 2.1 |

**2.4** Open [GoDaddy API keys](https://developer.godaddy.com/keys) and create a key for **Production**. Save the key
and its secret in your password manager. This key can change your domains, so show it to nobody.

**2.5** Go to the project folder, and get the newest version:

```sh
cd ~/Documents/penniless
git switch main && git pull
```

Run all the commands below in this folder.

**2.6** Save the user of your Pi and your address. The commands below use the address to find the Pi, and Penniless
opens at it:

```sh
just remote configure pi money.example.com
```

✅ It prints `Stored pi@money.example.com`. You do this once on each Mac. Run it again if the user or the address changes.

Then check the connection:

```sh
just remote check
```

Type `yes` if it asks about the fingerprint. The Pi has a new name now, so it can ask again.

✅ It prints `OK Connected to pi@money.example.com`.

**2.7** Give the key to the Pi:

```sh
just remote set-secret godaddy
```

1. If it asks for the password of `pi`, type the password from step 1.4. You do not see what you type.
2. At `godaddy:`, type the key, then a colon, then the secret, with no spaces: `KEY:SECRET`. Press Enter.

✅ It prints `Stored godaddy`. A yellow line about `encrypted media` is normal.

---

## 3. Install Penniless

**3.1** Install:

```sh
just remote install
```

At `BECOME password:`, type the password of the Pi from step 1.4. The first time can take 15 minutes.
`FAILED - RETRYING` is normal while it waits for the certificate.

✅ Near the end it prints `https://money.example.com works. The nightly backup is off, because a key or a secret is
missing.` That is correct for now.

**3.2** Open `https://money.example.com` on your phone, on your home Wi-Fi.

✅ You see Penniless, without a warning. It is empty, because the installation does not copy the data of your Mac.

---

## 4. Turn on backups

### Make the key

Only this key opens your backups. **If you lose it, nobody can open them, not even you.**

**4.1** Run:

```sh
just remote create-key
```

1. If it asks for a password, type the password of the Pi.
2. Press **Enter** to make a new key.
3. It shows a line that starts with `AGE-SECRET-KEY-1`. Copy the whole line into your password manager and save it.
4. Copy it again **from the password manager**, paste it here and press Enter. You do not see it.

✅ It prints `the next backups use this key`.

**4.2** Write the key on paper too, and keep the paper in a safe place. Do not keep the key in your Google account, because the backups are there.

### Prepare Google

A normal, free Google account is enough. Google sometimes changes the names of these menus.

**4.3** Open the [Google Cloud Console](https://console.cloud.google.com/) and sign in. Create a project with the name `penniless`, and select it.

**4.4** Open the [Google Drive API page](https://console.cloud.google.com/apis/library/drive.googleapis.com) and click **Enable**.

**4.5** Open [Google Auth Platform](https://console.cloud.google.com/auth/overview) and click **Get started**. Fill in:

- App name: `penniless`
- Your email address, both times that it asks
- Audience: **External**

**4.6** Open **Data access**, then **Add or remove scopes**. Paste this line into the box for manual scopes, add it and save:

```text
https://www.googleapis.com/auth/drive.file
```

With it, Penniless sees only its own files, not the rest of your Drive.

**4.7** Open **Audience** and click **Publish app**. Do not skip this. Without it, the backups stop after 7 days.

**4.8** Open **Clients**, then **Create client**. Choose the type **TVs and Limited Input devices**. No other type works.

**4.9** Save the **client ID** and the **client secret** in your password manager.

### Connect the Pi to Google

**4.10** Run:

```sh
just remote google-login
```

1. Paste the client ID and press Enter.
2. Paste the client secret and press Enter. You do not see it.
3. It shows an address and a code. Open the address in your browser and type the code.
4. Choose your account and allow access. If Google warns that the app is not verified, that is your own app from step 4.5. Continue.

✅ After some seconds, it prints `Stored google`.

### Get an email when backups stop

**4.11** Create a free account on [healthchecks.io](https://healthchecks.io). Add a check with **Period: 1 day** and **Grace time: 12 hours**. Copy its ping address, which starts with `https://hc-ping.com/`.

**4.12** Run the command, paste the address and press Enter:

```sh
just remote set-secret alert
```

✅ It prints `Stored alert`.

### Turn it on

**4.13** Install again. It now finds the key and the secrets:

```sh
just remote install
```

✅ It prints `The nightly backup is on.` It has also made your first backup, so the check on healthchecks.io is now green.

**4.14** Make one more backup yourself, and list them:

```sh
just remote backup
just remote backups
```

✅ You see two times, such as `2026-12-20T185456Z`. The times are in UTC, not in your time zone.

**4.15** Check that you can restore. Do this now, while nothing is broken:

```sh
just remote restore
```

Paste the key from your password manager.

✅ It prints `restored the backup`. Now you know that your key works.

---

## 5. Everyday use

| I want to | Command |
|---|---|
| Update Penniless | `git switch main && git pull`, then `just remote deploy` |
| Update everything on the Pi, also Caddy and the backup jobs | `git switch main && git pull`, then `just remote install` |
| Check the connection to the Pi | `just remote check` |
| Back up now | `just remote backup` |
| List the backups | `just remote backups` |
| Read the log | `just remote logs` |
| See all commands | `just remote` |

An update makes a backup first. If that backup fails, the update stops and nothing changes. An update does not change
the data on the Pi.

`just remote deploy` updates only the app. Use `just remote install` when a file in `deploy/` changed, other than
`deploy/deploy.yml` and `deploy/units/penniless-web.service`. It deploys the app too, so it is always a safe choice.

**New files from your bank:** open your address and choose **Add an export**. It adds an export only to a registered
account, and the Pi has no command yet that registers one. To delete a wrong export, choose **Exports**.

**Every 3 months,** do step 4.15 again.

---

## 6. Restore a backup

### The Pi works, but the data is wrong

**6.1** List the backups, and choose one:

```sh
just remote backups
```

**6.2** Restore it, and paste your key when it asks:

```sh
just remote restore 2026-12-20T185456Z
```

Without a time at the end, it takes the newest backup.

✅ It prints `restored the backup`. It does not delete the data that you had. That data is in the `.bak` file that it names.

### The Pi or its SD card is broken

**6.3** Prepare a new SD card with part 1. If SSH says `REMOTE HOST IDENTIFICATION HAS CHANGED`, run `ssh-keygen -R raspberrypi.local` and
`ssh-keygen -R money.example.com`, and try again.

**6.4** Do steps 2.5 and 2.7, and then step 3.1.

**6.5** Do step 4.1, but **paste your old key** instead of pressing Enter.

**6.6** Do step 4.10 with the **same** client ID and secret as before. With a new client, Penniless cannot see the old
backups.

**6.7** Restore the newest backup:

```sh
just remote restore
```

**6.8** Do steps 4.12 and 4.13.

### Someone stole the Pi

They can read the data on it, so do this at once:

1. Remove the access of `penniless` on [your Google connections page](https://myaccount.google.com/connections).
2. Delete the key on [GoDaddy API keys](https://developer.godaddy.com/keys).

They cannot open your backups, because your private key is not on the Pi.

---

## 7. When something goes wrong

Read the log first. The reason is usually in the last lines:

```sh
just remote logs web
just remote logs backup
just remote logs caddy
```

| You see | Do this |
|---|---|
| `Could not resolve hostname` or `No route to host` | Check that the Pi has power and is on the same network. If `ssh pi@raspberrypi.local` works, the problem is your address: see the last row |
| `Permission denied (publickey)` | The SSH key is wrong. Do part 1 again |
| `Incorrect sudo password` or `Missing sudo password` | Type the password of the Pi from step 1.4, not the one of your Mac |
| `invalid_grant` | Google ended the access. Check that step 4.7 is done, then do step 4.10 |
| `invalid_client` | The client ID or secret is wrong, or the type is not **TVs and Limited Input devices**. Do steps 4.8 to 4.10 |
| `No user` or `No host` | Do step 2.6 |
| `No SSH connection` | Find the rest of that line in this table |
| `First use: just remote set-secret` | Do step 2.7 |
| `First use: just remote install` | Do step 3.1 |
| `there is no Google login` | Do step 4.10 |
| `cannot read the public key` | Do step 4.1 |
| `No matching keys found` | It is the wrong private key for this backup. Nothing changed. Try the one on paper |
| `the code expired` | You took too long. Do step 4.10 again |
| `the schema version of the backup must be` | The backup is from a newer Penniless. Update first, then restore |
| An email from healthchecks.io | There was no backup for 36 hours. Read the `backup` log |
| The wait in step 3.1 ends with `failed=1` | Read the `caddy` log. An error `403` or `401` from GoDaddy means that the key is wrong or not allowed |
| The phone, the installation or a `just remote` command cannot find `money.example.com` | Check step 2.3 and wait an hour. Some routers block names that point to a home address. The setting is called **DNS rebind protection**: add your domain as an exception |
