# Commands for the Raspberry Pi. Each one starts with its address, such as pi@raspberrypi.local

# Ansible starts a library that warns about its own old code
export PYTHONWARNINGS := 'ignore'

go := 'uv run --quiet --no-project --with go-bin==1.27.5 go'
penniless := '/opt/penniless/bin/penniless'
database := 'PENNILESS_DATABASE=/var/lib/penniless/penniless.sqlite'
secrets := '/etc/credstore.encrypted'

_default:
    @just --list remote --unsorted

# Install the app, or update it, and serve it with HTTPS on a domain. It needs the secret godaddy
install host domain: _build
    uv run --quiet --group deploy ansible-playbook --ask-become-pass --inventory {{quote(host + ',')}} --extra-vars {{quote('domain=' + domain)}} install.yml

# Make the private key that opens the backups
create-key host: (_ssh host 'sudo -u penniless env ' + database + ' ' + penniless + ' backup key')

# Log in to Google Drive for the backups
google-login host: (_store host 'google' 'runuser -u penniless -- ' + penniless + ' backup login')

# Set a secret: alert (the address of healthchecks.io) or godaddy (KEY:SECRET)
[arg('name', pattern='alert|godaddy')]
set-secret host name: (_store host name 'systemd-ask-password ' + name + ':')

# Back up now
backup host: (_backup host 'create')

# List the backups. The times are UTC
backups host: (_backup host 'list')

# Replace the database with the newest backup, or with the one that you name
restore host timestamp='': (_backup host 'restore ' + timestamp)

# Show the last messages of a service
[arg('service', pattern='web|backup|caddy')]
logs host service='web': (_ssh host 'sudo journalctl --no-pager --lines 50 --unit penniless-' + service)

_ssh host command:
    @ssh -t {{quote(host)}} {{quote(command)}}

# Ask for a secret on the Pi, and let systemd encrypt it there. An empty answer changes nothing
_store host name ask: (_ssh host 'sudo bash -c ' + quote('mkdir -p -m 700 ' + secrets + ' && s=$(' + ask + ') && [ -n "$s" ] && printf %s "$s" | systemd-creds encrypt --name=' + name + ' - ' + secrets + '/' + name + ' && echo Stored ' + name))

# Run a backup command with the Google login, which only systemd can decrypt
_backup host command: (_ssh host 'sudo systemd-run --quiet --pty --wait --collect --uid=penniless --setenv=' + database + ' --property=LoadCredentialEncrypted=google:' + secrets + '/google ' + penniless + ' backup ' + command)

# Build the package and Caddy, and list the locked versions of the packages that the app needs
_build:
    just css
    uv build --quiet --wheel --clear --out-dir build/app ..
    uv export --quiet --locked --no-dev --no-emit-project --output-file build/app/requirements.txt
    cd caddy && CGO_ENABLED=0 GOOS=linux GOARCH=arm64 {{go}} build -o ../build/caddy .
