# Commands for the Raspberry Pi. They read its user and host from deploy/.env, which configure writes
set dotenv-load

# Ansible starts a library that warns about its own old code
export PYTHONWARNINGS := 'ignore'

remote_user := env('PENNILESS_REMOTE_USER', '')
remote_host := env('PENNILESS_REMOTE_HOST', '')
ssh_address := remote_user + '@' + remote_host
go := 'uv run --quiet --no-project --with go-bin==1.27.5 go'
penniless := '/opt/penniless/bin/penniless'
database := 'PENNILESS_DATABASE=/var/lib/penniless/penniless.sqlite'
secrets := '/etc/credstore.encrypted'

_default:
    @just --list remote --unsorted

# Save the user and the host of the Pi, such as pi money.example.com. The host is also the domain of the app
[arg('user', pattern='[\w.-]+')]
[arg('host', pattern='[\w.-]+')]
configure user host:
    @printf 'PENNILESS_REMOTE_USER=%s\nPENNILESS_REMOTE_HOST=%s\n' {{quote(user)}} {{quote(host)}} > .env
    @echo {{quote('Stored ' + user + '@' + host)}}

# Check the saved user and host, and the SSH connection. It changes nothing on the Pi
[no-exit-message]
check:
    #!/bin/sh
    if [ -t 1 ]; then red={{quote(RED)}} green={{quote(GREEN)}} normal={{quote(NORMAL)}}; fi
    fail() { echo "${red}FAIL${normal} $1"; exit 1; }
    [ -n {{quote(remote_user)}} ] || fail 'No user: just remote configure pi money.example.com'
    [ -n {{quote(remote_host)}} ] || fail 'No host: just remote configure pi money.example.com'
    address={{quote(ssh_address)}}
    error=$(ssh -o ConnectTimeout=10 "$address" true 2>&1) ||
        fail "No SSH connection to $address: $(printf %s "$error" | tr -d '\r' | tail -n 1)"
    echo "${green}OK${normal} Connected to $address"

# Install the app, or update it, and serve it with HTTPS. It needs the secret godaddy
install: _configured _build
    uv run --quiet --group deploy ansible-playbook --ask-become-pass --inventory {{quote(ssh_address + ',')}} --extra-vars {{quote('domain=' + remote_host)}} install.yml

# Make the private key that opens the backups
create-key: (_ssh 'sudo -u penniless env ' + database + ' ' + penniless + ' backup key')

# Log in to Google Drive for the backups
google-login: (_store 'google' 'runuser -u penniless -- ' + penniless + ' backup login')

# Set a secret: alert (the address of healthchecks.io) or godaddy (KEY:SECRET)
[arg('name', pattern='alert|godaddy')]
set-secret name: (_store name 'systemd-ask-password ' + name + ':')

# Back up now
backup: (_backup 'create')

# List the backups. The times are UTC
backups: (_backup 'list')

# Replace the database with the newest backup, or with the one that you name
restore timestamp='': (_backup 'restore ' + timestamp)

# Show the last messages of a service
[arg('service', pattern='web|backup|caddy')]
logs service='web': (_ssh 'sudo journalctl --no-pager --lines 50 --unit penniless-' + service)

[no-exit-message]
_configured:
    @[ -n {{quote(remote_user)}} ] && [ -n {{quote(remote_host)}} ] || { echo 'First use: just remote configure pi money.example.com' >&2; exit 1; }

_ssh command: _configured
    @ssh -t {{quote(ssh_address)}} {{quote(command)}}

# Ask for a secret on the Pi, and let systemd encrypt it there. An empty answer changes nothing
_store name ask: (_ssh 'sudo bash -c ' + quote('mkdir -p -m 700 ' + secrets + ' && s=$(' + ask + ') && [ -n "$s" ] && printf %s "$s" | systemd-creds encrypt --name=' + name + ' - ' + secrets + '/' + name + ' && echo Stored ' + name))

# Run a backup command with the Google login, which only systemd can decrypt
_backup command: (_ssh 'sudo systemd-run --quiet --pty --wait --collect --uid=penniless --setenv=' + database + ' --property=LoadCredentialEncrypted=google:' + secrets + '/google ' + penniless + ' backup ' + command)

# Build the package and Caddy, and list the locked versions of the packages that the app needs
_build:
    just css
    uv build --quiet --wheel --clear --out-dir build/app ..
    uv export --quiet --locked --no-dev --no-emit-project --output-file build/app/requirements.txt
    cd caddy && CGO_ENABLED=0 GOOS=linux GOARCH=arm64 {{go}} build -o ../build/caddy .
