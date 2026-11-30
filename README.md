# System Updates with Ansible

A standalone `system_update` role for Red Hat-compatible systems using DNF 4.
This repository is a role directory, like `users_mgmt` and `install_package`.
Including `system_update` alone makes no changes:
`system_update_enabled` defaults to `false`.

The control node requires Ansible. Target servers require Python, the Python
DNF libraries, `become` privileges, and `/usr/bin/needs-restarting`
(usually provided by `dnf-utils`). The utility is checked **before updating**.
YUM and DNF 5 are not currently supported.

## Usage

Repository structure:

```text
system_update/
├── ansible.cfg
├── defaults/main.yml
├── library/system_update_listeners.py
├── tasks/
│   ├── main.yml
│   ├── preflight.yml
│   ├── listeners_before.yml
│   ├── listeners_after.yml
│   └── update.yml
├── meta/main.yml
├── update_system.yml
├── inventory.example.ini
├── examples/all-hosts/
│   ├── update_system.yml
│   ├── inventory.yml
│   └── group_vars/all.yml
└── tests/
    ├── inventory.yml
    ├── syntax.yml
    ├── disabled.yml
    ├── result.yml
    ├── test_preflight.py
    ├── test_listeners.py
    └── test_listener_tasks.py
```

Run commands from the repository root. `ansible.cfg` sets `roles_path = ..`
so Ansible can find the current directory as the `system_update` role.
To use the role in another project, install it under `roles/system_update`
or add the role's parent directory to that project's `roles_path`.

Create an inventory based on `inventory.example.ini`, listing your actual
servers in the `system_update` group, then run:

```sh
ansible-playbook -i inventory.ini update_system.yml --check --diff
ansible-playbook -i inventory.ini update_system.yml
```

Example using a YAML inventory and shared settings in `group_vars/all.yml`:

```sh
ansible-playbook -i examples/all-hosts/inventory.yml \
  examples/all-hosts/update_system.yml --check --diff
```

Replace the example hostnames before running. This example enables
security-only updates and excludes kernel and PostgreSQL packages.

The playbook explicitly enables the role. By default, it updates all installed
packages, refreshes the metadata cache, and processes servers one at a time
(`serial: 1`). An error stops further execution, including subsequent batches;
changes already made are not rolled back automatically.

Apply only security updates, excluding kernel and PostgreSQL packages:

```sh
ansible-playbook -i inventory.ini update_system.yml \
  -e '{"system_update_security_only": true, "system_update_exclude": ["kernel*", "postgresql*"]}'
```

Security updates are identified using repository metadata. Without security
advisories, this mode does not guarantee that all security fixes are installed.
Exclusions are passed to DNF; dependency conflicts may block the update.

Process servers in batches of two and allow reboots:

```sh
ansible-playbook -i inventory.ini update_system.yml \
  -e '{"system_update_serial": 2, "system_update_reboot": true}'
```

## Usage Examples

### Prepare an inventory and connect over SSH

Save the following as `inventory.ini`, replacing the hostnames and SSH user:

```ini
[system_update]
app01.example.com
app02.example.com
db01.example.com

[system_update:vars]
ansible_user=automation
```

Preview the update using an SSH key. `--ask-become-pass` prompts for the sudo
password; omit it if the account has passwordless sudo:

```sh
ansible-playbook -i inventory.ini update_system.yml \
  --private-key ~/.ssh/id_ed25519 --ask-become-pass --check --diff
```

Remove `--check --diff` to apply the update. Check mode still runs the disk
and repository checks described below.

### Update a single server first

Preview and then apply updates to one host before running against the rest
of the inventory. Automatic reboots remain disabled by default:

```sh
ansible-playbook -i inventory.ini update_system.yml --limit app01.example.com --check --diff
ansible-playbook -i inventory.ini update_system.yml --limit app01.example.com
```

### Keep maintenance settings in a variables file

Save the following as `maintenance.yml`. This example applies security updates,
preserves kernel and PostgreSQL packages, requires additional disk space, and
allows a reboot with a 15-minute timeout. Servers are processed one at a time:

```yaml
---
system_update_security_only: true
system_update_exclude:
  - 'kernel*'
  - 'postgresql*'
system_update_reboot: true
system_update_reboot_timeout: 900
system_update_serial: 1
system_update_min_free_mb:
  /: 2048
  /var: 4096
  /boot: 512
```

Preview the maintenance run, then apply it:

```sh
ansible-playbook -i inventory.ini update_system.yml -e @maintenance.yml --check --diff
ansible-playbook -i inventory.ini update_system.yml -e @maintenance.yml
```

