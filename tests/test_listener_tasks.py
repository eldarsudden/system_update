"""Run the actual listener tasks with fixture procfs tables, without rebooting."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ANSIBLE = os.environ.get('ANSIBLE_PLAYBOOK', 'ansible-playbook')
TABLE = 'sl local_address rem_address st\n'
SSH = '0: 00000000:0016 00000000:0000 0A\n'
HTTP = '1: 0100007F:0050 00000000:0000 0A\n'


@unittest.skipUnless(shutil.which(ANSIBLE), 'ansible-playbook is required')
class ListenerTaskTests(unittest.TestCase):
    def run_scenario(self, after, excludes=None, failure=False, check=False):
        with tempfile.TemporaryDirectory(prefix='listener-tasks-') as directory:
            temp = Path(directory)
            library = temp / 'library'
            library.mkdir()
            tcp = temp / 'tcp'
            tcp.write_text(TABLE + SSH + HTTP)
            tcp6 = temp / 'tcp6'
            tcp6.write_text(TABLE)
            # Keep the production module intact except for the two procfs paths.
            source = (ROOT / 'library/system_update_listeners.py').read_text()
            source = source.replace("Path('/proc/net/tcp')", 'Path(' + repr(str(tcp)) + ')')
            source = source.replace("Path('/proc/net/tcp6')", 'Path(' + repr(str(tcp6)) + ')')
            (library / 'system_update_listeners.py').write_text(source)
            play = [{
                'hosts': 'localhost', 'connection': 'local', 'gather_facts': False,
                'vars': {
                    'ansible_python_interpreter': '{{ ansible_playbook_python }}',
                    'system_update_listener_exclude_ports': excludes or [],
                    'system_update_listener_timeout': 1,
                    'system_update_result': {'listeners': {'checked': False}},
                    'caught_failure': False,
                },
                'tasks': [
                    {'ansible.builtin.include_tasks': str(ROOT / 'tasks/listeners_before.yml'),
                     'when': 'not ansible_check_mode'},
                    {'ansible.builtin.copy': {'dest': str(tcp), 'content': TABLE + after},
                     'when': 'not ansible_check_mode'},
                    {'block': [
                        {'ansible.builtin.include_tasks': str(ROOT / 'tasks/listeners_after.yml')},
                     ], 'rescue': [{'ansible.builtin.set_fact': {'caught_failure': True}}],
                     'when': 'not ansible_check_mode'},
                    {'ansible.builtin.assert': {'that': [
                        'caught_failure == ' + str(failure and not check).lower(),
                        'system_update_result.listeners.checked == ' + str(not check).lower(),
                    ]}},
                    {'ansible.builtin.assert': {'that': [
                        'system_update_result.listeners.before | length == ' + str(1 if excludes else 2),
                        'system_update_result.listeners.after | length == ' + str(1 if excludes or failure else 2),
                        'system_update_result.listeners.missing | length == ' + str(1 if failure else 0),
                    ]}, 'when': 'not ansible_check_mode'},
                ],
            }]
            path = temp / 'play.json'
            path.write_text(json.dumps(play))
            command = [ANSIBLE, '-i', 'localhost,', str(path)]
            if check:
                command.append('--check')
            result = subprocess.run(command, env=dict(
                os.environ, ANSIBLE_LIBRARY=str(library),
                ANSIBLE_LOCAL_TEMP=str(temp / 'local'),
                ANSIBLE_REMOTE_TEMP=str(temp / 'remote'),
            ), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout)

    def test_all_listeners_return(self):
        self.run_scenario(SSH + HTTP)

    def test_missing_listener_fails_with_comparison_preserved(self):
        self.run_scenario(SSH, failure=True)

    def test_excluded_listener_is_not_required(self):
        self.run_scenario(SSH, excludes=[80])

    def test_check_mode_skips_listener_tasks(self):
        self.run_scenario('', check=True)


if __name__ == '__main__':
    unittest.main()
