#!/usr/bin/python
"""Capture and compare TCP LISTEN endpoints in the host network namespace."""

import ipaddress
from pathlib import Path
import sys
import time


DOCUMENTATION = r'''
---
module: system_update_listeners
short_description: Capture TCP listeners or wait for their restoration
description:
  - Reads Linux procfs TCP tables without opening connections.
  - Compares address family, local address, and port; ignores process IDs.
options:
  expected:
    description: Previously captured listeners to wait for.
    type: list
    elements: dict
    default: []
  exclude_ports:
    description: TCP ports to ignore for both IPv4 and IPv6.
    type: list
    elements: int
    default: []
  timeout:
    description: Maximum polling duration in seconds; zero takes one snapshot.
    type: int
    default: 0
author:
  - system_update maintainers
'''

EXAMPLES = r'''
- name: Capture TCP listeners
  system_update_listeners:
  register: before_reboot

- name: Wait for the original listeners
  system_update_listeners:
    expected: "{{ before_reboot.listeners }}"
    timeout: 300
'''

RETURN = r'''
listeners:
  description: Current TCP listeners, each with family, address, and port.
  type: list
  returned: always
missing:
  description: Expected endpoints absent from the current snapshot.
  type: list
  returned: always
additional:
  description: Current endpoints absent from the expected snapshot.
  type: list
  returned: always
restored:
  description: Whether every expected endpoint is present.
  type: bool
  returned: always
'''


def parse_table(text, family, byteorder=sys.byteorder):
    listeners = set()
    for line in text.splitlines()[1:]:
        fields = line.split()
        if not fields:
            continue
        if len(fields) < 4:
            raise ValueError('Malformed TCP table row')
        if fields[3] != '0A':
            continue
        address_hex, port_hex = fields[1].split(':')
        expected_length = 8 if family == 'ipv4' else 32
        if len(address_hex) != expected_length:
            raise ValueError('Malformed TCP address')
        packed = b''.join(int(address_hex[i:i + 8], 16).to_bytes(4, byteorder)
                          for i in range(0, len(address_hex), 8))
        address = str(ipaddress.ip_address(packed))
        listeners.add((family, address, int(port_hex, 16)))
    return listeners


def snapshot(exclude_ports):
    listeners = parse_table(Path('/proc/net/tcp').read_text(), 'ipv4')
    ipv6 = Path('/proc/net/tcp6')
    try:
        listeners |= parse_table(ipv6.read_text(), 'ipv6')
    except FileNotFoundError:
        pass  # IPv6 may be disabled on the host.
    return {endpoint for endpoint in listeners if endpoint[2] not in exclude_ports}


def endpoint_dicts(endpoints):
    return [dict(family=family, address=address, port=port)
            for family, address, port in sorted(endpoints)]


def wait_for_listeners(expected, exclude_ports, timeout):
    expected = {endpoint for endpoint in expected if endpoint[2] not in exclude_ports}
    deadline = time.monotonic() + timeout
    while True:
        current = snapshot(exclude_ports)
        missing = expected - current
        remaining = deadline - time.monotonic()
        if not missing or remaining <= 0:
            return dict(changed=False, listeners=endpoint_dicts(current),
                        missing=endpoint_dicts(missing),
                        additional=endpoint_dicts(current - expected),
                        restored=not missing)
        time.sleep(min(5, remaining))


def main():
    from ansible.module_utils.basic import AnsibleModule

    module = AnsibleModule(argument_spec=dict(
        expected=dict(type='list', elements='dict', default=[], options=dict(
            family=dict(type='str', required=True, choices=['ipv4', 'ipv6']),
            address=dict(type='str', required=True),
            port=dict(type='int', required=True),
        )),
        exclude_ports=dict(type='list', elements='int', default=[]),
        timeout=dict(type='int', default=0),
    ), supports_check_mode=True)
    params = module.params
    if params['timeout'] < 0:
        module.fail_json(msg='Listener timeout must be non-negative')
    if any(port < 1 or port > 65535 for port in params['exclude_ports']):
        module.fail_json(msg='Excluded listener ports must be between 1 and 65535')
    try:
        expected = {(item['family'], str(ipaddress.ip_address(item['address'])), item['port'])
                    for item in params['expected']}
        result = wait_for_listeners(expected, set(params['exclude_ports']),
                                    0 if module.check_mode else params['timeout'])
    except (OSError, ValueError) as error:
        module.fail_json(msg='Unable to inspect TCP listeners: {0}'.format(error))
    module.exit_json(**result)


if __name__ == '__main__':
    main()
