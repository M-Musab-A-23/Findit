import tempfile
import unittest
from pathlib import Path

from findit.config import PROJECT_ROOT, load_settings
from findit.security.session import SESSION_SECONDS, Sessions


class SettingsTests(unittest.TestCase):
    def test_project_defaults(self):
        settings = load_settings()
        self.assertEqual(settings.origin, "http://127.0.0.1:8765")
        self.assertEqual(settings.runtime.parent, PROJECT_ROOT)

    def test_reject_overrides(self):
        baseline = (PROJECT_ROOT / "findit.toml").read_text(encoding="utf-8")
        cases = [
            ('127.0.0.1', '0.0.0.0'),
            ('".findit"', '"../other"'),
            ('workers = 1', 'workers = true'),
            ('import_files = 20', 'import_files = 21'),
            ('b = 0.75', 'b = nan'),
            ('allow_fetch = false', 'allow_fetch = true'),
            ('allow_cloud = false', 'allow_cloud = 0'),
            ('embed = "off"', 'embed = "remote"'),
            ('[network]', '[network]\nunknown = true'),
        ]
        with tempfile.TemporaryDirectory(prefix="findit config ") as folder:
            root = Path(folder)
            for old, new in cases:
                with self.subTest(new=new):
                    (root / "findit.toml").write_text(baseline.replace(old, new), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        load_settings(root)


class SessionTests(unittest.TestCase):
    def test_expiry_and_single_use(self):
        now = [0.0]
        sessions = Sessions(lambda: now[0])
        stale = sessions.issue_ticket()
        now[0] = 120
        self.assertIsNone(sessions.exchange(stale))
        ticket = sessions.issue_ticket()
        self.assertIsNone(sessions.exchange("é"))
        session = sessions.exchange(ticket)
        self.assertIsNotNone(session)
        self.assertIsNone(sessions.exchange(ticket))
        self.assertEqual(sessions.authenticate(session.id), session)
        now[0] += SESSION_SECONDS
        self.assertIsNone(sessions.authenticate(session.id))

    def test_invalidation_does_not_remove_replacement(self):
        sessions = Sessions()
        previous = sessions.exchange(sessions.issue_ticket())
        active = sessions.exchange(sessions.issue_ticket())
        sessions.invalidate(previous)
        self.assertEqual(sessions.authenticate(active.id), active)
        self.assertIsNone(sessions.authenticate(previous.id))
        sessions.invalidate(active)
        self.assertIsNone(sessions.authenticate(active.id))
