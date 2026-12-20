# Run Penniless on a Raspberry Pi

Do the steps from top to bottom. You type every command **on your Mac**. You never have to log in to the Pi.

At the end you have:

- Penniless on your Pi, always on
- an encrypted backup on Google Drive every night
- your own address, such as `https://money.example.com`, that works only at home

**In every command, replace `pi@raspberrypi.local` with the user and the name of your Pi.**

| Part | You need it |
|---|---|
| [1. Prepare the Pi](#1-prepare-the-pi) | Yes |
| [2. Install Penniless](#2-install-penniless) | Yes |
| [3. Turn on backups](#3-turn-on-backups) | Yes |
| [4. Use your own address](#4-use-your-own-address) | Only if you want to open it from other devices |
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

## 2. Install Penniless

**2.1** Go to the project folder, and get the newest version:

```sh
cd ~/Documents/penniless
git switch main && git pull
```

Run all the commands below in this folder.

**2.2** Close Penniless on the Mac, if it is open. The next step copies your data from the Mac to the Pi.

**2.3** Install:

```sh
just remote install pi@raspberrypi.local
```

At `BECOME password:`, type the password of the Pi from step 1.4. You do not see what you type. The first time takes some minutes.

✅ Near the end it prints `The web app works. The nightly backup is off, because a key or a secret is missing.` That is correct for now.

**2.4** Look at it:

```sh
just remote tunnel pi@raspberrypi.local
```

Open <http://localhost:8000> in your browser.

✅ You see your transactions. Go back to Terminal and press **Ctrl+C**.

**2.5** From now on, the data on the Pi is the real data. Rename the old file on the Mac, so that you do not use it by mistake:

```sh
mv data/penniless.sqlite data/old-from-mac.sqlite
```

Keep that file until part 3 is done.

---

## 3. Turn on backups

### Make the key

Only this key opens your backups. **If you lose it, nobody can open them, not even you.**

**3.1** Run:

```sh
just remote create-key pi@raspberrypi.local
```

1. If it asks for a password, type the password of the Pi.
2. Press **Enter** to make a new key.
3. It shows a line that starts with `AGE-SECRET-KEY-1`. Copy the whole line into your password manager and save it.
4. Copy it again **from the password manager**, paste it here and press Enter. You do not see it.

✅ It prints `the next backups use this key`.

**3.2** Write the key on paper too, and keep the paper in a safe place. Do not keep the key in your Google account, because the backups are there.

### Prepare Google

A normal, free Google account is enough. Google sometimes changes the names of these menus.

**3.3** Open the [Google Cloud Console](https://console.cloud.google.com/) and sign in. Create a project with the name `penniless`, and select it.

**3.4** Open the [Google Drive API page](https://console.cloud.google.com/apis/library/drive.googleapis.com) and click **Enable**.

**3.5** Open [Google Auth Platform](https://console.cloud.google.com/auth/overview) and click **Get started**. Fill in:

- App name: `penniless`
- Your email address, both times that it asks
- Audience: **External**

**3.6** Open **Data access**, then **Add or remove scopes**. Paste this line into the box for manual scopes, add it and save:

```text
https://www.googleapis.com/auth/drive.file
```

With it, Penniless sees only its own files, not the rest of your Drive.

**3.7** Open **Audience** and click **Publish app**. Do not skip this. Without it, the backups stop after 7 days.

**3.8** Open **Clients**, then **Create client**. Choose the type **TVs and Limited Input devices**. No other type works.

**3.9** Save the **client ID** and the **client secret** in your password manager.

### Connect the Pi to Google

**3.10** Run:

```sh
just remote google-login pi@raspberrypi.local
```

1. Paste the client ID and press Enter.
2. Paste the client secret and press Enter. You do not see it.
3. It shows an address and a code. Open the address in your browser and type the code.
4. Choose your account and allow access. If Google warns that the app is not verified, that is your own app from step 3.5. Continue.

✅ After some seconds, it prints `Stored google`. A yellow line about `encrypted media` is normal.

### Get an email when backups stop

**3.11** Create a free account on [healthchecks.io](https://healthchecks.io). Add a check with **Period: 1 day** and **Grace time: 12 hours**. Copy its ping address, which starts with `https://hc-ping.com/`.

**3.12** Run the command, paste the address and press Enter:

```sh
just remote set-secret pi@raspberrypi.local alert
```

✅ It prints `Stored alert`.

### Turn it on

**3.13** Install again. It now finds the key and the secrets:

```sh
just remote install pi@raspberrypi.local
```

✅ It prints `The nightly backup is on.` It has also made your first backup, so the check on healthchecks.io is now green.

**3.14** Make one more backup yourself, and list them:

```sh
just remote backup pi@raspberrypi.local
just remote backups pi@raspberrypi.local
```

✅ You see two times, such as `2026-12-20T185456Z`. The times are in UTC, not in your time zone.

**3.15** Check that you can restore. Do this now, while nothing is broken:

```sh
just remote restore pi@raspberrypi.local
```

Paste the key from your password manager.

✅ It prints `restored the backup`. Now you know that your key works.

---

## 4. Use your own address

You need a domain at GoDaddy that uses the nameservers of GoDaddy. In this part, replace `money.example.com` with your own name.

> **Penniless has no password yet.** Never open a port for it on your router, and never point the name to your public internet address.

**4.1** Find the address of the Pi in your home network:

```sh
ssh pi@raspberrypi.local hostname -I
```

Use the first number, such as `192.168.1.50`.

**4.2** In your router, reserve this address for the Pi, so that it never changes. The setting is often called **DHCP reservation** or **static lease**.

**4.3** At GoDaddy, open the DNS page of your domain and add a record:

| Type | Name | Value |
|---|---|---|
| A | `money` | the number from step 4.1 |

**4.4** Open [GoDaddy API keys](https://developer.godaddy.com/keys) and create a key for **Production**. Save the key and its secret in your password manager. This key can change your domains, so show it to nobody.

**4.5** Run the command below. Type the key, then a colon, then the secret, with no spaces: `KEY:SECRET`. Press Enter.

```sh
just remote set-secret pi@raspberrypi.local godaddy
```

✅ It prints `Stored godaddy`.

**4.6** Run:

```sh
just remote install-https pi@raspberrypi.local money.example.com
```

The first time takes some minutes. `FAILED - RETRYING` is normal while it waits for the certificate, for up to 10 minutes.

✅ The last line has `failed=0`.

**4.7** Open `https://money.example.com` on your phone, on your home Wi-Fi.

✅ You see your transactions, without a warning.

---

## 5. Everyday use

| I want to | Command |
|---|---|
| Add a file from my bank | `just remote add-export pi@raspberrypi.local ACCOUNT FILE` |
| See my accounts | `just remote penniless pi@raspberrypi.local account list` |
| Run any other Penniless command | `just remote penniless pi@raspberrypi.local ...` |
| Update Penniless | `git switch main && git pull`, then `just remote install pi@raspberrypi.local` |
| Back up now | `just remote backup pi@raspberrypi.local` |
| List the backups | `just remote backups pi@raspberrypi.local` |
| See if everything runs | `just remote status pi@raspberrypi.local` |
| See all commands | `just --list remote` |

If a file name has spaces, put it in quotes:

```sh
just remote add-export pi@raspberrypi.local seb-debit "$HOME/Downloads/kontoutdrag 20261220.csv"
```

An update makes a backup first. If that backup fails, the update stops and nothing changes.

**Every 3 months,** do step 3.15 again.

---

## 6. Restore a backup

### The Pi works, but the data is wrong

**6.1** List the backups, and choose one:

```sh
just remote backups pi@raspberrypi.local
```

**6.2** Restore it, and paste your key when it asks:

```sh
just remote restore pi@raspberrypi.local 2026-12-20T185456Z
```

Without a time at the end, it takes the newest backup.

✅ It prints `restored the backup`. It does not delete the data that you had. That data is in the `.bak` file that it names.

### The Pi or its SD card is broken

**6.3** Prepare a new SD card with part 1. If SSH says `REMOTE HOST IDENTIFICATION HAS CHANGED`, run `ssh-keygen -R raspberrypi.local` and try again.

**6.4** Do steps 2.1 and 2.3.

**6.5** Do step 3.1, but **paste your old key** instead of pressing Enter.

**6.6** Do step 3.10 with the **same** client ID and secret as before. With a new client, Penniless cannot see the old backups.

**6.7** Restore the newest backup:

```sh
just remote restore pi@raspberrypi.local
```

**6.8** Do steps 3.12 and 3.13, and then steps 4.5 and 4.6 if you use your own address.

### Someone stole the Pi

They can read the data on it, so do this at once:

1. Remove the access of `penniless` on [your Google connections page](https://myaccount.google.com/connections).
2. Delete the key on [GoDaddy API keys](https://developer.godaddy.com/keys).

They cannot open your backups, because your private key is not on the Pi.

---

## 7. When something goes wrong

Read the log first. The reason is usually in the last lines:

```sh
just remote logs pi@raspberrypi.local web
just remote logs pi@raspberrypi.local backup
just remote logs pi@raspberrypi.local caddy
```

| You see | Do this |
|---|---|
| `Could not resolve hostname` or `No route to host` | Check that the Pi has power and is on the same network. Or use its number in place of the name, such as `pi@192.168.1.50` |
| `Permission denied (publickey)` | The SSH key is wrong. Do part 1 again |
| `Incorrect sudo password` or `Missing sudo password` | Type the password of the Pi from step 1.4, not the one of your Mac |
| `invalid_grant` | Google ended the access. Check that step 3.7 is done, then do step 3.10 |
| `invalid_client` | The client ID or secret is wrong, or the type is not **TVs and Limited Input devices**. Do steps 3.8 to 3.10 |
| `there is no Google login` | Do step 3.10 |
| `cannot read the public key` | Do step 3.1 |
| `No matching keys found` | It is the wrong private key for this backup. Nothing changed. Try the one on paper |
| `the code expired` | You took too long. Do step 3.10 again |
| `the schema version of the backup must be` | The backup is from a newer Penniless. Update first, then restore |
| An email from healthchecks.io | There was no backup for 36 hours. Read the `backup` log |
| The wait in step 4.6 ends with `failed=1` | Read the `caddy` log. An error `403` or `401` from GoDaddy means that the key is wrong or not allowed |
| The phone cannot find `money.example.com` | Check step 4.3 and wait an hour. Some routers block names that point to a home address. The setting is called **DNS rebind protection**: add your domain as an exception |
