"""Install local hooks. Only explicitly merge supported, shared user settings."""

import hashlib
import json
import os
import stat
import tempfile
import uuid
from pathlib import Path

from . import __version__
from .assistants import PROVIDERS, inspect_file, integration_order, provider_id
from .providers import PHASES
from .rollouts import private_file
from .tracker import require

# Trust only known complete files, never a plugin's editable version comment.
PLUGIN_VERSIONS = {
    "7a444ac27c8d6ed2255a5e86ceb22791d1b3618b0dfbf043234fef6bc4b9f776": "0.6.0",
    "ba34b8abc8d7072b7b0ab2ebe3f978eef2b811fbede15dd50b9e2d33b65a083e": "0.5.1.dev96",
    "b049e7c9d4150ef2b51b0c2ffe0f54e6f1745c7af62d5047e602725a2baf188d": "0.5.1.dev95",
    "38307794d3fdded73279c934e0407bb8b48f648cb80441deebd275e601a61312": "0.5.1.dev94",
    "cddc7300b9fff96f74513886893194e66c17c97a3ce24ed47cc81d146f5bf2c7": "0.5.1.dev93",
    "5a0eb7a3f95955ac4bf127f292cb2af21b28533a21e391bba2002a4cba8e679f": "0.5.1.dev92",
    "cc6989c51c9d6589bbf7fe7bfd2fb4fe6dfdaefa4efa501f3ebd132a2e624875": "0.5.1.dev91",
    "258cfc19149b75358bf2cba1f67ccaea99b7bc88f3378927738b6e2555e9e4ae": "0.5.1.dev90",
    "930348bbacc83e3802eac14a57d6b527e1303499043ca060f7c92ac0fd3c937e": "0.5.1.dev89",
    "e54ed8c96328655b36ea3b998ae8d12ce2893c5e58c28091bfa5eb0be9a0267d": "0.5.1.dev88",
    "841a16bb2521417a60591d860d6ac36060528e72585dd4701881db4abcd6a4b4": "0.5.1.dev87",
    "84a732ad1dfecd9552a99d56f80da9e758142a3894213ba6492cd647658e691c": "0.5.1.dev86",
    "4646c1100c4222d6fb3897b5797dc2b710077362946493e93112d6ee5e7f9127": "0.5.1.dev85",
    "3d5f353cda20739d00adf207ed7ba94ce7c26a455ed0002f6d3b0651d172b24b": "0.5.1.dev84",
    "c9fbde4824d3afbe25277e7e405edc149ed5953db431b863790e586b2840e47c": "0.5.1.dev83",
    "65a7ed4f524545afac52c35bb274ef5d73ae0915f70da934bd706c87f01dc812": "0.5.1.dev82",
    "d9de7d473f11bed1227c4464cbeb864329efb9f40f4a16dacbed5baba3b15ed2": "0.5.1.dev81",
    "19f18013dc6450d9fca486a60ce4c0b5857f9d8b2516d6d4a734bcf42a2e4f81": "0.5.1.dev80",
    "2fc6f228ffcbc3dd01a630d26855db03eedc746df8cf89cb8ca498a527d4623d": "0.5.1.dev79",
    "67d82283e0a39ea4ba29d5f72a9ace987a9e96d32406af5254b6a5d7b50655c7": "0.5.1.dev78",
    "6e736c5864f9dfd0278644b2dbe019725134f58c4034da76774fd5a67a9b6566": "0.5.1.dev77",
    "4d565ce03812423f10cead67f29e6b1cdea1500bb34adf8b42f3259aabcc9d55": "0.5.1.dev76",
    "28b10eeee1500a8f9259a85d47111d4412d5922a81463fc4b72fe478c5908835": "0.5.1.dev75",
    "d7766f6ae8ff65e42f2f1159f0675fa813262bd6e637e776baf8cc4d09fe130a": "0.5.1.dev74",
    "6956739b50f83269d8fd30b78299dd2f2de9861d55352e8c53f0db0e5f3c6b85": "0.5.1.dev73",
    "dc68aa4d72c4c528f2e737b7f890709645a546cdaa8d2c94d4cd95a72db92d38": "0.5.1.dev72",
    "4e0453af55b7dac9046d72bc4edda2ee6279ad0714e21c1888719cb0eb97edcc": "0.5.1.dev71",
    "edfa9bf6892e4319d5db0dfe9b184b73992fd2cd7d6ba0c6e5be0bb1f939494b": "0.5.1.dev70",
    "7354a24e939ddc34cd74550094a000493504c498ff8697bc81d6bfaf27f9346d": "0.5.1.dev69",
    "372d125754f3f90f677f90b320469802080d6bd0d8237de7e36408670c67149a": "0.5.1.dev68",
    "b58f6c1e0d9588c1c19e6834a5f1f162075d188cbd734cbba94d0d12284e7a16": "0.5.1.dev67",
    "12e808c0f7cba88ab7f37aaae3a38f1b5e189d8278143dfa5f914ffff0ba07ec": "0.5.1.dev66",
    "cfd3caab2d854fbf8831081fd0ae78812fa262bda53585ed9bbb00925015deaf": "0.5.1.dev65",
    "5b543155e17ab8f4822225fc8f5f074d403065d37fb1eca2823d8db7f961a0cb": "0.5.1.dev64",
    "ac7e54453fda587053db49da83d22dfb7baa7e98084dd8c0e651805147c1d0d2": "0.5.1.dev63",
    "be6f26984e79e1aa36b18cf92e23cb3ee2a33eb36dc70c3ed1d5b36f6c91e2ad": "0.5.1.dev62",
    "6891cb709351fb1c80ce8d8875780187f0f35eeaec5fc3ee2c20b89cb39bcf41": "0.5.1.dev61",
    "3c3043207a9a1fcaf0c05d2f76234cfcc50facc8e4530be98a4044f0f1d5b3bc": "0.5.1.dev60",
    "76b18dcc6b4a06989b78b3f1f1ad85794ea678cd1313027c999ba71168feca0d": "0.5.1.dev59",
    "a97823cca56d60155c9629114af2f4c39be1eecd88054fe262ca42058cecbd37": "0.5.1.dev58",
    "3eb6a77987111ad9429df9431c5816233d480bc275cd0a1b1020d562848c75a1": "0.5.1.dev57",
    "f4910e2d685c919def5aa2a60a17220e8558f06ec7d97888c0eb0cecbee7ad3d": "0.5.1.dev56",
    "fe8f84e4ceac4cb0c819b3a4d34f9fd684736f0cfe6c0ed794dc37565f56a2ce": "0.5.1.dev55",
    "71556112f4c101a5f6b1aa083be715ce9d0ae5e152e9c9e836e1711ce597f855": "0.5.1.dev54",
    "6b9a8e70dc795f823464de0683e4924633e7dc7f09423639e23111a82249f2d0": "0.5.1.dev53",
    "f5bd813c89ed5ba19b9ae798a1ea224977a45e667d137f83ffe3e1d2d1dc7887": "0.5.1.dev52",
    "38e127faafbfc0c2061fc128b7c9973fd0c04929119a12a69e6f548a0b004b76": "0.5.1.dev51",
    "e94bb5ffdf265bbea72e8c78b847bdc0a2d589987144583b74a58a071241a33f": "0.5.1.dev50",
    "40b9c40e4305e61cc2cec30a9aaaf6dace238211d30b5a9880fb7bba7e9232d3": "0.5.1.dev49",
    "0185f7375af59228822b6b25049eccf360386ff56255a1349b773b3cbdd8f7b0": "0.5.1.dev48",
    "8edb39e5707228c84990586173d4d54de941e1f406adf0ef4e1ad5bfa3da20d1": "0.5.1.dev47",
    "338c7370a0165d9f631d240a4da87ae13397c735744e13a477953ec343cbcf5c": "0.5.1.dev46",
    "adb0de59fab94e133426e39b40a3de61cd536229d6068b5fb1ed1fcc06992979": "0.5.1.dev45",
    "18a52da4b7f0c6e27b27c2c1af89ab5c890f02409517df8764cae0369dd14d42": "0.5.1.dev44",
    "1251461596704800fc2da5293e99ea068567e777d5c2740e9c8b1b077042c535": "0.5.1.dev43",
    "2a4881d8c3a22dc51bea594fc326a4d81f47d8c8532b0c9ad33bc630f4f58406": "0.5.1.dev42",
    "a9052d53d80dc53202ae5f402600eb067d22c392d575780e83fbbdb0100e6ce9": "0.5.1.dev41",
    "ffce55a22525690bf59bea93b9e5cccffb2127f2af0c0551b23d76e3052d6c3e": "0.5.1.dev40",
    "2a18db6eeb8e735fb35adc94d77555587bae0e9cc305f50706645a05276143ff": "0.5.1.dev39",
    "c4a33d37373ee47f0fb8eb4b80ada3c38369661421391b6e4c4e1afedadc8c39": "0.5.1.dev38",
    "c76796df7e04eef1b43f7f96f796bd721ff99f753bcc096d32bfd809dda1b3b6": "0.5.1.dev37",
    "1ec964ae0808df934738ef720831de7e074d165f4989e9db72ed382530fba6cb": "0.5.1.dev36",
    "f2a097b3228c9745c30fab35cdd0f8d388fd587b22d3c74e6cb155f536634a43": "0.5.1.dev35",
    "9b497bc49ceb11845c290375249f3758b9d49a9754dea46e46ee23870e840088": "0.5.1.dev34",
    "afa24448ac77ca1dc24fd2129e922350a1b3ef36421ade53df9a0f40eed6caed": "0.5.1.dev33",
    "488123f6f6b5cde421db6b4e907a9e190c78682a943417eed63305975c8434df": "0.5.1.dev32",
    "48097856e6a797ec351ad3712375ad762ed491acf90b21b7083c00e106a3fb69": "0.5.1.dev31",
    "a9470f10b72a717a99bc86b64dd882cb64cb1ab1ba893564c86d5b1c984e8cf2": "0.5.1.dev30",
    "b4de0ee2fd6c788e0f40940397a6057d3aaed3e152601a9c1edb95de194b3bd1": "0.5.1.dev29",
    "7924cc06bbb8c36460a4ec668e611d347db8b235f546cd8d8e9c5efc76c7bd54": "0.5.1.dev28",
    "1e625dfad475bc0eb82c72b1380aa449aadb768bca757a42f173d23e450b8e26": "0.5.1.dev27",
    "b6530fd067a3d6e1f5b849664b0b75e086a5b1f6c4b8c8a3e4d6a7693fcc3671": "0.5.1.dev26",
    "fecea79d890f73e7f94b23c76363347b57efc60533331aebfe71cbaab1f831de": "0.5.1.dev25",
    "11732b0400fac08af4d6941a95ebfbcaef1bda3b550225cda211a1030ffa1d02": "0.5.1.dev24",
    "a4c7c8d212b4c06d3762581fb0b070bad417d984f81ffce52e47e72c27246246": "0.5.1.dev23",
    "59b39ce1cbc9709ac58e3282242f0495749b78601c583f1edf4a3547adc517f4": "0.5.1.dev22",
    "ac0f5176cde79b860a26c64e6cc87dc80806e10b8cbada3d2fbcc4eb82c4afa4": "0.5.1.dev21",
    "94827f6ad750eb583fd9bd99195a6d5026e2e4da7ce214bd21ace2e986072a9a": "0.5.1.dev20",
    "7878d64c33330c4114e4377881ff36629be9487509d719be9f8d5943299ad02d": "0.5.1.dev19",
    "b33335ba46e93fcc6d0de897d9883b9343050effd8e74858ae86491dc2d296e7": "0.5.1.dev18",
    "28762d0dfc5bc0882fa99b6dfe9a36cc00d1881b7b07d65d98b0c55c97a51e15": "0.5.1.dev17",
    "730b31ab876c52c74108320420e38ef9e7ce139190b438f476bfe8903b5b4780": "0.5.1.dev16",
    "b6eacc902e7ff6f484c4dfb82605deef62676478ffdc018440c4bf686e188cb6": "0.5.1.dev15",
    "9e1ebac134a7752b46708feb27dec24a0f53e4cab1488b8e3db88b3e9d75f579": "0.5.1.dev14",
    "b285f27fbbf98feb5f4e6e4c33502096aaffbc08ba9be946679bf0d15a078231": "0.5.1.dev13",
    "82d2b87ced3e9d2bb95f0ca8644cb412465fea7c14b833f8877c4a198daafc94": "0.5.1.dev12",
    "512ecc55d7fb5af4a084ce1496a784fbf723acbcedbf08fd4e50233b6a08924f": "0.5.1.dev11",
    "3c8545befe1092dae0db6394100285503a8d059e517308fb72ec1ec38e07f061": "0.5.1.dev10",
    "fbd128e22c518161cb11ea1641865c2f33008a6d77147aab5e108fd440d94a0b": "0.5.1.dev9",
    "d386a032c95db65ff5cea3b391e81936aab3fb6a42731e144c0aa94917de4a49": "0.5.1.dev8",
    "7bc2b84ceb27de956f5fffa0077c88410f94ce447f2b56a7e5e1d1b70172ebf2": "0.5.1.dev7",
    "f7915c280e20297e50dddb29f5e4a643cef25b304115496d3d071de19b1e6a1f": "0.5.1.dev6",
    "c9ca9a87ab042af45fb70370f5e203a74cca20009098f01f7711bbfd2144e68e": "0.5.1.dev5",
    "769a8cda1b0959d99cde41fecb2f1a1cc9e4b4329bc845ab67c05d9826e31284": "0.5.1.dev4",
    "48557c2e0cb4b49e63a74309d62d4ecc6b602336ce467b18698815dcf757187b": "0.5.1.dev3",
    "0700e2320fb0c382491947d0893dfaf4374a61aabfbe857f741f113ae6589672": "0.5.1.dev2",
    "a246d3dc6dc08a77c72af1cbf620b7af4b432cc66c1317e72f9b7e55dd792b4c": "0.5.0",
    "f87a4e351818c66bcd26e1fa7b21185fea0a2b20592c1e890af397a30f6d1185": "0.5.1.dev0",
    "12443c9014763eb574e4a9e7054b27f0d1eac9af56dcb2e1005e04006c09e195": "0.5.1.dev1",
}
# Previews built from main and installed from a file. Their copies stay upgradeable.
PLUGIN_VERSIONS.update(
    {
        "b24547b005772cbb9354680ae3ad2e3251fc2edae079ebec2e977f5b7562e46b": "0.7.0.dev3",
        "0578868c876cd195bf96e81798d38953bc8053680a19f6b1f203310f7e86818c": "0.7.0.dev2",
        "33c1b0bb1436565831d770a3a652fb2cf0671393922b06c7e5caf8a4b765c80b": "0.7.0.dev1",
    }
)

