"""Process entrypoint; imports no runtime services until a start is requested."""
import io
import sys


def _escape_unencodable_output() -> None:
    """Escape characters the stdout encoding lacks, unless the user chose another error handler."""
    if isinstance(sys.stdout, io.TextIOWrapper) and sys.stdout.errors == 'strict':
        sys.stdout.reconfigure(errors='backslashreplace')


def entrypoint() -> None:
    """Dispatch the process CLI and exit with its status, handling interruption and errors."""
    _escape_unencodable_output()
    from botqraft.cli.cli_entry import cli_dispatch
    try:
        status = cli_dispatch()
    except KeyboardInterrupt:
        status = 130
    except Exception as error:
        # Configuration deserialization sanitizes credentials before raising.
        print('BotQraft: {}'.format(error), file=sys.stderr)
        status = 1
    raise SystemExit(status)
