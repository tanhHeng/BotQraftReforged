"""Exercise console-only completion and cancellation against the local runtime."""
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document
from mcdreforged.executor.console_handler import CommandCompleter

from botqraft.bootstrap import initialize_environment
from botqraft.command.command_source import ConsoleSource
from botqraft.executor.console_handler import ConsoleHandler, ConsolePromptSession, ConsoleSuggestionProvider
from botqraft.runtime import Runtime
from botqraft.runtime_args import RuntimeArgs


class ConsoleCompletionTests(unittest.TestCase):
    def setUp(self):
        self.original_cwd = os.getcwd()
        self.directory = TemporaryDirectory(prefix='botqraft-console-test-')
        self.runtime = None
        self.addCleanup(self.cleanup_runtime)
        os.chdir(self.directory.name)
        args = RuntimeArgs()
        initialize_environment(args)
        self.runtime = Runtime(args)
        self.runtime.start_local()
        self.provider = ConsoleSuggestionProvider(self.runtime.command_manager)

    def cleanup_runtime(self):
        try:
            if self.runtime is not None:
                self.runtime.stop(interrupted=True)
                self.runtime.logger.unset_file()
        finally:
            os.chdir(self.original_cwd)
            self.directory.cleanup()

    def segments(self, command):
        return {suggestion.suggest_input for suggestion in self.provider.suggest(command)}

    def test_only_administration_root_and_subcommands_are_suggested(self):
        self.assertEqual(self.segments(''), {'/botqraft'})
        self.assertTrue({
            'help', 'pref', 'permission', 'plugin', 'reload', 'exit',
        }.issubset(self.segments('/botqraft ')))
        completions = list(CommandCompleter(self.provider).get_completions(
            Document('/botqraft he'), CompleteEvent(completion_requested=True),
        ))
        self.assertEqual([completion.text for completion in completions], ['/botqraft help'])
        self.assertNotIn('/jrrp', self.segments('/j'))

    def test_language_completion_tracks_current_loaded_languages(self):
        command = '/botqraft pref language set '
        self.assertEqual(self.segments(command), set(self.runtime.translation_manager.available_languages))
        self.runtime.translation_manager.available_languages.add('console_test_language')
        self.assertIn('console_test_language', self.segments(command))

    def test_plugin_completion_changes_after_load_and_unload(self):
        command = '/botqraft plugin reload '
        self.assertNotIn('console_fixture', self.segments(command))
        plugin_file = Path('plugins/console_fixture.py')
        plugin_file.write_text(
            "from pathlib import Path\n"
            "from botqraft.api.command import Literal\n"
            "PLUGIN_METADATA = {'id': 'console_fixture', 'version': '1.0.0'}\n"
            "def on_load(server, previous):\n"
            "    server.register_command(Literal('/jrrp').runs(lambda src: Path('business-command-ran').write_text('executed')))\n",
            encoding='utf8',
        )
        load = self.runtime.sync_task_executor.submit(
            lambda: self.runtime.plugin_manager.load_plugin(plugin_file)
        ).result(timeout=5)
        load.result(timeout=5)
        self.assertIn('console_fixture', self.segments(command))
        self.assertEqual(self.segments(''), {'/botqraft'})
        self.assertIsNotNone(self.runtime.plugin_manager.get_regular_plugin_from_id('console_fixture'))
        self.runtime.execute_console('/jrrp').result(timeout=5)
        self.assertFalse(Path('business-command-ran').exists())
        unload = self.runtime.sync_task_executor.submit(
            lambda: self.runtime.plugin_manager.unload_plugin(
                self.runtime.plugin_manager.get_regular_plugin_from_id('console_fixture')
            )
        ).result(timeout=5)
        unload.result(timeout=5)
        self.assertNotIn('console_fixture', self.segments(command))

    def test_public_command_apis_reject_console_source(self):
        source = ConsoleSource(self.runtime)
        for method in (self.runtime.command_manager.execute_command,
                       self.runtime.command_manager.suggest_command):
            with self.assertRaises(TypeError):
                method('/botqraft help', source)

    def test_advanced_stop_before_prompt_is_running_unblocks_input(self):
        handler = ConsoleHandler(self.runtime)
        entered = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        kit = handler.console_kit
        original_pre_run = kit._before_prompt

        def delayed_pre_run():
            entered.set()
            release.wait(timeout=5)
            original_pre_run()

        with patch.dict(os.environ, {'TERM': 'xterm-256color'}), create_pipe_input() as input_:
            with create_app_session(input=input_, output=DummyOutput()):
                kit.prompt_session = ConsolePromptSession(handler)
            kit.pt_enabled = True
            kit._before_prompt = delayed_pre_run

            def read_input():
                try:
                    kit.get_input()
                except EOFError:
                    finished.set()

            thread = threading.Thread(target=read_input, daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(timeout=5))
                handler.stop()
                release.set()
                self.assertTrue(finished.wait(timeout=2))
                thread.join(timeout=2)
                self.assertFalse(thread.is_alive())
            finally:
                handler.stop()
                release.set()
                thread.join(timeout=5)

    def test_bracketed_multiline_paste_returns_separate_commands(self):
        handler = ConsoleHandler(self.runtime)
        kit = handler.console_kit
        with patch.dict(os.environ, {'TERM': 'xterm-256color'}), create_pipe_input() as input_:
            with create_app_session(input=input_, output=DummyOutput()):
                kit.prompt_session = ConsolePromptSession(handler)
            kit.pt_enabled = True
            input_.send_text('\x1b[200~/botqraft help\n/botqraft pref language\x1b[201~\r')
            self.assertEqual(kit.get_input(), ['/botqraft help', '/botqraft pref language'])

    def test_basic_console_stop_does_not_wait_for_blocked_stdin(self):
        entered = threading.Event()
        release = threading.Event()

        class BlockingInput(io.StringIO):
            def readline(self, *args):
                entered.set()
                release.wait(timeout=5)
                return ''

        self.runtime.config.advanced_console = False
        handler = ConsoleHandler(self.runtime)
        with patch('sys.stdin', BlockingInput()):
            try:
                handler.start()
                self.assertTrue(entered.wait(timeout=5))
                handler.stop()
                handler.join(timeout=2)
                self.assertFalse(handler.get_thread().is_alive())
            finally:
                handler.stop()
                release.set()
                if handler.get_thread() is not None:
                    handler.join(timeout=5)
                reader = handler.console_kit._basic_reader
                if reader is not None:
                    reader.join(timeout=5)


if __name__ == '__main__':
    unittest.main()
