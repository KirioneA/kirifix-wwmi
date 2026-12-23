import json
import contextlib
import io
import threading
from pathlib import Path
import tempfile
import unittest
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import kirifix as h


class FullRepairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'Mods'
        self.stage = self.base / 'stage'
        self.root.mkdir()
        self.stage.mkdir()
        (self.root / 'mod.ini').write_bytes(b'[TextureOverrideComponent0]\nhash = 11111111\n[ResourceBlend]\nfilename = Blend.buf\n')
        (self.root / 'Blend.buf').write_bytes(b'old blend')

    def test_binary_and_ini_and_new_file_rollback_exact(self):
        originals = h.prepare_stage(self.root, self.stage)
        (self.stage / 'Blend.buf').write_bytes(b'new blend')
        (self.stage / 'mod.ini').write_bytes(b'new ini')
        (self.stage / 'mask.png').write_bytes(b'mask')
        (self.stage / 'junk.BAK').write_bytes(b'ignored')
        journal = h.commit_full(self.root, self.stage, originals, self.base / 'backups')
        self.assertEqual((self.root / 'Blend.buf').read_bytes(), b'new blend')
        self.assertFalse((self.root / 'junk.BAK').exists())
        h.rollback_full(self.root, journal)
        self.assertFalse((self.root / 'mask.png').exists())
        for name, checksum in originals.items():
            self.assertEqual(h.file_digest(self.root / name), checksum)
        h.rollback_full(self.root, journal)

    def test_concurrent_edit_prevents_entire_batch(self):
        originals = h.prepare_stage(self.root, self.stage)
        (self.stage / 'Blend.buf').write_bytes(b'new blend')
        (self.root / 'mod.ini').write_bytes(b'edited')
        with self.assertRaisesRegex(ValueError, 'Concurrent edit'):
            h.commit_full(self.root, self.stage, originals, self.base / 'backups')
        self.assertEqual((self.root / 'Blend.buf').read_bytes(), b'old blend')

    def test_later_new_file_edit_blocks_whole_rollback(self):
        originals = h.prepare_stage(self.root, self.stage)
        (self.stage / 'Blend.buf').write_bytes(b'new blend')
        (self.stage / 'mask.png').write_bytes(b'mask')
        journal = h.commit_full(self.root, self.stage, originals, self.base / 'backups')
        (self.root / 'mask.png').write_bytes(b'user edit')
        with self.assertRaisesRegex(ValueError, 'Later edits'):
            h.rollback_full(self.root, journal)
        self.assertEqual((self.root / 'Blend.buf').read_bytes(), b'new blend')

    def test_missing_asset_stops_before_writes(self):
        (self.root / 'Blend.buf').unlink()
        with self.assertRaisesRegex(ValueError, 'Missing resource'):
            h.prepare_stage(self.root, self.stage)

    def test_external_asset_refused(self):
        (self.root / 'mod.ini').write_text('[Resource]\nfilename = ../outside.buf\n')
        with self.assertRaises(ValueError):
            h.prepare_stage(self.root, self.stage)

    def test_incomplete_mod_skipped_without_blocking_complete_mod(self):
        (self.root / 'mod.ini').unlink()
        broken = self.root / 'Broken'
        good = self.root / 'Good'
        for folder in [broken / 'Body', broken / 'Hair', good]:
            folder.mkdir(parents=True)
        (broken / 'Body/mod.ini').write_text('[Resource]\nfilename = missing.dds\n')
        (broken / 'Hair/mod.ini').write_text('[TextureOverrideComponent0]\nhash = 11111111\n')
        (good / 'mod.ini').write_text('[TextureOverrideComponent0]\nhash = 22222222\n')
        skipped = []
        originals = h.prepare_stage(self.root, self.stage, skipped)
        self.assertEqual(set(originals), {'Good/mod.ini'})
        self.assertFalse((self.stage / 'Broken').exists())
        self.assertEqual(skipped[0]['mod'], 'Broken')
        self.assertIn('missing.dds', skipped[0]['reason'])

    def test_no_partial_copy_of_incomplete_single_mod(self):
        (self.root / 'mod.ini').write_text('[Resource]\nfilename = missing.dds\n')
        skipped = []
        with self.assertRaisesRegex(ValueError, 'Missing resource'):
            h.prepare_stage(self.root, self.stage, skipped)
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_corrupt_cli_refused_before_execution(self):
        runtime = self.base / '.runtime'
        runtime.mkdir()
        (runtime / f'wuwa-mod-cli-{h.MOONHOLDER_VERSION}.exe').write_bytes(b'bad executable')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            h.moonholder_cli(runtime)

    def test_cli_failure_keeps_originals(self):
        db = self.base / 'data/moonholder.json'
        db.parent.mkdir()
        db.write_text(json.dumps({'characters': {}}))
        runtime = self.base / '.runtime'
        runtime.mkdir()
        result = type('Result', (), {'returncode': 1, 'stdout': b'', 'stderr': b'failed'})()
        with patch.object(h, 'moonholder_cli', return_value=runtime / 'cli.exe'), patch.object(h, 'run_moonholder', return_value=(1, [])):
            with self.assertRaisesRegex(ValueError, 'originals unchanged'):
                h.full_run(self.root, db, self.base / 'backups', self.base / 'reports')
        self.assertEqual((self.root / 'Blend.buf').read_bytes(), b'old blend')
        self.assertFalse((self.base / 'backups').exists())

    def test_activity_emits_heartbeat_and_stops_thread(self):
        signal = threading.Event()
        messages = []
        def capture(*args, **kwargs):
            messages.append(str(args[0]))
            if messages[-1].startswith('WORKING:'):
                signal.set()
        with patch('builtins.print', side_effect=capture):
            with h.activity('Copying', interval=0.01):
                self.assertTrue(signal.wait(1))
            count = len(messages)
            self.assertTrue(messages[0].startswith('STAGE:'))
            self.assertEqual(len(messages), count)

    def test_moonholder_progress_stream_and_raw_logs(self):
        destination = self.base / 'reports'
        destination.mkdir()
        code = ('import json,time,sys; '
                'print(json.dumps({"event":"progress","current":1,"total":2,"percent":50}),flush=True); '
                'time.sleep(0.3); '
                'print(json.dumps({"event":"finish","success":True}),flush=True); '
                'print("diagnostic",file=sys.stderr,flush=True)')
        console = io.StringIO()
        with contextlib.redirect_stdout(console):
            status, events = h.run_moonholder([sys.executable, '-I', '-u', '-c', code], str(self.base), destination)
        self.assertEqual(status, 0)
        self.assertIn('MOONHOLDER: 1/2 INI; 50%', console.getvalue())
        self.assertEqual(events[-1]['event'], 'finish')
        self.assertIn(b'"event": "progress"', (destination / 'moonholder.stdout.log').read_bytes())
        self.assertIn(b'diagnostic', (destination / 'moonholder.stderr.log').read_bytes())

    def test_moonholder_timeout_stops_child(self):
        destination = self.base / 'reports'
        destination.mkdir()
        with self.assertRaises(h.subprocess.TimeoutExpired):
            h.run_moonholder([sys.executable, '-I', '-c', 'import time; time.sleep(30)'],
                            str(self.base), destination, timeout=0.01)

    def cached_run(self, force=False, support=None):
        db = self.base / 'data/moonholder.json'
        if not db.exists():
            db.parent.mkdir()
            db.write_text(json.dumps({'characters': {'Test': {'main_hashes': [{'new': '11111111'}]}}}))
        (self.base / '.runtime').mkdir(exist_ok=True)
        h.full_run(self.root, db, self.base / 'backups', self.base / 'reports', force=force, support=support)

    def test_unchanged_cache_skips_cli_and_copy(self):
        finish = (0, [{'event': 'finish', 'success': True}])
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', return_value=finish) as run:
            self.cached_run()
            with patch.object(h, 'prepare_stage', side_effect=AssertionError('Must not copy unchanged mods')):
                self.cached_run()
            self.assertEqual(run.call_count, 1)

    def test_release_upgrade_reprocesses_unchanged_mods_once(self):
        finish = (0, [{'event': 'finish', 'success': True}])
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', return_value=finish) as run:
            with patch.object(h, 'VERSION', '0.3.4'):
                self.cached_run()
            support = []
            self.cached_run(support=support)
            self.assertEqual(run.call_count, 2)
            self.assertIn('The processing cache belongs to a different KiriFix version. Rechecking all mods.', support)
            self.assertIn('Mod folders: 0 cached, 1 to process.', support)
            self.cached_run()
            self.assertEqual(run.call_count, 2)

    def test_resource_changes_added_files_and_force_invalidate_cache(self):
        finish = (0, [{'event': 'finish', 'success': True}])
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', return_value=finish) as run:
            self.cached_run()
            (self.root / 'Blend.buf').write_bytes(b'changed blend')
            self.cached_run()
            (self.root / 'new.dds').write_bytes(b'new resource')
            self.cached_run()
            self.cached_run(force=True)
            self.assertEqual(run.call_count, 4)

    def test_database_change_invalidates_cache(self):
        finish = (0, [{'event': 'finish', 'success': True}])
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', return_value=finish) as run:
            self.cached_run()
            db = self.base / 'data/moonholder.json'
            value = json.loads(db.read_text())
            value['revision'] = 'changed'
            db.write_text(json.dumps(value))
            self.cached_run()
            self.assertEqual(run.call_count, 2)

    def test_only_changed_mod_is_staged(self):
        (self.root / 'mod.ini').unlink()
        for name in ['A', 'B']:
            folder = self.root / name
            folder.mkdir()
            (folder / 'mod.ini').write_text('[TextureOverrideComponent0]\nhash = 11111111\n')
        staged = []
        def upstream(command, cwd, destination):
            stage = Path(command[command.index('--path') + 1])
            staged.append({p.parent.name for p in stage.rglob('mod.ini')})
            return 0, [{'event': 'finish', 'success': True}]
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', side_effect=upstream):
            self.cached_run()
            (self.root / 'A/mod.ini').write_text('[TextureOverrideComponent0]\nhash = 11111111\n;changed\n')
            self.cached_run()
        self.assertEqual(staged, [{'A', 'B'}, {'A'}])

    def test_rabbitfx_change_reprocesses_dependent_mods(self):
        (self.root / 'mod.ini').unlink()
        for name in ['A', 'RabbitFX']:
            folder = self.root / name
            folder.mkdir()
            (folder / 'mod.ini').write_text('[TextureOverrideComponent0]\nhash = 11111111\n')
        rabbit = self.root / 'RabbitFX/mod.ini'
        rabbit.write_text('namespace = RabbitFX\n[CommandListSetTextures]\n')
        finish = (0, [{'event': 'finish', 'success': True}])
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', return_value=finish) as run:
            self.cached_run()
            self.cached_run()
            self.assertEqual(run.call_count, 1)
            rabbit.write_text(rabbit.read_text() + '; new dependency\n')
            self.cached_run()
            self.assertEqual(run.call_count, 2)

    def test_repaired_missing_resource_invalidates_cached_skip(self):
        (self.root / 'mod.ini').unlink()
        for name in ['Good', 'Broken']:
            (self.root / name).mkdir()
        (self.root / 'Good/mod.ini').write_text('[TextureOverrideComponent0]\nhash = 11111111\n')
        (self.root / 'Broken/mod.ini').write_text('[TextureOverrideComponent0]\nhash = 11111111\n[Resource]\nfilename = missing.dds\n')
        finish = (0, [{'event': 'finish', 'success': True}])
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', return_value=finish) as run:
            self.cached_run()
            self.cached_run()
            self.assertEqual(run.call_count, 1)
            (self.root / 'Broken/missing.dds').write_bytes(b'restored')
            self.cached_run()
            cache = json.loads((self.base / 'data/processed-mods.json').read_bytes())
            self.assertIsNone(cache['mods']['Broken']['skipped'])
            self.assertEqual(run.call_count, 2)

    def test_cached_database_does_not_make_network_request(self):
        database = self.base / 'database.json'
        database.write_text(json.dumps({'characters': {'Test': {'main_hashes': [{'new': '11111111'}]}}}))
        with patch.object(h, 'check_database'), patch.object(h, 'update_database', side_effect=AssertionError('No second download expected')), patch.object(h, 'full_run') as run:
            result = h.main(['full-run', str(self.root), '--database', str(database)])
        self.assertEqual(result, 0)
        run.assert_called_once()

    def test_support_events_describe_missing_and_external_resources(self):
        database = self.base / 'data/database.json'
        database.parent.mkdir()
        database.write_text(json.dumps({'characters': {'Test': {'main_hashes': [{'new': '11111111'}]}}}))
        (self.base / '.runtime').mkdir()
        private = self.root / 'Private Folder'
        private.mkdir()
        config = private / 'Private File.ini'
        (self.root / 'mod.ini').rename(config)
        args = ['full-run', str(self.root), '--database', str(database),
                '--reports', str(self.base / 'reports')]

        for reference, expected in [('Private Texture.dds', 'Skipped 1 incomplete mod folder'),
                                    ('../../Private Texture.dds', 'A file reference points outside the selected Mods folder.')]:
            with self.subTest(reference=reference):
                config.write_text(f'[TextureOverrideComponent0]\nhash = 11111111\n[Resource]\nfilename = {reference}\n')
                events = []
                with patch.object(h, 'check_database'), patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    result = h.main(args, support=events)
                self.assertEqual(result, 2)
                self.assertIn(expected, '\n'.join(events))
                self.assertNotIn('Private', '\n'.join(events))
                self.assertNotIn(str(self.base), '\n'.join(events))

    def test_changed_character_rules_only_stage_affected_character(self):
        (self.root / 'mod.ini').unlink()
        for name, value in [('A', '11111111'), ('B', '22222222')]:
            (self.root / name).mkdir()
            (self.root / name / 'mod.ini').write_text(f'[TextureOverrideComponent0]\nhash = {value}\n')
        db = self.base / 'data/moonholder.json'
        db.parent.mkdir()
        content = {'characters': {'HeroA': {'main_hashes': [{'new': '11111111'}]},
                                  'HeroB': {'main_hashes': [{'new': '22222222'}]}}}
        db.write_text(json.dumps(content))
        staged = []
        def upstream(command, cwd, destination):
            stage = Path(command[command.index('--path') + 1])
            staged.append({p.parent.name for p in stage.rglob('mod.ini')})
            return 0, [{'event': 'finish', 'success': True}]
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', side_effect=upstream):
            self.cached_run()
            content['characters']['HeroA']['skip_components'] = [7]
            db.write_text(json.dumps(content))
            self.cached_run()
            content['version'] = {'current_version': '3.8.0'}
            db.write_text(json.dumps(content))
            self.cached_run()
        self.assertEqual(staged, [{'A', 'B'}, {'A'}])

    def test_unknown_mod_invalidated_by_new_character_rule(self):
        db = {'characters': {'Hero': {'main_hashes': [{'new': '22222222'}]}}}
        old = h.mod_rule_signatures(self.root, db, {'.': {}})
        db['characters']['NewHero'] = {'main_hashes': [{'new': '11111111'}]}
        self.assertNotEqual(old, h.mod_rule_signatures(self.root, db, {'.': {}}))

    def test_database_check_304_and_daily_interval(self):
        database = self.base / 'database.json'
        raw = json.dumps({'characters': {'Hero': {'main_hashes': [{'new': '11111111'}]}}}).encode()
        database.write_bytes(raw)
        h.save_json(database.with_suffix('.source.json'), {'sha256': h.digest(raw), 'etag': 'test-etag'})
        error = h.urllib.error.HTTPError(h.DATABASE_URL, 304, 'Not Modified', {}, None)
        with patch.object(h.urllib.request, 'urlopen', side_effect=error) as request:
            h.check_database(database, now=100000)
            self.assertEqual(request.call_args[0][0].get_header('If-none-match'), 'test-etag')
            h.check_database(database, now=100001)
            self.assertEqual(request.call_count, 1)
        self.assertEqual(database.read_bytes(), raw)

    def test_database_offline_fallback_and_retry_delay(self):
        database = self.base / 'database.json'
        raw = json.dumps({'characters': {'Hero': {'main_hashes': [{'new': '11111111'}]}}}).encode()
        database.write_bytes(raw)
        with patch.object(h.urllib.request, 'urlopen', side_effect=OSError('offline')) as request:
            h.check_database(database, now=100000)
            h.check_database(database, now=100001)
            self.assertEqual(request.call_count, 1)
        self.assertEqual(database.read_bytes(), raw)
        with patch.object(h.urllib.request, 'urlopen', side_effect=OSError('offline')):
            with self.assertRaisesRegex(ValueError, 'no valid cache'):
                h.check_database(self.base / 'missing.json', now=100000)

    def test_download_validation_and_conditional_refresh(self):
        database = self.base / 'database.json'
        raw = json.dumps({'characters': {'Hero': {'main_hashes': [{'new': '11111111'}]}}}).encode()
        class Response:
            url = h.DATABASE_URL
            headers = {'ETag': 'new-etag'}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, size):
                return raw
        with patch.object(h.urllib.request, 'urlopen', return_value=Response()) as request:
            h.check_database(database, now=100000)
            self.assertEqual(database.read_bytes(), raw)
            h.check_database(database, now=100001, force=True)
            self.assertEqual(request.call_count, 2)
            self.assertEqual(request.call_args[1]['timeout'], 3)

    def test_preview4_cache_reprocesses_once_with_current_repair_rules(self):
        finish = (0, [{'event': 'finish', 'success': True}])
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', return_value=finish) as upstream:
            self.cached_run()
            path = self.base / 'data/processed-mods.json'
            saved = json.loads(path.read_bytes())
            saved['context'].pop('global_rules')
            saved['context'].pop('tool_version')
            saved['context']['logic'] = '0.3.0-preview.4'
            saved['context']['database'] = h.digest((self.base / 'data/moonholder.json').read_bytes())
            for record in saved['mods'].values():
                record.pop('rules')
            h.save_json(path, saved)
            self.cached_run()
            self.assertEqual(upstream.call_count, 2)
            rebuilt = json.loads(path.read_bytes())
            self.assertIn('rules', rebuilt['mods']['.'])
            self.assertEqual(rebuilt['context']['tool_version'], h.VERSION)
            self.cached_run()
            self.assertEqual(upstream.call_count, 2)

    def test_invalid_database_response_keeps_valid_cache(self):
        database = self.base / 'database.json'
        raw = json.dumps({'characters': {'Hero': {'main_hashes': [{'new': '11111111'}]}}}).encode()
        database.write_bytes(raw)
        class Response:
            url = h.DATABASE_URL
            headers = {}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, size):
                return b'<html>server error</html>'
        with patch.object(h.urllib.request, 'urlopen', return_value=Response()):
            h.check_database(database, now=100000)
        self.assertEqual(database.read_bytes(), raw)


