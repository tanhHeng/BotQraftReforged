"""Built-in administration commands using native MCDR nodes."""
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from mcdreforged.utils.string_utils import clean_minecraft_color_code
from typing import Any
from mcdreforged.command.builder.common import CommandContext
from mcdreforged.command.builder.nodes.basic import AbstractNode
from botqraft.plugin.si.plugin_server_interface import QQPluginServerInterface
from botqraft.message.qtext.text import QText, QMarkdown, QTextInput
from botqraft.constants.core_constant import VERSION
from botqraft.translation.translation_text import QQTranslationText
from botqraft.translation.translation_manager import TranslationParameter
from mcdreforged.command.builder.nodes.basic import Literal
from mcdreforged.command.builder.nodes.arguments import Text, QuotableText
from mcdreforged.permission.permission_level import PermissionLevel
from botqraft.command.command_source import QQCommandSource, ConsoleSource
from botqraft.message.user import User


def register(server: QQPluginServerInterface) -> Literal:
    """Register the built-in administration command tree.
    
    :param server: Bound interface of the built-in plugin.
    :return: Registered administration root.
    """
    runtime = server._runtime
    manager = runtime.permission_manager
    def tr(src: QQCommandSource | ConsoleSource, key: str, *args: TranslationParameter) -> str | QText | QMarkdown:
        """Translate validation feedback in the invoking source language.
        
        :param src: Invoking QQ or console source.
        :param key: BotQraft-relative translation key.
        :param args: Open translation formatting arguments.
        :return: Immediately localized validation feedback.
        """
        return runtime.translation_manager.tr('botqraft.' + key, *args, language=src.get_preference().language)

    def rtr(key: str, *args: TranslationParameter) -> QQTranslationText:
        """Create source-language-delayed BotQraft feedback.
        
        :param key: BotQraft-relative translation key.
        :param args: Open translation formatting arguments.
        :return: Translation evaluated by the reply recipient language.
        """
        return server.rtr('botqraft.' + key, *args)
    root = Literal('/botqraft')

    def allowed(src: QQCommandSource | ConsoleSource) -> bool:
        """Check access to administrative commands.
        
        :param src: Invoking QQ or console source.
        :return: Whether the source is console or a configured super administrator.
        """
        return isinstance(src, ConsoleSource) or manager.is_super_admin(src)
    def root_command(src: QQCommandSource | ConsoleSource) -> None:
        """Reply with the framework version and registered command help inputs.

        :param src: Invoking QQ or console source.
        :return: No value is returned.
        """
        message = QMarkdown(tr(src, 'help.version', VERSION))
        for help_ in runtime.plugin_manager.registry_storage.help_messages:
            if src.has_permission(help_.permission) and (not isinstance(src, QQCommandSource) or src.scene in help_.scope):
                description = help_.message
                if isinstance(description, dict):
                    from mcdreforged.utils.translation_utils import translate_from_dict
                    from mcdreforged.translation.language_fallback_handler import LanguageFallbackHandler
                    description = translate_from_dict(description, src.get_preference().language, fallback_handler=LanguageFallbackHandler.auto())
                description = runtime.translation_manager.evaluate(description, language=src.get_preference().language)
                message.append('\n', QTextInput(help_.prefix, show=help_.prefix), f' - {description}')
        src.reply(message)

    def help_command(src: QQCommandSource | ConsoleSource) -> None:
        """Reply with the built-in BotQraft command directory.

        :param src: Invoking QQ or console source.
        :return: No value is returned.
        """
        entries = (
            ('/botqraft help', 'help'),
            ('/botqraft perm', 'permission'),
            ('/botqraft plugin', 'plugin'),
            ('/botqraft pref', 'preference'),
            ('/botqraft reload', 'reload'),
            ('/botqraft diagnose time', 'diagnose'),
            ('/botqraft exit', 'exit'),
        )
        message = QMarkdown(tr(src, 'help.title'))
        for command, key in entries:
            message.append('\n', QTextInput(command, show=command), ' - ', tr(src, 'help.command.' + key))
        src.reply(message)
    root.runs(root_command)
    root.then(Literal('help').runs(help_command))

    def diagnose_time(src: QQCommandSource | ConsoleSource) -> None:
        """Show the latest platform timestamp observation without probing external clocks."""
        observation = runtime.sender.get_time_observation()
        if observation is None:
            src.reply(rtr('diagnose.time_empty'))
            return
        offset, observed_at, status = observation
        observed = datetime.fromtimestamp(observed_at, timezone.utc).isoformat(timespec='seconds')
        src.reply(rtr('diagnose.time', status, f'{offset:+.3f}', observed))

    diagnose = Literal('diagnose').requires(allowed)
    diagnose.then(Literal('time').runs(diagnose_time))
    root.then(diagnose)

    def choose_target(src: QQCommandSource | ConsoleSource, target: str | None, *,
                      group_ids: list[str], c2c: bool, global_scope: bool) -> User:
        scope_count = len(set(group_ids)) + c2c + global_scope
        if scope_count > 1:
            raise ValueError(tr(src, 'permission.scope_conflict'))
        group_id = group_ids[0] if group_ids else None
        role = None
        if isinstance(src, ConsoleSource):
            if not scope_count:
                raise ValueError(tr(src, 'permission.console_scope_required'))
            if not target:
                raise ValueError(tr(src, 'permission.console_user_required'))
        else:
            mentions = src.message_data.mentions or []
            if (target and mentions) or len(mentions) > 1:
                raise ValueError(tr(src, 'permission.ambiguity'))
            if not scope_count and src.scene == 'group':
                group_id = src.conversation
            if not target:
                if not mentions and src.scene == 'c2c' and group_id is None and not global_scope:
                    return src.user
                user = mentions[0] if mentions else src.user
                target = user.require_identity()
                if src.scene == 'group' and group_id == src.conversation:
                    role = user.member_role
        if global_scope:
            return User(id=target)
        if group_id is not None:
            return User(id=target, scene='group', group_openid=group_id, member_role=role)
        known = runtime.users.get_user(target)
        if known is None:
            raise ValueError(tr(src, 'permission.unknown_user'))
        return known

    def permission_action(src: QQCommandSource | ConsoleSource, ctx: CommandContext, *, action: str) -> None:
        # Redirects can match flags on either side of the target. requires() only sees a context copy.
        c2c = any(isinstance(node, Literal) and '--c2c' in node.literals for node in ctx.node_path)
        global_scope = any(isinstance(node, Literal) and '--global' in node.literals for node in ctx.node_path)
        try:
            target = choose_target(src, ctx.get('target'), group_ids=ctx.get('group_id', []),
                                   c2c=c2c, global_scope=global_scope)
            if action == 'set':
                level = PermissionLevel.from_value(ctx['level'])
                manager.set_permission(target, level, global_scope=global_scope)
                src.reply(rtr('permission.set', target.id, level.name))
            elif action == 'remove':
                manager.remove_permission(target, global_scope=global_scope)
                src.reply(rtr('permission.remove', target.id))
            else:
                if global_scope:
                    level = manager.get_player_permission_level(manager.encode_key(target, global_scope=True), auto_add=False)
                    src.reply(rtr('permission.query_global', target.id, level))
                else:
                    src.reply(rtr('permission.query', target.id, manager.get_permission(target)))
        except (ValueError, TypeError, KeyError) as error:
            src.reply(str(error))

    def scopes(node: AbstractNode, action: str) -> AbstractNode:
        """Attach supported permission scope flags to an argument node.
        
        :param node: Permission operation node.
        :param action: Permission operation to perform.
        :return: The operation node with scope branches registered.
        """
        node.runs(partial(permission_action, action=action))
        node.then(Literal({'-g', '--global'}).redirects(node))
        node.then(Literal('--c2c').redirects(node))
        group = Literal('--group')
        group.then(Text('group_id', accumulate=True).redirects(node))
        node.then(group)
        return node

    perm = Literal({'permission', 'perm'}).requires(allowed)
    perm.runs(lambda src: src.reply('permission list [level] | set <id> <level> | query [id] | remove <id>; --group <id> / --c2c / -g'))
    def list_permission(src: QQCommandSource | ConsoleSource, ctx: CommandContext | dict[str, Any]) -> None:
        """Reply with users belonging to the selected permission levels.
        
        :param src: Invoking QQ or console source.
        :param ctx: Optional permission level argument.
        :return: No value is returned.
        """
        levels = [PermissionLevel.from_value(ctx['level'])] if 'level' in ctx else PermissionLevel.INSTANCES
        src.reply('\n'.join(f'{lv.name}: {manager.get_permission_group_list(lv.name)}' for lv in levels))
    perm.then(Literal('list').runs(lambda src: list_permission(src, {})).then(Text('level').runs(list_permission)))
    for action, aliases in [('set', {'set'}), ('query', {'query', 'q'}), ('remove', {'remove', 'rm'})]:
        branch = Literal(aliases)
        if action == 'set':
            branch.then(scopes(Text('level'), action))
            target_node = Text('target')
            target_node.then(scopes(Text('level'), action))
            branch.then(target_node)
        else:
            scopes(branch, action)
            branch.then(scopes(Text('target'), action))
        perm.then(branch)
    root.then(perm)

    pref = Literal({'preference', 'pref'})
    def show_pref(src: QQCommandSource | ConsoleSource) -> None:
        """Reply with the active language and available languages.
        
        :param src: Invoking QQ or console source.
        :return: No value is returned.
        """
        src.reply(rtr('preference.language', runtime.preference_manager.get_preference(src).language) + '; available: ' + ', '.join(sorted(runtime.translation_manager.available_languages)))
    pref.runs(show_pref).then(Literal('list').runs(show_pref))
    language = Literal('language').runs(show_pref)
    def set_language(src: QQCommandSource | ConsoleSource, value: str | None) -> None:
        """Persist a selected source language or reset to runtime language.
        
        :param src: Invoking QQ or console source.
        :param value: Requested language, or None to reset.
        :return: No value is returned.
        """
        if value is None:
            value = runtime.get_language()
        if value not in runtime.translation_manager.available_languages:
            src.reply(rtr('preference.invalid_language', value))
            return
        item = runtime.preference_manager.get_preference(src)
        item.language = value
        runtime.preference_manager.set_preference(src, item)
        src.reply(rtr('preference.set', value))
    language.then(Literal('set').then(QuotableText('value').suggests(lambda: runtime.translation_manager.available_languages).runs(lambda src, ctx: set_language(src, ctx['value']))))
    language.then(Literal('reset').runs(lambda src: set_language(src, None)))
    pref.then(language)
    root.then(pref)

    plugin = Literal('plugin').requires(allowed)
    def list_plugins(src: QQCommandSource | ConsoleSource) -> None:
        """Reply once with loaded, disabled and unloaded plugin groups.
        
        :param src: Invoking QQ or console source.
        :return: No value is returned.
        """
        current_plugins = list(runtime.plugin_manager.get_all_plugins())
        disabled_plugins = server.get_disabled_plugin_list()
        unloaded_plugins = server.get_unloaded_plugin_list()
        message = server.rtr('mcdreforged.mcdr_command.list_plugin.info_loaded_plugin', len(current_plugins))
        for current in current_plugins:
            message.append(f'\n- {current.get_metadata().name} ({current.get_identifier()})')
        message.append('\n', server.rtr('mcdreforged.mcdr_command.list_plugin.info_disabled_plugin', len(disabled_plugins)))
        for file_path in disabled_plugins:
            message.append(f'\n- {Path(file_path).name}')
        message.append('\n', server.rtr('mcdreforged.mcdr_command.list_plugin.info_not_loaded_plugin', len(unloaded_plugins)))
        for file_path in unloaded_plugins:
            message.append(f'\n- {Path(file_path).name}')
        evaluated = runtime.translation_manager.evaluate(message, language=src.get_preference().language)
        src.reply(QText(clean_minecraft_color_code(evaluated.to_plain_text())))

    plugin.then(Literal('list').runs(list_plugins))
    for action in ('load', 'unload', 'reload'):
        def operate(src: QQCommandSource | ConsoleSource, ctx: CommandContext, *, action: str) -> None:
            """Apply a native plugin operation and reply with its result.
            
            :param src: Invoking QQ or console source.
            :param ctx: Parsed plugin identifier or path.
            :param action: Native plugin operation to invoke.
            :return: No value is returned.
            """
            result = getattr(server, action + '_plugin')(ctx['plugin'])
            src.reply(f'plugin {action}: {result}')
        argument = QuotableText('plugin')
        if action in ('unload', 'reload'):
            argument.suggests(server.get_plugin_list)
        plugin.then(Literal(action).then(argument.runs(partial(operate, action=action))))
    plugin.then(Literal('refresh').runs(lambda src: server.refresh_all_plugins()))
    root.then(plugin)

    reload_node = Literal('reload').requires(allowed)
    def reload_part(src: QQCommandSource | ConsoleSource, *, part: str) -> None:
        """Reload the selected administration configuration component.
        
        :param src: Invoking QQ or console source.
        :param part: Configuration, permission or preference component.
        :return: No value is returned.
        """
        if part == 'config':
            runtime.load_config(log=True)
        elif part == 'permission':
            runtime.permission_manager.load_permission_file(allowed_missing_file=False)
        else:
            runtime.preference_manager.load_preferences()
        src.reply(rtr('reload.' + part))
    for part in ('config', 'permission', 'preference'):
        reload_node.then(Literal(part).runs(partial(reload_part, part=part)))
    root.then(reload_node)
    root.then(Literal('exit').requires(allowed).runs(lambda src: runtime.exit()))
    server.register_command(root)
    server.register_help_message('/botqraft', server.rtr('botqraft.help.description'))
    runtime.builtin_command_root = root
    return root
