import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from wingsdesk.agents import wrapper


class RuleDelivery(unittest.TestCase):
    def exercise(self, interval, outcomes):
        stop = threading.Event()
        reports, prompts = [], []
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'queue'
            def trigger():
                path.write_text('{"channel":"general"}\n')
            def deliver(prompt):
                prompts.append("RULES:" in prompt)
                if len(prompts) == len(outcomes):
                    stop.set()
                else:
                    trigger()
                outcome = outcomes[len(prompts)-1]
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
            trigger()
            data = dict(epoch=4, rules=['Use the room rules'])
            if interval is not None:
                data['refresh_interval'] = interval
            with patch.object(wrapper, '_fetch_role', return_value=''), patch.object(
                    wrapper, '_fetch_active_rules', return_value=data), patch.object(
                    wrapper, '_report_rule_sync', side_effect=lambda *a: reports.append(len(prompts))), patch.object(
                    wrapper.time, 'sleep'):
                wrapper._queue_watcher(lambda: ('claude', path), deliver, agent_name='claude', stop_event=stop)
        return prompts, reports

    def test_default_every_trigger(self):
        self.assertEqual(self.exercise(None, [True, True]), ([True, True], [1, 2]))

    def test_no_success_before_confirmed_delivery(self):
        self.assertEqual(self.exercise(0, [False, OSError(), True, True]), ([True, True, True, False], [3]))

    def test_periodic_failure_retries_next_trigger(self):
        self.assertEqual(self.exercise(3, [True, True, False, True]), ([True, False, True, True], [1, 4]))