PROJECT = {
    "claude": ".claude/settings.json",
    "codex": ".codex/hooks.json",
    "opencode": ".opencode/plugins/dailies/index.ts",
    "kiro": ".kiro/hooks/dailies.json",
    "copilot": ".github/hooks/dailies.json",
}
USER = {
    **PROJECT,
    "opencode": ".config/opencode/plugins/dailies/index.ts",
    "copilot": ".copilot/hooks/dailies.json",
}


def register(sub, clean):
    cmd = sub.add_parser("integrate", help="Preview native assistant hooks. Select --install to write")
    cmd.add_argument(
        "providers",
        nargs="*",
        type=provider_id,
        metavar="ASSISTANT",
        help="claude codex opencode kiro copilot (or ghcp), default all",
    )
    scope = cmd.add_mutually_exclusive_group()
    scope.add_argument("--path", type=clean, default=".", help="existing project root")
    scope.add_argument("--user", action="store_true", help="use default paths under your home directory")
    cmd.add_argument(
        "--merge",
        action="store_true",
        help="with --user --install, back up and extend Claude and Codex settings",
    )
    mode = cmd.add_mutually_exclusive_group()
    mode.add_argument("--install", action="store_true", help="create missing files only")
    mode.add_argument("--print", dest="snippet", action="store_true", help="print one provider file")
    mode.add_argument("--check", action="store_true", help="require matching files")
    hook = sub.add_parser("observe", help="Receive one native hook on stdin for local activity")
    hook.add_argument("provider", type=provider_id, choices=PROVIDERS)
    hook.add_argument("phase", choices=PHASES)


