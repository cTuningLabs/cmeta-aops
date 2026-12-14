"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

set-ai-gateway - login or a gateway for an AI harness (README.md). The dependency of run-claude, run-codex,
run-opencode and run-ai: it makes the choice - the flag, the project's _desc.yaml, this machine's config, else the
tool's own login - and, for a gateway, asks the ai.gateway category what the harness needs (the environment, the
extra words, the model). Never cached: a key passes through its result, into the environment of the harness only.
"""

import re

from task_c36be4b9314a45e0.api.ctask import InitCTask

CONFIG_CATEGORY = 'config,cc6bfe174be847ed'
CONFIG_ARTIFACT = 'default'
GATEWAY_CATEGORY = 'ai.gateway,ae1ae632e0ec4f75'

# the keys of config::default: the general default, the gateway it means, and one per harness (login | <alias>)
CONFIG_ON = 'run_ai_gateway'
CONFIG_NAME = 'run_ai_gateway_name'
CONFIG_HARNESS = 'run_ai_gateway_'

LOGIN = 'login'
TRUE_WORDS = ('true', 'yes', 'on', '1')


def _truthy(v):
    return v is True or str(v).strip().lower() in TRUE_WORDS


def _bare(v):
    """A flag given without a value (-gw): True from the CLI, or an empty word."""
    return v is True or str(v).strip().lower() in ('', 'true')


class CTask(InitCTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    def _config(self):
        """The keys of config::default (cx config set default --meta.run_ai_gateway=true ...), or {}."""
        try:
            r = self.cm.access({'category': CONFIG_CATEGORY, 'command': 'read', 'arg1': CONFIG_ARTIFACT, 'con': False})
            cfg = r.get('config_cmeta', {}) if r.get('return', 1) == 0 else {}
            return cfg if isinstance(cfg, dict) else {}
        except Exception:
            return {}

    def _found(self, name):
        """A gateway name as it is kept or given (alias,UID, or an alias) -> (its alias of today, its UID) through the
        ai.gateway category (found by the UID when the name carries one), or None when it names no gateway here -
        or more than one, or another gateway than the UID it carries."""
        try:
            r = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'list', 'arg1': name, 'con': False})
        except Exception:
            return None
        rows = (r.get('gateways') or []) if r.get('return', 1) == 0 else []
        if len(rows) != 1 or not rows[0].get('alias') or not rows[0].get('uid'):
            return None
        uid = str(name).rpartition(',')[2].strip().lower() if ',' in str(name) else ''
        if re.fullmatch(r'[0-9a-f]{16}', uid) and uid != str(rows[0]['uid']).lower():
            return None
        return rows[0]['alias'], rows[0]['uid']

    def choose(self, harness, gateway = '', gw = '', ln = False, project = '', recorded = ''):
        """-> (the gateway alias or 'login', how it was chosen, an error or ''). The order: a flag, what the project
        ran with last ("recorded": run-ai keeps it in the project's run_ai_config), what the project declares
        ("project": its ai_gateway), this machine's config, else the tool's own login."""
        harness = str(harness or '').strip().lower()
        named = str(gateway or '').strip()
        asked = gw not in (None, False, '', 'False', 'false')
        if ln:
            # two flags that say opposite things are not guessed at: -ln used to win without a word
            if asked or (named and named.lower() != LOGIN):
                return '', '', '-ln (the tool\'s own login) and -gw / --gateway (a gateway) were both given: one of them'
            return LOGIN, 'the flag -ln', ''
        if not named and asked:
            named = '' if _bare(gw) else str(gw).strip()
            if not named:
                cfg = self._config()
                named = str(cfg.get(CONFIG_NAME) or '').strip()
                if not named:
                    return '', '', '-gw asks for the configured gateway, but config::default has no %s (cx config set default --meta.%s=<alias>)' % (CONFIG_NAME, CONFIG_NAME)
                return named, 'the flag -gw (config %s)' % CONFIG_NAME, ''
        if named:
            return (LOGIN if named.lower() == LOGIN else named), 'the flag --gateway', ''
        if str(recorded or '').strip():
            # what this project ran with last: kept until a flag says otherwise, whatever the config says by now
            r = str(recorded).strip()
            return (LOGIN if r.lower() == LOGIN else r), "the project's run_ai_config (its last run; -ln or -gw=<alias> changes it)", ''
        if str(project or '').strip():
            p = str(project).strip()
            return (LOGIN if p.lower() == LOGIN else p), "the project's _desc.yaml (ai_gateway)", ''
        cfg = self._config()
        if harness and cfg.get(CONFIG_HARNESS + harness):
            v = str(cfg[CONFIG_HARNESS + harness]).strip()
            return (LOGIN if v.lower() == LOGIN else v), 'config %s%s' % (CONFIG_HARNESS, harness), ''
        if _truthy(cfg.get(CONFIG_ON)):
            name = str(cfg.get(CONFIG_NAME) or '').strip()
            if not name:
                return '', '', 'config::default has %s on but no %s (cx config set default --meta.%s=<alias>)' % (CONFIG_ON, CONFIG_NAME, CONFIG_NAME)
            return name, 'config %s' % CONFIG_ON, ''
        return LOGIN, 'the default', ''

    def run(self,
            ctx: dict,
            harness: str = '',      # claude | codex | opencode | ... (the caller's name)
            gateway: str = '',      # an ai.gateway alias, or "login" (the tool's own account); empty: the project, the config, else login
            gw: str = '',           # the configured gateway (bare -gw), or an alias (-gw=<alias>)
            ln: bool = False,       # the tool's own login, whatever the config says (-ln)
            project: str = '',      # what the project's _desc.yaml says (ai_gateway: <alias> | login) - run-ai passes it
            recorded: str = '',     # what the project ran with last (run_ai_config.gateway of its _desc.yaml: <alias> | login) - run-ai passes it
            model: str = '',        # the model the caller wants (empty: the gateway's default for this harness)
            connect: bool = True,   # for a gateway: also what the harness needs (environment, words, model); off = the choice only
    ):
        """
        Login or a gateway for an AI harness: the choice (flag > what the project ran with last > what its
        _desc.yaml declares > config::default run_ai_gateway_<harness> > run_ai_gateway + run_ai_gateway_name >
        login), then, for a gateway, what the harness needs from the ai.gateway category.

            cx task run set-ai-gateway --harness=claude                    # the choice this machine makes, and the environment it means
            cx task run set-ai-gateway --harness=codex -gw                 # the configured gateway
            cx task run set-ai-gateway --harness=opencode --gateway=llama-cpp-local --connect-
        """
        con = ctx['control'].get('con', False)
        harness = str(harness or '').strip().lower()
        choice, how, err = self.choose(harness, gateway, gw, ln, project, recorded)
        if err:
            return self.cm.error(err)
        out = {'return': 0, 'harness': harness, 'gateway': choice, 'how': how}

        # this machine's general default (run_ai_gateway), not a choice made for this run, project or harness: run-ai
        # runs a harness without gateway support on its own login then
        if how == 'config %s' % CONFIG_ON:
            out['general'] = True
        if choice == LOGIN or not connect:
            if choice != LOGIN:
                # a gateway kept as alias,UID (config::default, a project's run_ai_config - 2026-12-14) is found by its
                # UID: the answer names it as it is called today ('gateway') and as it is kept ('gateway_ref'); one
                # that names no gateway here is given as it is written (the caller says so)
                found = self._found(choice)
                if found:
                    out.update(gateway=found[0], gateway_ref='%s,%s' % found)
                    choice = found[0]
            if con:
                print('AI gateway: %s (%s)' % (choice, how))
            return out
        if not harness:
            return self.cm.error('--harness=<claude|codex|opencode> is needed to connect to the gateway "%s"' % choice)
        r = self.cm.access({'category': GATEWAY_CATEGORY, 'command': 'connect', 'arg1': choice, 'harness': harness,
                            'model': model, 'con': False})
        if r.get('return', 1) > 0:
            return self.cm.error('gateway "%s" for %s: %s' % (choice, harness, r.get('error', 'cannot connect')))
        # the gateway as it is called today (connect found it by the UID of an alias,UID), and as it is kept
        if r.get('gateway'):
            choice = out['gateway'] = r['gateway']
            if r.get('uid'):
                out['gateway_ref'] = '%s,%s' % (r['gateway'], r['uid'])
        # own_login: the gateway is a pass-through for the harness's own account - a login run in all but its address
        for k in ('env', 'args', 'model', 'wire', 'notes', 'opencode_config', 'claude_settings', 'base_url', 'provided_by',
                  'own_login'):
            if k in r:
                out[k] = r[k]
        if con:
            print('AI gateway: %s (%s) - the %s wire of %s; model %s' % (choice, how, out.get('wire', ''), out.get('base_url', ''),
                                                                       out.get('model') or 'the harness decides'))
            print('  environment: ' + (', '.join(sorted(out.get('env') or {})) or 'nothing'))
            if out.get('args'):
                print('  words: ' + ' '.join(out['args']))
            if out.get('claude_settings'):
                print('  claude settings: ' + ', '.join(sorted(out['claude_settings'])))
            for n in out.get('notes') or []:
                print('  note: ' + n)
        return out
