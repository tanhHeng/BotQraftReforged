"""QQ plugin filenames; native archive contents and requirements formats are unchanged."""
from mcdreforged.constants.plugin_constant import (
    DISABLED_PLUGIN_FILE_SUFFIX,
    PLUGIN_CONFIG_DIRECTORY,
    PLUGIN_METADATA_SCHEMA_VERSION,
    PLUGIN_REQUIREMENTS_FILE,
    PLUGIN_TRANSLATION_FILES_PATH,
    SOLO_PLUGIN_FILE_SUFFIX,
)
from botqraft.constants.core_constant import VERSION

BOTQRAFT_PLUGIN_ID = 'botqraft'
BOTQRAFT_PLUGIN_VERSION = VERSION
PLUGIN_META_FILE = 'botqraft.plugin.json'
# The packer appends the first suffix to archive names without a supported one.
PACKED_PLUGIN_FILE_SUFFIXES = ('.botqraft', '.pyz')