def config(provider, *, legacy=False):
    if provider == "opencode":
        return Path(__file__).with_name("opencode.ts").read_text(encoding="utf-8")
    phases = {"PreToolUse": "before", "PostToolUse": "after"}
    if provider in ("claude", "copilot"):
        phases["PostToolUseFailure"] = "failure"
    hooks = {}
    actions = []
    for trigger, phase in phases.items():
        command = f"dailies observe {provider} {phase} || :"
        if legacy:
            command = 'if [ -n "${DAILIES_SESSION:-}" ]; then ' + command + "; fi"
        if provider == "copilot":
            hooks[trigger[0].lower() + trigger[1:]] = [dict(type="command", bash=command, timeoutSec=3)]
        elif provider == "kiro":
            actions.append(
                dict(
                    name=f"Dailies {phase}",
                    trigger=trigger,
                    enabled=True,
                    action=dict(type="command", command=command),
                    timeout=3,
                )
            )
        else:
            if provider == "claude":
                matcher = "Bash|Edit|Write|Agent|Task"
            else:
                matcher = "Bash|apply_patch" if legacy else "Bash|shell_command|exec_command|apply_patch"
            hooks[trigger] = [
                dict(matcher=matcher, hooks=[dict(type="command", command=command, timeout=3)])
            ]
    data = dict(hooks=hooks)
    if provider == "kiro":
        data = dict(version="v1", hooks=actions)
    if provider == "copilot":
        data["version"] = 1
    return json.dumps(data, indent=2) + "\n"


