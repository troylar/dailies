# Server settings

Every setting of a [shared server](server.md). `dailies-server settings new FILE` writes a file with all of them, and `dailies-server settings check` shows what yours decides. Restart the server after a change.

An environment variable can replace any setting. Its name is `DAILIES_SERVER_SET_` and the setting in capitals, with `_` for each dot, such as `DAILIES_SERVER_SET_LOG_DAYS`.

## What you cannot turn off

People need an invite, owners need a passkey, and keys never approve milestone plans or manage access. Keys and sessions are stored only as hashes, connections need TLS 1.3, and the activity log stays on.

## address

| Setting | Default | What it does |
| --- | --- | --- |
| `address.owner` | Required | The first owner's email address. |
| `address.url` | Required | The address people open. It needs a name, because passkeys do not work with an IP address. |
| `address.listen` | `"127.0.0.1"` | The IP address to listen on. 127.0.0.1 is this computer only. |
| `address.port` | `8443` | The port to listen on. 1 to 65535. |
| `address.certificate` | None | Your certificate and its chain. Without one, the server makes its own and browsers warn about it. |
| `address.private_key` | None | The certificate's private key. |

## sign_in.google

| Setting | Default | What it does |
| --- | --- | --- |
| `sign_in.google.enabled` | `false` | Let people sign in with Google. |
| `sign_in.google.client_id` | None | The client ID that Google gave you. |
| `sign_in.google.client_secret_file` | None | A private file that holds the client secret. Never put the secret itself here. |

## sign_in.github

| Setting | Default | What it does |
| --- | --- | --- |
| `sign_in.github.enabled` | `false` | Let people sign in with GitHub. |
| `sign_in.github.client_id` | None | The client ID that GitHub gave you. |
| `sign_in.github.client_secret_file` | None | A private file that holds the client secret. Never put the secret itself here. |

## security

| Setting | Default | What it does |
| --- | --- | --- |
| `security.level` | `"standard"` | standard refuses connections without a post-quantum key exchange. strict accepts only the stronger one, which few browsers support. compatible also accepts older browsers, whose traffic could be recorded now and read by a future quantum computer. |
| `security.quantum_certificate` | `false` | Also make a certificate with a post-quantum signature, in quantum.crt beside the data. Connected computers that trust that file check it instead. Today's browsers keep using the ordinary one. |
| `security.quantum_certificate_days` | `397` | How long the next one lasts. The server makes it at its first start after the old one ends, and each connected computer then needs the new file. 30 to 3650. |
| `security.confirm_minutes` | `5` | How long one passkey check covers an owner's changes. 1 to 60. |

## sessions

| Setting | Default | What it does |
| --- | --- | --- |
| `sessions.idle_hours` | `12` | Sign out a browser that was not used for this long. 1 to 168. |
| `sessions.member_days` | `7` | Ask members, managers and clients to sign in again after this. 1 to 90. |
| `sessions.owner_hours` | `12` | Ask owners to sign in again after this. 1 to 168. |

## invites

| Setting | Default | What it does |
| --- | --- | --- |
| `invites.days` | `3` | How long an invite link works. 1 to 30. |

## passkeys

| Setting | Default | What it does |
| --- | --- | --- |
| `passkeys.most` | `10` | How many passkeys one person can have. 1 to 50. |
| `passkeys.post_quantum` | `"prefer"` | prefer makes a post-quantum passkey where the device can, and an ordinary one elsewhere. require also refuses ordinary passkeys that people already have. Most devices cannot make the new kind yet. |

## keys

| Setting | Default | What it does |
| --- | --- | --- |
| `keys.days` | `30` | How long a new assistant key lasts, unless its maker chooses. 1 to 365. |
| `keys.most_days` | `365` | The longest that anyone can choose for a key. 1 to 365. |

## log

| Setting | Default | What it does |
| --- | --- | --- |
| `log.days` | None | How long to keep the activity log. Without it, dailies-server log keep decides, and starts at 365. 30 to 3650. |

## storage

| Setting | Default | What it does |
| --- | --- | --- |
| `storage.folder` | `"data"` | Where the server keeps its data. A relative path starts at this file. |

## limits

| Setting | Default | What it does |
| --- | --- | --- |
| `limits.sign_ins` | `60` | Sign-in steps allowed from one address each minute. 5 to 1000. |
| `limits.refusals` | `30` | Refused requests allowed for one person, or one address before sign-in, each minute. 5 to 1000. |
| `limits.request_kb` | `64` | The largest request to accept, in KB. 16 to 1024. |
| `limits.request_seconds` | `15` | Seconds to send a whole request before it is cut off. 5 to 300. |
| `limits.connections` | `1000` | Connections to handle at once. More are asked to wait. 10 to 10000. |
| `limits.connections_each` | `100` | Connections that one address can hold. Raise it if many people share one. 5 to 10000. |
| `limits.assistant_calls` | `240` | Requests allowed for each assistant key every minute. 10 to 10000. |
| `limits.signs_of_life` | `120` | Signs of life from running commands allowed for each key every minute, counted apart. 10 to 10000. |
| `limits.receipt_days` | `90` | Days to recognize a change that a computer sends again. Longer than anyone stays offline. 7 to 3650. |
| `limits.projects_in_memory` | `20` | Projects to keep in memory, so that their pages open faster. Fewer use less memory. 1 to 10000. |

## backups

| Setting | Default | What it does |
| --- | --- | --- |
| `backups.to` | None | Where to save encrypted backups: a folder on another disk, or s3://BUCKET/FOLDER for storage that speaks S3. Without it, there are no backups. |
| `backups.key_file` | None | The private file with the backup key. Make it with dailies-server backup key FILE and keep a copy somewhere else. Nobody can open a backup without it. |
| `backups.every_hours` | `24` | How often to make a backup. 1 to 720. |
| `backups.keep` | `30` | How many backups to keep. 0 keeps all of them. 0 to 10000. |
| `backups.check` | `true` | Fetch each new backup again and prove that it can be opened. Without this, old backups can be dropped before anything shows that a new one works. |
| `backups.s3_address` | None | The address of your S3 storage. Leave it out for Amazon. |
| `backups.s3_region` | None | The region of your S3 storage. |
| `backups.s3_key_id` | None | The ID of the access key for your S3 storage. Without it, the server uses the usual AWS sources. |
| `backups.s3_secret_file` | None | A private file that holds the access key's secret. |

## features

| Setting | Default | What it does |
| --- | --- | --- |
| `features.assistants` | `true` | Let people make keys for assistants, and let those keys work. |
| `features.clients` | `true` | Let clients open their view. |
