"""Project skills and local assistant sessions. Never collect chat or command output."""

import getpass
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from . import vault, welcome
from .providers import PROVIDERS, provider_id
from .publishing import write_snapshot
from .rollouts import private_file
from .tracker import Error, require


def register(sub, clean):
    setup = sub.add_parser(
        "init", help="Install Dailies skills in a project. Run without arguments for guided setup"
    )
    names = ", ".join(PROVIDERS) + " (ghcp also selects copilot)"
    setup.add_argument("assistants", nargs="*", type=provider_id, metavar="ASSISTANT", help=names)
    setup.add_argument("--all", dest="all_assistants", action="store_true", help="select all assistants")
    setup.add_argument("--path", type=clean, default=".", help="existing project root")
    mode = setup.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview changes without writing")
    mode.add_argument(
        "--check", action="store_true", help="check skill contents, exit 1 if setup is needed"
    )
    setup.add_argument("--json", action="store_true")

    run = sub.add_parser(
        "run", help="Launch a local coding assistant for a feature. Append -- and CLI arguments"
    )
    run.add_argument("key", type=clean, metavar="FEATURE")
    run.add_argument("assistant", type=provider_id, choices=PROVIDERS, help=names)
    run.add_argument("--user", type=clean, default=os.environ.get("DAILIES_USER") or getpass.getuser())
    run.add_argument("--agent", type=clean, help="distinct label for parallel sessions")
    run.add_argument("--from", dest="source", type=clean, metavar="SESSION", help="claim a handoff")
    run.add_argument("--handoff", type=clean, metavar="NOTE", help="leave a handoff on successful exit")