PARTIAL_BEFORE = ('[TextureOverrideComponent0]\nhash = 11111111\nResource\\RabbitFX\\Diffuse = ref ResourceA\n'
                  'Resource\\RabbitFX\\Lightmap = ref ResourceB\nrun = CommandList\\RabbitFX\\SetTextures\n')
PARTIAL_AFTER = ('[TextureOverrideComponent0]\nhash = 11111111\nps-t[FilterA] = ref ResourceA\n'
                 'Resource\\RabbitFX\\Lightmap = ref ResourceB\nrun = CommandList\\RabbitFX\\SetTextures\n'
                 '[FilterA]\nmatch_dhash = 1\n')
FULL_AFTER = ('[TextureOverrideComponent0]\nhash = 11111111\nps-t[FilterA] = ref ResourceA\n'
              'ps-t[FilterB] = ref ResourceB\n[FilterA]\nmatch_dhash = 1\n[FilterB]\nmatch_dhash = 2\n')


class PartialDhashTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'Mods'
        for name in ['A', 'B']:
            (self.root / name).mkdir(parents=True)
            (self.root / name / 'mod.ini').write_text(PARTIAL_BEFORE, newline='\n')

    def test_detects_only_blocks_that_keep_rabbitfx_with_fewer_textures(self):
        self.assertTrue(h.partial_dhash(PARTIAL_BEFORE, PARTIAL_AFTER))
        self.assertFalse(h.partial_dhash(PARTIAL_BEFORE, FULL_AFTER))
        self.assertFalse(h.partial_dhash(PARTIAL_BEFORE, PARTIAL_BEFORE))
        self.assertFalse(h.partial_dhash(PARTIAL_AFTER, PARTIAL_AFTER))

    def test_partially_converted_mod_is_repaired_again_without_dhash(self):
        calls = []
        def upstream(command, cwd, destination):
            stage = Path(command[command.index('--path') + 1])
            plain = '--no-dhash' in command
            calls.append((plain, {p.parent.name for p in stage.rglob('mod.ini')}))
            for path in stage.rglob('mod.ini'):
                if plain:
                    path.write_text(PARTIAL_BEFORE.replace('11111111', '22222222'), newline='\n')
                    (path.parent / 'plain.png').write_bytes(b'plain')
                else:
                    path.write_text(PARTIAL_AFTER if path.parent.name == 'A' else FULL_AFTER, newline='\n')
                    (path.parent / 'converted.png').write_bytes(b'converted')
            return 0, [{'event': 'finish', 'success': True}]
        db = self.base / 'data/moonholder.json'
        db.parent.mkdir()
        db.write_text(json.dumps({'characters': {'Test': {'main_hashes': [{'new': '11111111'}]}}}))
        (self.base / '.runtime').mkdir()
        support = []
        with patch.object(h, 'moonholder_cli', return_value=self.base / 'cli.exe'), patch.object(h, 'run_moonholder', side_effect=upstream), \
                contextlib.redirect_stdout(io.StringIO()):
            h.full_run(self.root, db, self.base / 'backups', self.base / 'reports', support=support)
        self.assertEqual(calls, [(False, {'A', 'B'}), (True, {'A'})])
        self.assertEqual((self.root / 'A/mod.ini').read_text(), PARTIAL_BEFORE.replace('11111111', '22222222'))
        self.assertEqual((self.root / 'B/mod.ini').read_text(), FULL_AFTER)
        self.assertEqual(sorted(p.name for p in self.root.rglob('*.png')), ['converted.png', 'plain.png'])
        self.assertTrue((self.root / 'A/plain.png').is_file() and (self.root / 'B/converted.png').is_file())
        self.assertIn('dHash conversion was incomplete for 1 mod folder(s); their texture bindings were kept.', support)

    def write_journal(self, tool='0.4.2'):
        run = self.base / 'backups' / 'run'
        run.mkdir(parents=True)
        entries = []
        for index, (name, after) in enumerate([('A/mod.ini', PARTIAL_AFTER), ('A/Blend.buf', 'new blend'), ('B/mod.ini', FULL_AFTER)]):
            target = self.root / name
            before = target.read_bytes() if target.exists() else b'old blend'
            (run / f'{index:04d}.bak').write_bytes(before)
            target.write_text(after, newline='\n')
            entries.append({'path': name, 'backup': f'{index:04d}.bak', 'before': h.digest(before), 'after': h.digest(target.read_bytes())})
        (run / 'journal.json').write_text(json.dumps({'format': 2, 'tool': tool, 'root': str(self.root), 'entries': entries}))

    def test_mod_left_partial_by_042_is_restored_whole_from_its_backup(self):
        self.write_journal()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(h.restore_partial_dhash(self.root, self.base / 'backups'), ['A'])
        self.assertEqual((self.root / 'A/mod.ini').read_text(), PARTIAL_BEFORE)
        self.assertEqual((self.root / 'A/Blend.buf').read_bytes(), b'old blend')
        self.assertEqual((self.root / 'B/mod.ini').read_text(), FULL_AFTER)
        self.assertEqual(h.restore_partial_dhash(self.root, self.base / 'backups'), [])

    def test_later_edits_and_other_versions_are_left_alone(self):
        self.write_journal()
        (self.root / 'A/Blend.buf').write_bytes(b'edited by user')
        self.assertEqual(h.restore_partial_dhash(self.root, self.base / 'backups'), [])
        self.assertEqual((self.root / 'A/mod.ini').read_text(), PARTIAL_AFTER)

    def test_journals_of_other_versions_are_ignored(self):
        self.write_journal(tool='0.4.1')
        self.assertEqual(h.restore_partial_dhash(self.root, self.base / 'backups'), [])
        self.assertEqual((self.root / 'A/mod.ini').read_text(), PARTIAL_AFTER)


class UpdateCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / 'data' / 'update-check.json'

    def response(self, body, url=None):
        class Response(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
        result = Response(body)
        result.url = url or h.RELEASE_NOTES_URL
        return result

    def test_newer_version_is_reported_and_cached_for_a_day(self):
        with patch.object(h, 'VERSION', '0.4.3'), \
                patch.object(h.urllib.request, 'urlopen', return_value=self.response(b'# Changelog\n\n## 0.4.4 - Fix\n\n## 0.4.3\n')) as urlopen:
            self.assertEqual(h.newer_version(self.state, now=1000), '0.4.4')
            self.assertEqual(h.newer_version(self.state, now=1000 + 86399), '0.4.4')
            self.assertEqual(urlopen.call_count, 1)
            h.newer_version(self.state, now=1000 + 86400)
            self.assertEqual(urlopen.call_count, 2)

    def test_same_or_older_version_is_not_reported(self):
        for body in (b'## 0.4.3 - Current\n', b'## 0.4.2\n', b'## 0.4.10\n'):
            with patch.object(h, 'VERSION', '0.4.10' if b'0.4.10' in body else '0.4.3'), \
                    patch.object(h.urllib.request, 'urlopen', return_value=self.response(body)):
                self.assertIsNone(h.newer_version(self.state, now=0))
            self.state.unlink()

    def test_version_numbers_compare_as_numbers(self):
        with patch.object(h, 'VERSION', '0.4.9'), \
                patch.object(h.urllib.request, 'urlopen', return_value=self.response(b'## 0.4.10\n')):
            self.assertEqual(h.newer_version(self.state, now=0), '0.4.10')

    def test_network_failure_redirect_and_bad_content_are_silent(self):
        cases = [OSError('offline'), self.response(b'## 9.9.9\n', url='https://example.com/CHANGELOG.md'), self.response(b'<html>not a changelog</html>')]
        for case in cases:
            with patch.object(h.urllib.request, 'urlopen', side_effect=[case]) as urlopen:
                self.assertIsNone(h.newer_version(self.state, now=0))
                self.assertIsNone(h.newer_version(self.state, now=3599))
                self.assertEqual(urlopen.call_count, 1)
            self.state.unlink()

    def test_corrupt_state_file_is_ignored(self):
        self.state.parent.mkdir(parents=True)
        self.state.write_text('{"latest": "9.9.9; rm", "next_check": "soon"}')
        with patch.object(h.urllib.request, 'urlopen', side_effect=OSError('offline')):
            self.assertIsNone(h.newer_version(self.state, now=0))