### Include the role in your own playbook

Install this repository under your project's `roles/system_update` directory,
then save the following as `maintenance-playbook.yml`:

```yaml
---
- name: Update application servers
  hosts: system_update
  become: true
  gather_facts: true
  serial: 1
  any_errors_fatal: true
  roles:
    - role: system_update
      system_update_enabled: true
      system_update_security_only: true
      system_update_reboot: false
  post_tasks:
    - name: Show the maintenance result for this host
      ansible.builtin.debug:
        var: system_update_result
```

Run it from your project's root directory:

```sh
ansible-playbook -i inventory.ini maintenance-playbook.yml --check --diff
ansible-playbook -i inventory.ini maintenance-playbook.yml
```

Set `serial` directly in a custom playbook; `system_update_serial` controls
only the standalone `update_system.yml` playbook supplied with this role.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `system_update_enabled` | `false` | Explicitly enable the role; the playbook sets this to `true` |
| `system_update_security_only` | `false` | Apply only security updates |
| `system_update_exclude` | `[]` | DNF exclusions, including package name patterns |
| `system_update_refresh_cache` | `true` | Refresh the cache before updating packages |
| `system_update_reboot` | `false` | Allow a reboot if required |
| `system_update_reboot_timeout` | `600` | Reboot timeout in seconds |
| `system_update_check_listeners` | `true` | Compare TCP LISTEN endpoints before and after an automatic reboot |
| `system_update_listener_timeout` | `300` | Seconds to wait for the original TCP listeners after a reboot; positive integer |
| `system_update_listener_exclude_ports` | `[]` | TCP ports to ignore for both IPv4 and IPv6; integers from 1 to 65535 |
| `system_update_serial` | `1` | Batch size in the standalone playbook: a number or percentage |
| `system_update_min_free_mb` | `{'/': 1024, '/var': 1024, '/boot': 256}` | Minimum free space for each path in MiB |
| `system_update_check_repositories` | `true` | Check that enabled repositories exist and are accessible before updating |

## Preflight Checks

Before changing packages, the role checks free space using `statvfs` on the
filesystem containing each configured path. Separate partitions are not
required: if `/var` is on the root filesystem, that filesystem's free space
is checked. Thresholds are not added together and represent minimum free space,
rather than an estimate of the transaction size. Paths must exist, and values
must be nonnegative integers in MiB. Override the entire dictionary to change
the list of paths; `system_update_min_free_mb: {}` disables disk checks.

When repository checks are enabled, at least one enabled repository is required.
The role then runs
`dnf --refresh --setopt=*.skip_if_unavailable=False makecache`:
failure to retrieve metadata from any enabled repository stops the role before
packages are updated. This checks metadata availability; it does not guarantee
that every RPM will be available during the subsequent transaction.

These checks also run in `--check` mode. The repository check accesses the
network and refreshes the metadata cache even when
`system_update_refresh_cache: false`; that variable controls cache refresh
in the package installation task itself. To disable the repository check, set
`system_update_check_repositories: false`.

## TCP Listener Checks Around Reboots

When an automatic reboot is required and allowed, the role captures TCP LISTEN
endpoints immediately before rebooting, after package updates. After the server
returns, it polls every five seconds for up to `system_update_listener_timeout`
seconds until every captured endpoint is listening again.

The comparison uses the address family, local bind address, and port. For example,
`127.0.0.1:5432` must return on that address; listening on `0.0.0.0:5432` does not
satisfy that baseline. IPv4 and IPv6 are checked separately. Process IDs, socket
counts, and queue sizes are ignored. New endpoints are reported and allowed.
An empty baseline passes after recording the post-reboot snapshot.

If an original endpoint is still missing at the deadline, the role fails and
preserves the comparison in `system_update_result.listeners`. The supplied
playbook stops subsequent batches. `reboot_performed` remains `true` because the
reboot itself completed.

For example, allow a reboot, wait up to ten minutes for listeners, and ignore
a known temporary TCP port:

```sh
ansible-playbook -i inventory.ini update_system.yml \
  -e '{"system_update_reboot": true, "system_update_listener_timeout": 600, "system_update_listener_exclude_ports": [49152]}'
```

Exclude only ports that are expected to disappear or change across reboots.
Exclusions apply to every bind address for the specified port. To disable this
comparison, set `system_update_check_listeners: false`.

