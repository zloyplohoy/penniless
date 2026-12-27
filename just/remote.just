set working-directory := '../deploy'

import '_module.just'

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

# Save the user and the address of the remote host. The address is also the domain of the app
[arg('host', pattern='[\w.-]+')]
[arg('user', pattern='[\w.-]+')]
configure user host:
    @others=$(grep -sv '^PENNILESS_REMOTE_' ../.env); { [ -z "$others" ] || printf '%s\n' "$others"; printf 'PENNILESS_REMOTE_USER=%s\nPENNILESS_REMOTE_HOST=%s\n' {{ quote(user) }} {{ quote(host) }}; } > ../.env
    @echo {{ quote('Stored ' + user + '@' + host) }}

# Check the saved user and address, and the SSH connection. It changes nothing on the remote host
[no-exit-message]
check:
    @[ -n {{ quote(remote_user) }} ] || just remote _fail 'No user: just remote configure USER HOST'
    @[ -n {{ quote(remote_host) }} ] || just remote _fail 'No host: just remote configure USER HOST'
    @error=$(ssh -o ConnectTimeout=10 {{ quote(ssh_address) }} true 2>&1) || just remote _fail {{ quote('No SSH connection to ' + ssh_address + ': ') }}"$(printf %s "$error" | tr -d '\r' | tail -n 1)"
    @just remote _ok {{ quote('Connected to ' + ssh_address) }}

# Prepare the remote host, deploy the app, serve it with HTTPS, and turn on the backups. It needs the secret godaddy
install: check _build-app _build-caddy (_playbook 'install.yml')

# Update only the app. The remote host must be installed
deploy: check _build-app (_playbook 'deploy.yml')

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

_ssh command: check
    @ssh -t {{ quote(ssh_address) }} {{ quote(command) }}

# Ask for a secret on the remote host, and let systemd encrypt it there. An empty answer changes nothing
_store name ask: (_ssh 'sudo bash -c ' + quote('mkdir -p -m 700 ' + secrets + ' && s=$(' + ask + ') && [ -n "$s" ] && printf %s "$s" | systemd-creds encrypt --name=' + name + ' - ' + secrets + '/' + name + ' && echo Stored ' + name))

# Run a backup command with the Google login, which only systemd can decrypt
_backup command: (_ssh 'sudo systemd-run --quiet --pty --wait --collect --uid=penniless --setenv=' + database + ' --property=LoadCredentialEncrypted=google:' + secrets + '/google ' + penniless + ' backup ' + command)

_playbook file:
    uv run --quiet --group deploy ansible-playbook --ask-become-pass --inventory {{ quote(ssh_address + ',') }} --extra-vars {{ quote('domain=' + remote_host) }} {{ quote(file) }}

# Build the package, and list the locked versions of the packages that the app needs
_build-app:
    just css
    uv build --quiet --wheel --clear --out-dir build/app ..
    uv export --quiet --locked --no-dev --no-emit-project --output-file build/app/requirements.txt

# Build Caddy with the GoDaddy module
_build-caddy:
    cd caddy && CGO_ENABLED=0 GOOS=linux GOARCH=arm64 {{ go }} build -o ../build/caddy .
