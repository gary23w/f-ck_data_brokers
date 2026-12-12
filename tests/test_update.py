"""update and --version: say which copy this is and how to get the newest, and never change the tool's own files."""

import contextlib
import http.client
import io
import json
import tempfile
from pathlib import Path
from unittest import mock

from fuck_data_brokers import VERSION, cli, commands, menu, prompts

from .support import FdbCase


def pypi_says(version):
    answer = mock.MagicMock()
    answer.__enter__.return_value = io.BytesIO(json.dumps({'info': {'version': version}}).encode())
    return mock.patch('urllib.request.urlopen', return_value=answer)


class UpdateTests(FdbCase):
    def run_update(self, way, latest='1.0.0.post202612081119'):
        with mock.patch.object(commands, 'how_installed', return_value=way), pypi_says(latest) as asked, \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            code = cli.main(['update'])
        return code, shown.getvalue(), asked

    def test_each_way_of_installing_gets_its_own_line(self):
        with tempfile.TemporaryDirectory() as folder:
            def layout(*parts, git=False):
                top = Path(folder, *parts)
                (top / 'src' / 'fuck_data_brokers').mkdir(parents=True)
                (top / 'fuck_data_brokers.py').write_text('')
                if git:
                    (top / '.git').mkdir()
                return top / 'src' / 'fuck_data_brokers'
            site = Path(folder, 'lib', 'site-packages', 'fuck_data_brokers')
            self.assertEqual(commands.how_installed(layout('zip'))[0], 'download')
            self.assertEqual(commands.how_installed(layout('clone', git=True)), ('git', 'git -C "' + str(Path(folder, 'clone')) + '" pull'))
            self.assertEqual(commands.how_installed(layout('Cellar', 'fuck-data-brokers', 'libexec'))[0], 'homebrew')
            self.assertEqual(commands.how_installed(site, Path(folder, '.local', 'share', 'pipx', 'venvs', 'fuck-data-brokers'))[0], 'pipx')
            self.assertEqual(commands.how_installed(site, Path(folder, '.local', 'share', 'uv', 'tools', 'fuck-data-brokers'))[0], 'uv')
            self.assertEqual(commands.how_installed(site, Path(folder, '.cache', 'uv', 'archive-v0', 'Xq3'))[0], 'uvx')
            self.assertEqual(commands.how_installed(site, Path(folder, 'venv')), ('pip', 'pip install -U fuck-data-brokers'))

    def test_a_newer_release_is_named_with_the_line_that_gets_it(self):
        code, shown, asked = self.run_update(('pip', 'pip install -U fuck-data-brokers'), latest=VERSION + '.post209912312359')
        self.assertEqual(code, 0)
        self.assertIn('PyPI has a newer one, ' + VERSION + '.post209912312359', shown)
        self.assertIn('    pip install -U fuck-data-brokers', shown)
        self.assertIn('stay where they are', shown)
        self.assertEqual(asked.call_args[0][0].full_url, commands.PYPI)
        self.assertIn('fuck_data_brokers/', asked.call_args[0][0].get_header('User-agent'))
        self.assertNotIn('Homebrew', shown)
        shown = self.run_update(('homebrew', 'brew upgrade fuck-data-brokers'), latest=VERSION + '.post209912312359')[1]
        self.assertIn('    brew upgrade fuck-data-brokers\nHomebrew\'s copy follows PyPI once a day', shown)

    def test_the_newest_says_so(self):
        code, shown, _ = self.run_update(('pipx', 'pipx upgrade fuck-data-brokers'), latest=VERSION)
        self.assertEqual(code, 0)
        self.assertIn('the newest on PyPI', shown)
        self.assertNotIn('pipx upgrade', shown)

    def test_newer_follows_the_order_releases_are_numbered_in(self):
        self.assertTrue(commands.newer('1.0.0', '1.0.0.post202612081119'))
        self.assertTrue(commands.newer('1.0.0.post202612081119', '1.0.0.post202612090029'))
        self.assertTrue(commands.newer('1.0.0.post209912312359', '1.0.1'))
        self.assertFalse(commands.newer('1.0.0.post202612090029', '1.0.0.post202612090019'), 'PyPI\'s answer lagging behind is not newer')
        self.assertFalse(commands.newer('1.0.1', '1.0.0.post209912312359'))
        self.assertFalse(commands.newer('1.0.0', '1.0.0'))
        self.assertFalse(commands.newer('1.0', '1.0.0'))
        self.assertTrue(commands.newer('1.0.0', '1.1.0rc1'), 'a number this project never makes: different is mentioned')
        shown = self.run_update(('pip', 'pip install -U fuck-data-brokers'), latest='0.9.0')[1]
        self.assertIn('the newest on PyPI', shown)
        self.assertNotIn('pip install', shown)

    def test_a_copy_from_the_repository_asks_nobody(self):
        code, shown, asked = self.run_update(('download', 'pip install fuck-data-brokers'))
        self.assertEqual(code, 0)
        asked.assert_not_called()
        self.assertIn('do not record when they were made', shown)
        self.assertIn('    pip install fuck-data-brokers', shown)
        code, shown, asked = self.run_update(('git', 'git -C "x" pull'))
        asked.assert_not_called()
        self.assertIn('one pull away', shown)

    def test_no_connection_is_a_plain_message(self):
        with mock.patch.object(commands, 'how_installed', return_value=('pip', 'pip install -U fuck-data-brokers')), \
                mock.patch('urllib.request.urlopen', side_effect=OSError('no route')), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['update']), 1)
        self.assertIn('Could not ask PyPI for the newest version (no route). Nothing was changed.', shown.getvalue())
        with mock.patch.object(commands, 'how_installed', return_value=('pip', 'pip install -U fuck-data-brokers')), \
                mock.patch('urllib.request.urlopen', side_effect=http.client.IncompleteRead(b'part')), contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['update']), 1)
        self.assertIn('Could not ask PyPI for the newest version', shown.getvalue())

    def test_update_never_writes_anything(self):
        before = sorted(Path(self.folder.name).rglob('*'))
        self.run_update(('pip', 'pip install -U fuck-data-brokers'), latest=VERSION + '.post209912312359')
        self.assertEqual(sorted(Path(self.folder.name).rglob('*')), before, 'no state file, no folder, nothing')

    def test_version_flag_and_menu_item(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown, self.assertRaises(SystemExit) as ended:
            cli.main(['--version'])
        self.assertEqual(ended.exception.code, 0)
        self.assertTrue(shown.getvalue().startswith('fuck_data_brokers ' + VERSION))
        number = str([key for key, _, _ in menu.MENU].index('update') + 1)
        with mock.patch.object(commands, 'how_installed', return_value=('pip', 'pip install -U fuck-data-brokers')), pypi_says(VERSION), \
                mock.patch.object(prompts, 'read_prompt', side_effect=[number, EOFError]), \
                mock.patch.object(commands.storage, 'load') as load, contextlib.redirect_stdout(io.StringIO()) as shown:
            menu.menu()
        load.assert_not_called()
        self.assertIn('the newest on PyPI', shown.getvalue())