# First package release containing each byte-identical skill. Keep historical
# digests so upgrades can skip releases without trusting editable front matter.
SKILL_VERSIONS = {
    "bad6ddb8f0abccab75ca6f119fe5bd14475ddb4ae351b3c51f3905fc729fa0b0": "0.6.0",
    "e15602f39dab73ed15bc3273e29291b7be489b4f3f9dfe681d5cb53e6096e148": "0.5.1.dev96",
    "5600dd714c55cf6bd07bc682d1f7e228508bce85fa90a261766d1e668025b82d": "0.5.1.dev95",
    "52470b7c813d4c60ad68a13c7be4f442fa2eee4c340489e5c5fedd8b12ebdc98": "0.5.1.dev94",
    "f6213f73302465ee9aef1a6aa60a672faf9b8522f2920852e6b14108d1a5fe6a": "0.5.1.dev93",
    "593fe9108cb25a0e73000099d4efe17a15f37847aadaf26c41d0a73e33eb0897": "0.5.1.dev92",
    "20837acdaf5a7d04e27ced3bd4da9af50df6c6e1bdcbcfd55938406e75d95421": "0.5.1.dev91",
    "32dfd40fe39bf1b006a83dc85e6b3ab6dec03b1ec5eea2c389ad6e048dfabf5a": "0.5.1.dev90",
    "b2735afd99f75c13ed8a7f34b8dc088eefae15c45aee20d1586b717b508f4fad": "0.5.1.dev89",
    "304f4b25424be4c1078555667b36c772534b7fb555a61ec5316e4152ad13eac7": "0.5.1.dev88",
    "67d34c522422f09f07fff6bca378fccb058265e715273d77c4cf44366266b961": "0.5.1.dev87",
    "6bd157ef6f0d5219c20f40273682199255bb600ae5f6cd5dac599be330bb621c": "0.5.1.dev86",
    "f54e3d745131d70c2d822676e1cebb70666f389990889d0e2b86b3480ed6ef5a": "0.5.1.dev85",
    "ad08d8071745eaa127b442442c1d5fa59793888c52c09548c20c1ec2e4bebcb5": "0.5.1.dev84",
    "3facae5f8d4db38582c37013b27eb45422ac45d2f8bd3d1b9c872f6d14ed650e": "0.5.1.dev83",
    "f7da01c9520e6e5aab49b6ac5f142d20fb732cab8b990f1490dd686c664bbe51": "0.5.1.dev82",
    "7626247838fd7715303dcc15dc52c4c496251705985654ffc84b63bb987e73e0": "0.5.1.dev81",
    "53d156c93eaf662655883e5be77a1585e5e6dc34f81c616fe4bedd55a3fc4a56": "0.5.1.dev80",
    "e49dfeaa3d11ffefba0add9d41270d06edf9fda223ee576556473e9631637984": "0.5.1.dev79",
    "3cb3a56c219918f960b73e11398b9dcc8665fb2a908fa0bf7cffbf27cb580b1e": "0.5.1.dev78",
    "041c304521bf92d19874e031de3266594318982e7b7823ba40bd79a24bf584e1": "0.5.1.dev77",
    "27b1367969c6c2710c97f37c390fbc1a1602c7c1faa17b2955f3d5c740c805a9": "0.5.1.dev76",
    "b3cc93ce6737e3160e290692544ac7b3b1f529c200fed74834b6ea9d762d6908": "0.5.1.dev75",
    "0931d4c88271a54fa0700b121c2c384290e6a5c2c97309fd356b4263722e08f2": "0.5.1.dev74",
    "127a21766377a68106401245d85442048bdb62873acedcf580b5353d856cd751": "0.5.1.dev73",
    "490ac35c9017f445e3c3271050bb23e07ccbf22c7cda7415937805d1ceba7211": "0.5.1.dev72",
    "f2fad5ca85a9e0531f5bed199e26840af4f64015f7f1d70b4b129449ed635d8c": "0.5.1.dev71",
    "3976a43768b875cc93d13f5f5d10f97b499f8da07e12d51a699d545cdd1b634f": "0.5.1.dev70",
    "47f5fa138d6491c025532acb5de95f2179dab293a2a44a4c0adc9bcfef6e6598": "0.5.1.dev69",
    "dbca7f0b1c70ae69db08f93dc471926fb926a8db5041c1946cfa742d0b459535": "0.5.1.dev68",
    "4a801a0320260e542268d35904727bba48e522a8480adab32b19abb269f65a49": "0.5.1.dev67",
    "9b7b194430553ce36cc30ecbe402fcc00558f7ae5cf07db4803965daaba226c2": "0.5.1.dev66",
    "5590911d66a54e25c1a8d8167ce87e5241537d3eb856bf1fe8cb12e363d51edc": "0.5.1.dev65",
    "f7d1c52ec1a0adb1cf0eafd46dd68fc9b4afbb98a7e9b84d5a9cbc837029cd2a": "0.5.1.dev64",
    "da2aa8e6440a41193aa45fa586f94b8ecc54cf94fee87188a6adf4017885667d": "0.5.1.dev63",
    "48fa28a8dfe566bf3a1d60a4bbd0e51135471bc7799c9cd4b47f9b2e01d6c516": "0.5.1.dev62",
    "148f41588395966c63863f6592339787cc38d5319db5ffec77ecb9c3ad0930ff": "0.5.1.dev61",
    "dd4ddeefbf155ccba82af31280fa129e3f24ec80b32ed6128c74d53720b70b9f": "0.5.1.dev60",
    "e718ba46ffc0f209c2ba87db2bae486f0d1b05af1eec169c72963977c0f4a706": "0.5.1.dev59",
    "344d0736be9424e4d0130e1d41e77a8fbe1dd672b2cc8f61669b7ffe682a883f": "0.5.1.dev58",
    "61e2212cacb046e07a69d1c7e2efaa4ff800213cb600e0c54ab586d3b040f65e": "0.5.1.dev57",
    "91943173f893ead9a82b03cd9bc1389cc05533eeec1c85785062061c8dd65228": "0.5.1.dev56",
    "a466b52fcb8e49c51df7565c2a3c4eaee5cf07624e61591b373d7065f385276d": "0.5.1.dev55",
    "1636469ccda4ab880bcfbde2ea177294fd7e481ddabc7c06f316d4bf3a3f1b7c": "0.5.1.dev54",
    "df79b4a69aa71b751344c0c961b1c7a365edbd1f71d0abde315d29388428df3e": "0.5.1.dev53",
    "7ec3a01078b044ca867a6b7cb5e15832c458630f73f6ec4bcbb5c7f7eacf16ff": "0.5.1.dev52",
    "9b3aa3faa0861eb2f9357efa9b1605317341fbc293d59f7b7b0a2f899b360cf1": "0.5.1.dev51",
    "48731a6a761a85f287558acd9acc1d447eadbc74d76316b7ad7b3f83a59ce22b": "0.5.1.dev50",
    "d183e8d33553a551ad7b8d70edbffa0accb2a9c2b20af1ce9d05245fed568476": "0.5.1.dev49",
    "58818228d2276407852194e18226625761637aa261076fa3e0f829708ed9f2a4": "0.5.1.dev48",
    "8ad2b9b89b48e59df460b021b07364613ec3ed3c5cb36b2b4c8898aa9db9f59b": "0.5.1.dev47",
    "72efb9ec8ad4d27e5301d2abe0e992948e6c66f188079478d8a241f234fe39b6": "0.5.1.dev46",
    "5693dbf809a6655daa8516799d2387f9670bf9dbc48bb95b433bf6e2314a5f49": "0.5.1.dev45",
    "ea2e2643dc8d37a99f3faec2503bccfd9d4ab110b5f13638e784b3c152b04839": "0.5.1.dev44",
    "5abc1b3328fdb3946d3d6ab87b06ba3831e15730c378df88fa9dca4e3b7ae678": "0.5.1.dev43",
    "bd49afa2ee0adc04cbaa1c67ec80105459f6a3b93e7581258746a07955117b90": "0.5.1.dev42",
    "aad32aa171efc8f6d126d734a4aebd29e1c253c3430525f41a3aa96df3eac08b": "0.5.1.dev41",
    "db19f3fa6d82053efd976bb171434327099a83272e615a02ac5c1cca62bd8267": "0.5.1.dev40",
    "9947685e077c3372536d5d6a2b4d90a18a381470c1e3e50dec495444e32f5396": "0.5.1.dev39",
    "57c5a49b23bcb03759b108d793f25963f033333958e48be2448d5300270461a5": "0.5.1.dev38",
    "8948b68ebed0debb3e1d372582a44f4b96a5fa3ae8d07369503879c7a1b38603": "0.5.1.dev37",
    "ffc2a9dee79d7caaf7f686ec6e917b695e937936e85269b57d3c2aca8c673f2a": "0.5.1.dev36",
    "7c4017d3536afda30ab44a0c54342c885aa7ba06e100fe27bb7220a5f73bab23": "0.5.1.dev35",
    "016e7a831cd74c51990e3d63fdd9a0cd1cc4aa7e33859d3f691c6bdfef295160": "0.5.1.dev34",
    "a5fcd7438ff573437420b2f008f4e84f1d4c30a778102d2268b37de634257eaa": "0.5.1.dev33",
    "9dfd33d048af0e2e69097b49a47d932be663d0e87e6bef89cb1150a4f8ebdbfe": "0.5.1.dev32",
    "a5bab6945cb6463719cfc8f3e6e88694b8a7a6ee10e6fc059964b4dcde97a391": "0.5.1.dev31",
    "a574585877af7913988e8e38637a7cda97b11b6792c0d22412867f8755ac8119": "0.5.1.dev30",
    "279dd8b9f87ef28849bd4e3d6d7d2087d336b20d5d00b07cd398d2a762b53a8a": "0.5.1.dev29",
    "3781a7f1d1a5d5e8a773fbfb9243fed2a57c6cd3b0f00399a31770fec94e49c8": "0.5.1.dev28",
    "434291e37e29a4d47199fe38350fd452259a30a0c8b1741db2a100bb42726eb0": "0.5.1.dev27",
    "6fcf5754c193368e0abb3643b16ca0f61745b0a02bb73ea1b73ad6bacbda4893": "0.5.1.dev26",
    "772879400607776b7c1361c1ddefc4092abb55f82485f72cc3efc2790205b271": "0.5.1.dev25",
    "69ed2adb9f0ba70f47c36782159a2db4d16f388f325eef7c97f28bf32036c0ae": "0.5.1.dev24",
    "82fb9577e8dbf9cb701880fda3a77171d489e22d6272560e3f3ce07951419bb0": "0.5.1.dev23",
    "4b2cc77715368c0b301b564434c4bd2cbfc93158f50f990a436b18208558d535": "0.5.1.dev22",
    "2046d5d5aaf0888396d6500d3a947a9b9ec4006f6532e37c82899623c441a04b": "0.5.1.dev21",
    "def3b2912addfb58469feff03433dcef3d9c74446db3941400760d89d2a5da76": "0.5.1.dev20",
    "8f257e2fb86b233e53b0e5a4c0bd1204b3c4e80eb75b6c5d6e8c9849c2b55d32": "0.5.1.dev19",
    "98feadc8efb17d331a95257e65ed679cdde3c30534f222c03dd05afd73d98ac0": "0.5.1.dev18",
    "d2eb27ddd855c3ea032645841c94aa744cc4e96958e3fb7eb98f93354d584f76": "0.5.1.dev17",
    "389ae0d969eaf0e8bf1bf235d1b368dab73674fdf6b8d843f7e260a22a153ce8": "0.5.1.dev16",
    "3acb3dea2ced4d02b583d54c2a290bd7ea0ee5291ba3d0d2352ab5723fefe448": "0.5.1.dev15",
    "816219e744024ade8e6495a4f3bf1d8662496142eda8e25f75d01043dcc1193b": "0.5.1.dev14",
    "a1eca6b98d49e06793f1224e6dbcaad0b9ce407aecfdbb3ab98d76578e2926f0": "0.5.1.dev13",
    "4dee56c9b5cec667c18d19abacf603119ceb0f9d63b6ce4290bfc63582105c16": "0.5.1.dev12",
    "6dd35cbb62e9302da0c9110f566568e073f458e1f6cac8564833e6b718d5c160": "0.5.1.dev11",
    "5165c7388f5979d6621c0bfb4f566acb97098b09a08e952b80359154a2b8ee85": "0.5.1.dev10",
    "7601ca48ec59f607a1370baa1bf46c7d581b46acb82d626b7baee83f7d0d18d0": "0.5.1.dev9",
    "3dad18cfe0a1e5356fa23f34cf3f3f53dbb548dc2514d3cb0f5c92d2853f5a81": "0.5.1.dev8",
    "4e30874cccb59cbc15c69e14d27b8b974af4efa0ff4118f7340f15b5589d9ba8": "0.5.1.dev7",
    "4d6fa64cc7dcbe6b27f1f83db70b9c578862924563e9ad54b5ea6a7c6c54363f": "0.5.1.dev6",
    "5056e7133d7fa84aab9b0e20b7e81de5ad2df5d218ecb8e08ae435e6db58b7bc": "0.5.1.dev5",
    "7ca90c64f5b8aa11323d2ef43923ac228623fdbc1dcd132fe556d910847bcd55": "0.5.1.dev4",
    "ae6da0d46e4d7844162ae1b9de291562b1f496d441101762e28f314b6b5ac25f": "0.5.1.dev3",
    "403a172c7a00cfb8a74678850362d177625750da1b5e0f2a231e31b2676b5e29": "0.5.1.dev2",
    "58b5278fc53d283dc2327682baedf6379d0a7583ffc4536050ac3be07f5dd063": "0.5.1.dev1",
    "6adace958af4109f505d7cd11de0771edb9d4473e7acc7d00de46a7edbf05072": "0.5.1.dev1",
    "e467c78b57870980cd64c37da0f28ec04205f0d854cd7588886bac521b752179": "0.5.1.dev1",
    "943201352bf8be11fdce1ebf3cd8943647af6ab7323ad2f3e893787eb51816f6": "0.5.1.dev1",
    "f75971c4265d2b351fb88100988abb4a56235db9ec860af7f2b990ce9d23d7c7": "0.5.1.dev1",
    "0f19c822ff12973fed920b999fcf06708010d7f160224f5669977056e87e5e94": "0.5.1.dev1",
    "0b8ad865c918c06cba863f4a1fd33f50d77160c1bb13dae27a841dd0d6a0a4ea": "0.5.1.dev1",
    "ad368180f7caa9eb9d0be3a21ad6c544d1566ec785ba2350a04981cf6d3811f6": "0.5.1.dev1",
    "337ebb89d9e56b7d976c09a843b0405b2ea2c23534f9e7b4b74c24cfb9e649ff": "0.5.1.dev1",
    "8d870f7c54fb786ce60ec31d48091df93d08780a382a8c41e4cff914a2fda278": "0.5.1.dev1",
    "6fb9495d38febd15585fbdb94d912953f7b231c087b29ac0d0f4b610657e6e1c": "0.5.1.dev1",
    "09271f08fc935f248eaf2d8f7a608ddd57085266fc43efd93448836fe25359b3": "0.5.1.dev1",
    "881af580122cd4156ce8d9e74e122f6205fe93a1dfadbf72cc3998fcf0ab13eb": "0.5.1.dev1",
    "c0f7e58583295bed39ef90f1036a1a0faecd2459736841d4e00c6246bfeff354": "0.5.1.dev1",
    "b405555876bac28ad2471418a682d3b17f318d1a7a448d1ecf6f58ee0a2db62f": "0.5.1.dev1",
    "9db0791e9459979af2ad5338a4d74acfa31eb5826e48a77e2643f446480d52da": "0.5.1.dev1",
    "dc92e5725eebe12de1726e17a9c1efbb7030c6a84b84a83ed0ec48808d7c2dab": "0.5.1.dev1",
    "ee6a387990e9cbf0c04e665dfbca1af92dc7815c221c71c6cf52d94ea8935a2f": "0.5.1.dev1",
    "6ba0ab6f2ccb2afd4a6e8658b1c15e2be80c4991d765641fd1d5548a8aa8b5c1": "0.5.1.dev1",
    "9cd83e834b09ada58c82b4cb889f2776ca9f6026d1366ccd83b9ffd705f31106": "0.5.1.dev1",
    "926cbf21ab18ece984fb41a74706a9c7bc1f14c5e1a779fa5a91ff00f2437cc6": "0.5.1.dev1",
    "1fb2699a84fc74faf05cf09a13df5c9ae06e027a4a6967a059135a2469b23b06": "0.5.1.dev1",
    "70cb6d84410bd2c59340581893f84cddf50f6042be807439e7913c6e201da249": "0.5.1.dev1",
    "038a4ab1f3500c3e38ea2d18882e2a74ef3dcbcbe039f5426aa318f9e2a93006": "0.5.1.dev1",
    "249b5017cb8e8b27d5f8deff64f86ab3f56bf17308d91f6ec0bfa72d03d2ef3b": "0.5.1.dev1",
    "d6aed18df026eddcdb1fd2bbd48101d94f55e6b258310ab4747e5ec0c3a0437e": "0.5.1.dev1",
    "261e91b257dd9427a47ae188a5cbe72659192604905a2a6bc0cb93e28082eba5": "0.5.1.dev1",
    "96548b21e4cc085a12bd4cd0d2b7c78cdecabb20b607da73fff6e4d245140ce5": "0.5.1.dev1",
    "05a308773dba8b58af282d8b0ac2e2ca522932564bf3894b95ba4614be803629": "0.5.1.dev1",
    "92693fa72c9213c13410c5f6aa259bc1e65aa2742133ff582949eccb28958739": "0.3.0",
    "c029367524cc53e81e1fd6cfea911db5361909ac355d5073fc331d3a1cd70d60": "0.4.0",
    "b74e0a368e951aa7c6db9536a20d22d979268416363219efaea5c59f1c6fd096": "0.5.0",
    "cebb536a5299fb81593962f32fa6313142526d8c81ba043a22a7f732bf5118cb": "0.5.1.dev0",
    "944693c1fb301c13b1b811df3a963cab4d796e43ca2d75f7af6227fe43493e62": "0.5.1.dev1",
    "779821cf38e81f2e943d5f44f08edb3aedafe5e754ec445479584bd31a7bca03": "0.5.1.dev1",
    "656dac8bc710ec1013e517f6d12ea6a8f1c7ef747a7f1bbcadabee2cf90e3055": "0.5.1.dev1",
}
# Previews built from main and installed from a file. Their copies stay upgradeable.
SKILL_VERSIONS.update(
    {
        "23e170d499c782067a7a75e8824ac7b2d5d9a3a36fd8031941926591bb9e68ae": "0.7.0.dev3",
        "e664f1fee8887d2f9d7bf89c7f952a5def31e587e071e037b7e0c01659a5dddc": "0.7.0.dev2",
        "886d3044a9b2c32ec2878c3eb620cf13340aac371effd90babf91691d9232ca7": "0.7.0.dev1",
    }
)


