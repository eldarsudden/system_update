"""Exercise real Ansible preflight tasks locally with a fake DNF executable."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ANSIBLE = os.environ.get('ANSIBLE_PLAYBOOK', 'ansible-playbook')


@unittest.skipUnless(shutil.which(ANSIBLE), 'ansible-playbook is required')
class PreflightTests(unittest.TestCase):
    def run_scenario(self, thresholds, mode='ok', repositories=True, failure=False):
        with tempfile.TemporaryDirectory(prefix='system-update-test-') as directory:
            temp = Path(directory)
            dnf = temp / 'dnf'
            dnf.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$SYSTEM_UPDATE_TEST_LOG"
case "$*" in
  *repolist*)
    if [ "$SYSTEM_UPDATE_TEST_MODE" != empty ]; then
      printf 'repo id    repo name\\ntest       Test repository\\n'
    fi
    ;;
  *makecache*)
    if [ "$SYSTEM_UPDATE_TEST_MODE" = fail ]; then
      echo 'Repository unavailable' >&2
      exit 1
    fi
    ;;
  *) exit 2 ;;
esac
''')
            dnf.chmod(0o755)
            play = [{
                'name': 'Test preflight in isolation',
                'hosts': 'localhost', 'connection': 'local', 'gather_facts': False,
                'vars': {
                    'ansible_facts': {'python': {'executable': '{{ ansible_playbook_python }}'}},
                    'system_update_min_free_mb': thresholds,
                    'system_update_check_repositories': repositories,
                    'system_update_result': {'disk_space': {}, 'prechecks_passed': False,
                                             'repositories_checked': False},
                    'caught_failure': False,
                },
                'tasks': [
                    {'block': [{'ansible.builtin.include_tasks': str(ROOT / 'tasks/preflight.yml')}],
                     'rescue': [{'ansible.builtin.set_fact': {'caught_failure': True}}]},
                    {'ansible.builtin.assert': {'that': [
                        'caught_failure == ' + str(failure).lower(),
                        'system_update_result.prechecks_passed == ' + str(not failure).lower(),
                        'system_update_result.repositories_checked == ' + str(repositories and not failure).lower(),
                    ]}},
                ],
            }]
            play_path = temp / 'play.json'
            play_path.write_text(json.dumps(play))
            env = dict(os.environ, PATH=str(temp) + os.pathsep + os.environ['PATH'],
                       SYSTEM_UPDATE_TEST_MODE=mode, SYSTEM_UPDATE_TEST_LOG=str(temp / 'dnf.log'),
                       ANSIBLE_REMOTE_TEMP=str(temp / 'ansible-remote'),
                       ANSIBLE_LOCAL_TEMP=str(temp / 'ansible-local'))
            for check in (False, True):
                command = [ANSIBLE, '-i', 'localhost,', str(play_path)]
                if check:
                    command.append('--check')
                result = subprocess.run(command, env=env, text=True, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout)
            log = (temp / 'dnf.log').read_text() if (temp / 'dnf.log').exists() else ''
            return log

    def test_success_including_shared_filesystems(self):
        log = self.run_scenario({'/': 0, '/var': 0, '/tmp': 0})
        self.assertIn('--refresh --setopt=*.skip_if_unavailable=False makecache', log)

    def test_insufficient_space_stops_before_repository_access(self):
        self.assertEqual(self.run_scenario({'/': 10**15}, failure=True), '')

    def test_negative_threshold_is_rejected(self):
        self.assertEqual(self.run_scenario({'/': -1}, failure=True), '')

    def test_missing_path_is_rejected(self):
        self.assertEqual(self.run_scenario({'/system-update-test-nonexistent': 0}, failure=True), '')

    def test_unavailable_repository_fails(self):
        self.run_scenario({'/': 0}, mode='fail', failure=True)

    def test_no_enabled_repositories_fails_before_makecache(self):
        log = self.run_scenario({'/': 0}, mode='empty', failure=True)
        self.assertNotIn('makecache', log)

    def test_repository_check_can_be_disabled(self):
        self.assertEqual(self.run_scenario({'/': 0}, repositories=False), '')


if __name__ == '__main__':
    unittest.main()
