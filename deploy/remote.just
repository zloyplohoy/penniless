# Commands for the Raspberry Pi. Each one starts with its address, such as pi@raspberrypi.local

# Ansible starts a library that warns about its own old code
export PYTHONWARNINGS := 'ignore'

playbook := 'uv run --quiet --group deploy ansible-playbook --ask-become-pass --inventory'
go := 'uv run --quiet --no-project --with go-bin==1.27.5 go'
penniless := '/opt/penniless/bin/penniless'
database := 'PENNILESS_DATABASE=/var/lib/penniless/penniless.sqlite'
secrets := '/etc/credstore.encrypted'

_default:
    @just --list remote --unsorted

# Install the app, or update it
install host: _build
    {{playbook}} {{quote(host + ',')}} install.yml

# Serve the app with HTTPS on a domain. It needs the secret godaddy
install-https host domain:
    cd caddy && CGO_ENABLED=0 GOOS=linux GOARCH=arm64 {{go}} build -o ../build/caddy .
    {{playbook}} {{quote(host + ',')}} --extra-vars {{quote('domain=' + domain)}} install-https.yml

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

# Add a file from a bank. The account must exist
[no-cd]
add-export host account file:
    PENNILESS_FOLDER="$PWD" PENNILESS_ACCOUNT={{quote(account)}} PENNILESS_EXPORT={{quote(file)}} \
        {{playbook}} {{quote(host + ',')}} {{quote(source_directory() / 'add-export.yml')}}

# Run any command of the app, such as: transaction list
[positional-arguments]
penniless host *command:
    @host=$1; shift; ssh -t "$host" "sudo -u penniless env {{database}} {{penniless}} $(printf '%q ' "$@")"

# Show the web app on http://localhost:8000 of this computer, until Ctrl+C
tunnel host:
    ssh -N -L 8000:127.0.0.1:8000 {{quote(host)}}

# Show the services and the time of the next backup
status host: (_ssh host "systemctl --no-pager list-units --all 'penniless-*'; systemctl --no-pager list-timers penniless-backup.timer")

# Show the last messages of a service
[arg('service', pattern='web|backup|caddy')]
logs host service='web': (_ssh host 'sudo journalctl --no-pager --lines 50 --unit penniless-' + service)

_ssh host command:
    @ssh -t {{quote(host)}} {{quote(command)}}

# Ask for a secret on the Pi, and let systemd encrypt it there. An empty answer changes nothing
_store host name ask: (_ssh host 'sudo bash -c ' + quote('s=$(' + ask + ') && [ -n "$s" ] && printf %s "$s" | systemd-creds encrypt --name=' + name + ' - ' + secrets + '/' + name + ' && echo Stored ' + name))

# Run a backup command with the Google login, which only systemd can decrypt
_backup host command: (_ssh host 'sudo systemd-run --quiet --pty --wait --collect --uid=penniless --setenv=' + database + ' --property=LoadCredentialEncrypted=google:' + secrets + '/google ' + penniless + ' backup ' + command)

# Build the package, and list the locked versions of the packages that it needs
_build:
    just css
    uv build --quiet --wheel --clear --out-dir build/app ..
    uv export --quiet --locked --no-dev --no-emit-project --output-file build/app/requirements.txt