def skill_version(content):
    return SKILL_VERSIONS.get(hashlib.sha256(content).hexdigest())


def integration_order(version):
    """Order Dailies numeric releases and their .devN previews."""
    release, _, preview = version.partition(".dev")
    return tuple(map(int, release.split("."))), not preview, int(preview or 0)


def inspect_file(root, relative, content, *, skill=False):
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            return "symlink", None
        if not path.exists():
            return "missing", None
        if path != root / relative and not path.is_dir():
            return "conflict", None
    if not path.is_file():
        return "conflict", None
    installed = path.read_bytes()
    version = skill_version(installed) if skill else None
    if installed == content:
        return "ready", version
    # Successive preview builds may share a package version and carry different known digests.
    if version and integration_order(version) <= integration_order(skill_version(content)):
        return "outdated", version
    return "conflict", version


def skill_report(root, paths, *, refresh=False):
    content = Path(__file__).with_name("SKILL.md").read_bytes()
    bundled = skill_version(content)
    require(bundled, "Unrecognized bundled Dailies skill. Check the installation.")
    report = {}
    for relative in paths:
        status, version = inspect_file(root, relative, content, skill=True)
        if refresh and status == "outdated":
            write_snapshot(root / relative, content.decode("utf-8"))
            status = "updated"
        report[relative] = dict(skill=str(relative), status=status, installed=version, bundled=bundled)
    return report


