"""Portal completion uses unique scoped rows and exposes missing pages; no network calls."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location('fixture_portal_completion', Path(__file__).with_name('01_crawl_portal_ran.py'))
portal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(portal)


class PortalCompletionTests(unittest.TestCase):
    def setUp(self):
        self.row = {'spec_number': '38.211', 'cr_number': '0001', 'revision': '1', 'target_release': 'Rel-19'}

    def test_duplicate_rows_and_other_spec_cannot_satisfy_page_total(self):
        for rows in ([self.row, self.row], [{**self.row, 'spec_number': '38.212'}]):
            with self.subTest(rows=rows), \
                    patch.object(portal, 'search_post', return_value=(len(rows), 1, object())), \
                    patch.object(portal, 'parse_cr_table', return_value=rows), \
                    redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
                portal.crawl_spec(None, '38.211')

    @patch.dict('os.environ', SPECTRA_HTTP_USER_AGENT='SPECTRA/1.0 (approved)')
    def test_remaining_gap_is_failure_even_when_partial_rows_can_be_saved(self):
        with tempfile.TemporaryDirectory() as name:
            output = Path(name) / 'truth.json'
            with patch('sys.argv', ['portal', '--spec', '38.211']), \
                    patch.object(portal, 'OUTPUT_PATH', output), \
                    patch.object(portal, 'load_ran_specs', return_value=['38.211']), \
                    patch.object(portal, 'crawl_spec', return_value=([self.row], [2], 3001)), \
                    patch.object(portal.requests, 'Session', return_value=MagicMock()) as session, \
                    patch.object(portal.time, 'sleep'), redirect_stdout(io.StringIO()):
                self.assertEqual(portal.main(), 1)
            session.return_value.headers.update.assert_called_once_with({'User-Agent': 'SPECTRA/1.0 (approved)'})
            self.assertEqual(json.loads(output.read_text())['Rel-19'], [self.row])

    def test_empty_catalog_fails_before_session_creation(self):
        with patch('sys.argv', ['portal']), patch.object(portal, 'load_ran_specs', return_value=[]), \
                patch.object(portal.requests, 'Session') as session, redirect_stdout(io.StringIO()):
            self.assertEqual(portal.main(), 1)
            session.assert_not_called()


if __name__ == '__main__':
    unittest.main()
