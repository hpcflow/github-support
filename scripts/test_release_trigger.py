"""Run the workflow's eligibility script offline against representative API replies."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/release-impl.yml'
TEXT = WORKFLOW.read_text(encoding='utf-8')
BLOCK = TEXT.split('      - name: Check release eligibility\n', 1)[1].split('  bump-version:', 1)[0]
SCRIPT = '\n'.join(line[10:] for line in BLOCK.split('        run: |\n', 1)[1].splitlines())


class TriggerTests(unittest.TestCase):
    def check(self, *, event='push', branch='develop', head='feature', head_repo='org/app',
              merged=True, sha='a' * 40, title='Feature', attempt='1', recovery='', prs=True):
        pr = dict(merged_at='2026-12-07' if merged else None, merge_commit_sha=sha, title=title,
                  base=dict(ref=branch, repo=dict(full_name='org/app')),
                  head=dict(ref=head, repo=dict(full_name=head_repo)))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'output'
            env = dict(GITHUB_REF=f'refs/heads/{branch}', REPOSITORY='org/app', GITHUB_REPOSITORY='org/app',
                       GITHUB_SHA='a' * 40, GITHUB_EVENT_NAME=event, GITHUB_RUN_ATTEMPT=attempt,
                       PRE_BRANCH='develop', RELEASE_BRANCH='main', RECOVERY_TAG=recovery,
                       GITHUB_OUTPUT=str(output))
            with patch.dict(os.environ, env), patch('subprocess.check_output', return_value=json.dumps([[pr] if prs else []])) as api:
                exec(compile(SCRIPT, str(WORKFLOW), 'exec'), {})
            return dict(line.split('=', 1) for line in output.read_text().splitlines()), api.call_count

    def test_merged_develop_push(self):
        result, calls = self.check()
        self.assertEqual(result, {'eligible': 'true', 'base-ref': 'develop'})
        self.assertEqual(calls, 1)

    def test_stable_requires_same_repository_develop_pr(self):
        self.assertEqual(self.check(branch='main', head='develop')[0]['eligible'], 'true')
        self.assertEqual(self.check(branch='main')[0]['eligible'], 'false')
        self.assertEqual(self.check(branch='main', head='develop', head_repo='fork/app')[0]['eligible'], 'false')

    def test_direct_generated_and_unmerged_pushes_skip(self):
        for args in ({'prs': False}, {'merged': False}, {'sha': 'b' * 40}, {'branch': 'other'}):
            with self.subTest(args=args):
                self.assertEqual(self.check(**args)[0]['eligible'], 'false')

    def test_skip_release(self):
        self.assertEqual(self.check(title='Docs [skip release]')[0]['eligible'], 'false')

    def test_rerun_and_old_event_skip(self):
        for args in ({'attempt': '2'}, {'event': 'pull_request_target'}):
            result, calls = self.check(**args)
            self.assertEqual(result['eligible'], 'false')
            self.assertEqual(calls, 0)
        # This guard also applies when a failed-jobs rerun reuses the context job's outputs.
        self.assertIn("(inputs.recovery-tag != '' || github.run_attempt == 1)", TEXT)

    def test_existing_stable_recovery_still_requires_dispatch(self):
        self.assertEqual(self.check(event='workflow_dispatch', branch='main', recovery='v1.0.0')[0]['eligible'], 'true')
        self.assertEqual(self.check(event='workflow_dispatch', recovery='v1.0.0')[0]['eligible'], 'false')
        self.assertEqual(self.check(branch='main', recovery='v1.0.0')[0]['eligible'], 'false')

    def test_api_errors_stop_release(self):
        with patch('subprocess.check_output', side_effect=subprocess.CalledProcessError(1, 'gh')):
            # check() installs its own API mock, so run directly with a minimal environment here.
            env = dict(GITHUB_REF='refs/heads/develop', REPOSITORY='org/app', GITHUB_REPOSITORY='org/app',
                       GITHUB_SHA='a' * 40, GITHUB_EVENT_NAME='push', GITHUB_RUN_ATTEMPT='1', RECOVERY_TAG='')
            with patch.dict(os.environ, env), self.assertRaises(subprocess.CalledProcessError):
                exec(compile(SCRIPT, str(WORKFLOW), 'exec'), {})


if __name__ == '__main__':
    unittest.main()