def setup(assistants, path, dry_run, check, as_json, all_assistants):
    root = Path(path).expanduser().resolve()
    require(root.is_dir(), "Choose an existing project directory with --path.")
    require(not (assistants and all_assistants), "Use --all or assistant names.")
    selected = list(dict.fromkeys(assistants or PROVIDERS))
    for name in selected:
        require(name in PROVIDERS, f"Unknown assistant {name}. Run dailies init --help.")
    preview = dry_run or not (assistants or all_assistants)
    require(str(root).isprintable(), "Choose a project with a printable path.")
    paths = dict.fromkeys(PROVIDERS[name].skill for name in selected)
    report = skill_report(root, paths)
    states = {p: item["status"] for p, item in report.items()}
    rows = []
    for name in selected:
        provider = PROVIDERS[name]
        rows.append(
            dict(
                id=name,
                name=provider.name,
                **report[provider.skill],
                executable=shutil.which(provider.command[0]),
            )
        )
    guided = preview and not (dry_run or as_json or check) and welcome.interactive()
    if guided:
        selection = welcome.choose(rows, root)
        if not selection:
            return int(selection is None)
        rows = [item for item in rows if item["id"] in selection]
        states = {PROVIDERS[name].skill: states[PROVIDERS[name].skill] for name in selection}
        preview = False
    conflict = any(s in ("symlink", "conflict", "outdated") for s in states.values())
    if not (check or preview or conflict):
        content = Path(__file__).with_name("SKILL.md").read_bytes()
        for p, state in states.items():
            if state == "missing":
                dest = root / p
                dest.parent.mkdir(parents=True, exist_ok=True)
                private_file(dest, lambda tmp: tmp.write_bytes(content))
                states[p] = "installed"
        for item in rows:
            item["status"] = states[Path(item["skill"])]
            if item["status"] == "installed":
                item["installed"] = item["bundled"]

    mode = "check" if check else "preview" if preview else "install"
    if as_json:
        print(json.dumps(dict(path=str(root), mode=mode, assistants=rows)))
    elif guided:
        welcome.ready(rows)
    else:
        print(f"Dailies · {mode} · {root}")
        for row in rows:
            print(
                f"  {row['name']:<16} {row['status']:<10} {row['skill']}  ·  installed {row['installed'] or '—'} · bundled {row['bundled']}  ·  {row['executable'] or 'CLI not on PATH'}"
            )
        if conflict:
            print(
                "No files written. Refresh older skills with dailies update --skills --skill-path DIR. Resolve custom files or links manually."
            )
        elif mode == "preview":
            print("Install with dailies init --all or select names, e.g. dailies init claude codex")
    return int(conflict or (check and "missing" in states.values()))


