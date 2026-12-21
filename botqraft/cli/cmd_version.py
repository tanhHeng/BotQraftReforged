from botqraft.constants.core_constant import VERSION


def show_version(*, quiet: bool = False) -> None:
    """Print the standalone BotQraft version.
    
    :param quiet: Whether to print only the version without the product name.
    """
    print(VERSION if quiet else 'BotQraft {}'.format(VERSION))