The bundled module reads `/proc/net/tcp` and `/proc/net/tcp6`; it does not require
`ss` or additional Python packages. It inspects only the network namespace in
which Ansible executes. UDP, Unix sockets, separate container network namespaces,
firewall reachability, and application responses are outside this check.
Services already stopped before the snapshot are not part of the baseline;
use explicit service or application checks for those requirements.

Listener checks are skipped in `--check` mode, when reboots are disabled, or
when no reboot is required.

## Execution Results

Each enabled run creates a `system_update_result` host fact, for example:

```yaml
system_update_result:
  status: success
  check_mode: false
  prechecks_passed: true
  repositories_checked: true
  disk_space:
    /:
      available_bytes: 10737418240
      required_bytes: 1073741824
  packages_changed: true
  reboot_required: true
  reboot_performed: false
  listeners:
    checked: false
    before: []
    after: []
    missing: []
    additional: []
```

`listeners.checked` means the post-reboot comparison completed, including when
listeners are missing. Each endpoint in the four lists contains `family`
(`ipv4` or `ipv6`), `address`, and `port`. For example:

```yaml
family: ipv4
address: 127.0.0.1
port: 5432
```

If no comparison runs, `listeners.checked` remains `false`. If the reboot or
post-reboot inspection fails, a captured `listeners.before` baseline is retained.

`disk_space` contains an entry for each checked path. `prechecks_passed`
refers to the preflight checks; the role does not check application services.
When repository checks are disabled, `repositories_checked` remains `false`.
`reboot_required` describes the state after the update, before any reboot;
`reboot_performed` records a successfully completed reboot.

In `--check` mode, the status is `check_mode`, `packages_changed` is a prediction,
`reboot_required` is `null`, and `reboot_performed` is `false`.
If a task fails, the status becomes `failed`, `failed_task` and `error` are added,
completed stages are preserved, and the play fails.
The result can be read in the calling playbook's `rescue` block.
`packages_changed` is recorded after the package task completes successfully;
if the transaction fails, this field does not prove that no partial changes
occurred. Connection failures and syntax errors are not caught by Ansible
`rescue`. A disabled role does not create or update the result.

After updating, the role always checks whether a reboot is required using
`needs-restarting -r`, even if no packages changed: pending maintenance may
remain from a previous run. The result is available in the
`system_update_reboot_required` host fact. Exit code 0 means no reboot is
required, and exit code 1 means a reboot is required. Other exit codes and
messages on stderr are treated as errors to prevent a diagnostic failure
from triggering a reboot.

A reboot occurs only when `system_update_reboot: true` and the check reports
that one is required. Ansible waits for the server to return and, by default,
for its original TCP listeners to return. Application response checks and removal
from a load balancer must be added for your system.
When reboots are disabled, batch processing continues after reporting that
a reboot is required. In `--check` mode, both the reboot check and the reboot
are skipped: packages have not been updated, so the final reboot requirement
cannot be determined.

When including the role in another playbook, set `become: true`,
`gather_facts: true`, and `system_update_enabled: true`. Batch size is configured
at the play level; the role cannot control `serial` itself.

## Validation

```sh
ansible-playbook -i inventory.example.ini update_system.yml --syntax-check
ansible-playbook -i tests/inventory.yml tests/syntax.yml --syntax-check
ansible-playbook -i tests/inventory.yml tests/disabled.yml
ansible-playbook -i tests/inventory.yml tests/result.yml
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

`tests/syntax.yml` also statically loads tasks that the role includes dynamically.
`tests/disabled.yml` checks a normal role run without enabling updates:
update tasks must be skipped, with `changed=0`.
The Python tests run the actual preflight tasks locally, replacing only the
DNF command. They cover insufficient disk space, invalid thresholds,
nonexistent paths, missing and inaccessible repositories, a successful run,
and disabled repository checks. Each scenario is also tested in `--check`
mode. `ansible-playbook` must be in PATH; use `ANSIBLE_PLAYBOOK` to specify
an alternative executable path.

Listener unit tests cover IPv4/IPv6 parsing, byte order, exclusions, delayed
startup, additional endpoints, and timeouts. Listener task tests run the actual
Ansible tasks and bundled module against fixture TCP tables, including a missing
listener failure with the comparison preserved. They do not reboot a host or
replace a full maintenance test on a Linux VM.

Parameter semantics: [ansible.builtin.dnf](https://docs.ansible.com/projects/ansible/latest/collections/ansible/builtin/dnf_module.html),
[ansible.builtin.reboot](https://docs.ansible.com/projects/ansible/latest/collections/ansible/builtin/reboot_module.html),
[DNF needs-restarting](https://dnf-plugins-core.readthedocs.io/en/latest/needs_restarting.html).