def wait_for_assistant(child):
    """The terminal sends Ctrl+C to both processes. Let the child decide whether to exit."""
    # A KeyboardInterrupt between waitpid reaping the child and Popen saving
    # its status can make a second wait report success. The child has already
    # started, so changing the parent's handler here leaves its handler intact.
    if (
        threading.current_thread() is threading.main_thread()
        and signal.getsignal(signal.SIGINT) is signal.default_int_handler
    ):
        previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            return child.wait()
        finally:
            signal.signal(signal.SIGINT, previous)

    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            continue


def launch(store, key, assistant, user, agent, source, handoff, argv, *, spawn=subprocess.Popen):
    provider = PROVIDERS[assistant]
    executable = shutil.which(provider.command[0])
    require(executable, f"Cannot find {provider.command[0]} on PATH. Install the local CLI first.")
    database = store.workspace or store.db.execute("PRAGMA database_list").fetchone()[2]
    require(database, "Assistant sessions need a local database file.")
    feature = store.read(key)
    require(feature.key, "Unknown feature. Create it with dailies plan first.")
    actor = agent or provider.name
    session = f"{assistant}-{uuid.uuid4().hex[:12]}"
    context = dict(
        DAILIES_DB=database,
        DAILIES_FEATURE=key,
        DAILIES_PROJECT=feature.project,
        DAILIES_USER=user,
        DAILIES_AGENT=actor,
        DAILIES_SESSION=session,
        DAILIES_ORIGIN=provider.name + " · CLI",
    )
    child_env = dict(os.environ, **context)
    identity = dict(session=session, user=user)
    store.origin = provider.name + " · launcher"
    store.write(key, "session", actor, operation="start", source=source, **identity)
    print(f"Dailies · {key} · {actor} · {session}", file=sys.stderr)
    code = 1
    child = None
    try:
        child = spawn([executable, *provider.command[1:], *argv], env=child_env)
        status = wait_for_assistant(child)
        code = status if status >= 0 else 128 - status
    except KeyboardInterrupt:
        code = 130
    except OSError as exc:
        print(f"dailies: {exc}", file=sys.stderr)
        code = 127
    finally:
        operation = "stop" if code else "handoff" if handoff else "end"
        note = f"Assistant exited with status {code}" if code else handoff
        if child is None:
            identity["launch_failed"] = True
            note = f"Assistant failed to start (status {code})"
        try:
            store.write(key, "session", actor, operation=operation, detail=note, **identity)
            print(f"Dailies · {session} · {operation}", file=sys.stderr)
        except (Error, sqlite3.Error, vault.driver().Error) as exc:
            print(
                f"dailies: Could not close {session}. {exc} Inspect dailies sessions {key}.",
                file=sys.stderr,
            )
            code = code or 1
    return code