def unique_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate JSON key.")
    return obj


def combined(original, template, legacy=None):
    """Append exact registrations. Reject partial matches with different commands or matchers."""
    try:
        data = json.loads(original.decode("utf-8"), object_pairs_hook=unique_object)
        if not isinstance(data, dict) or data.get("disableAllHooks"):
            return None
        hooks = data.setdefault("hooks", {})
        if not isinstance(hooks, dict):
            return None
        expected = json.loads(template)["hooks"]
        previous = json.loads(legacy)["hooks"] if legacy else {}
        changed = False
        for event, groups in hooks.items():
            if not isinstance(groups, list):
                return None
            found = False
            for index, group in enumerate(groups):
                if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                    return None
                if group in previous.get(event, []):
                    group = expected[event][0]
                    groups[index] = group
                    changed = True
                if group in expected.get(event, []):
                    if found:
                        return None
                    found = True
                elif "dailies observe" in json.dumps(group):
                    return None
        for event, (group,) in expected.items():
            groups = hooks.setdefault(event, [])
            if group not in groups:
                groups.append(group)
                changed = True
        return (
            (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
            if changed
            else original
        )
    except (ValueError, RecursionError):
        return None


def merge_user_file(dest, original, replacement):
    """Preserve a private original and publish only a complete replacement."""
    backup = dest.with_name(f"{dest.name}.dailies-{uuid.uuid4().hex}.bak")
    private_file(backup, lambda tmp: tmp.write_bytes(original))
    print(f"  Backup · {backup}")
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        tmp = Path(folder) / "settings"
        tmp.touch(mode=0o600)
        tmp.write_bytes(replacement)
        require(
            not dest.is_symlink() and dest.read_bytes() == original,
            "Settings changed during setup. Review your files and retry.",
        )
        tmp.chmod(stat.S_IMODE(dest.stat().st_mode) & 0o777)
        os.replace(tmp, dest)


def setup(providers, path, user, install, check, snippet, merge=False):
    require(not merge or (user and install), "Use --merge with --user --install.")
    names = list(dict.fromkeys(providers or PROVIDERS))
    require(all(name in PROVIDERS for name in names), "Unknown assistant. See dailies integrate --help.")
    if snippet:
        require(len(names) == 1, "Choose one assistant to print.")
        print(config(names[0]), end="")
        return 0
    root = Path.home() if user else Path(path).expanduser().resolve()
    require(root.is_dir() and str(root).isprintable(), "Choose an existing directory.")
    paths = USER if user else PROJECT
    files = {Path(paths[name]): config(name).encode() for name in names}
    states = {p: inspect_file(root, p, body)[0] for p, body in files.items()}
    updates = {}
    upgrades = {}
    plugin_version = None
    for name in names:
        relative = Path(paths[name])
        dest = root / relative
        if states[relative] != "conflict" or not dest.is_file():
            continue
        original = dest.read_bytes()
        legacy = config(name, legacy=True).encode()
        if name == "opencode":
            plugin_version = PLUGIN_VERSIONS.get(hashlib.sha256(original).hexdigest())
            known = plugin_version and integration_order(plugin_version) < integration_order(__version__)
        else:
            known = original == legacy
        if known and dest.stat().st_nlink == 1:
            states[relative] = "upgradeable"
            upgrades[relative] = (original, files[relative])
        elif name in ("claude", "codex"):
            replacement = combined(original, files[relative], legacy)
            if replacement == original:
                states[relative] = "ready"
            elif replacement is not None and user and dest.stat().st_nlink == 1:
                states[relative] = "mergeable"
                updates[relative] = (original, replacement)
    conflict = any(state in ("conflict", "symlink") for state in states.values())
    blocked = conflict or (bool(updates) and not merge)
    print(f"Dailies {__version__} · native hooks · {root}")
    for name in names:
        relative = Path(paths[name])
        state = states[relative]
        if install and not blocked and state == "upgradeable":
            merge_user_file(root / relative, *upgrades[relative])
            state = "upgraded"
        if install and not blocked and state == "mergeable":
            merge_user_file(root / relative, *updates[relative])
            state = "merged"
        if install and not blocked and state == "missing":
            dest = root / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            private_file(dest, lambda tmp, body=files[relative]: tmp.write_bytes(body))
            state = "installed"
        detail = ""
        if name == "opencode":
            installed = __version__ if state in ("ready", "installed", "upgraded") else plugin_version
            detail = f" · installed {installed or '—'} · bundled {__version__}"
        label = "configured" if state == "ready" else state
        print(f"  {PROVIDERS[name].name:<16} {label:<12} {relative}{detail}")
    print("File check only. Client trust and hook execution are unverified.")
    if "codex" in names:
        print("In Codex CLI, open /hooks to review the Dailies commands. Untrusted hooks are skipped.")
    if conflict:
        print("No files written. Review one snippet with dailies integrate ASSISTANT --print.")
    elif updates and not merge:
        print(
            "No files written. To back up and extend existing hooks, run "
            + " ".join(["dailies", "integrate", *providers, "--user", "--install", "--merge"])
        )
    elif not (install or check):
        print("Preview only. Add --install to create missing files.")
    return int(
        conflict
        or (blocked and install)
        or (check and (bool(updates or upgrades) or "missing" in states.values()))
    )
