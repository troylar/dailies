# Try a policy rollback

See a passing review become blocked, restore the previous rules and check which evidence survives. This exercise uses the **preview build** and fictional work.

[![Delivery for WEB-8 under rollout 42. Three checks pass and release notes are pending.](images/policy.png)](images/policy.png)

**Read the screen.** The team confirmed review under the previous rules. Release is now next. Three checks account for 100 of 110 points, so the score is 90% after rounding down. Release still needs a human review of the notes.

| Rollout | Web revision | What the developer sees |
| --- | --- | --- |
| 41 | 1 | Three required checks. Review passes. |
| 42 | 2 | Four required checks. Prior reports stay in the timeline. |
| 43 | 1 | The original three checks apply again. New evidence is required. |

A **revision** identifies rules. A **rollout** tells clients which rules to use. The rollback has the highest rollout number, so a delayed copy of 42 cannot undo it.

[Install Dailies](start.md#install-dailies) · [Manage a real team](rollouts.md) · [Recover a database](recovery.md)

## 1. Create a private exercise

Run the blocks in order in one fresh shell from the checkout or the extracted handbook folder containing `examples/`. This exercise plays both roles on one machine. In a team, only the maintainer handles the private key.

<!-- walkthrough -->
```sh
workdir=$(mktemp -d)
export DAILIES_DB="$workdir/practice.db"
export DAILIES_USER=Riley
unset DAILIES_CONFIG DAILIES_TEAM DAILIES_AGENT
public=$(dailies policy keygen "$workdir/demo.dailies-key" --json |
  python -c 'import json,sys; print(json.load(sys.stdin)["public_key"])')
expires=$(python -c 'from datetime import date,timedelta; print(date.today()+timedelta(days=30))')
```

The public key identifies the signer. Keep the unencrypted private file in the temporary directory. Do not use this practice key for real work.

## 2. Sign the three packages

The maintainer chooses a profile in the YAML file, a reason and the first invalid day in UTC. Each file contains a complete rollout. You can skip an intermediate file.

<!-- walkthrough -->
```sh
sign_web() {
  dailies policy sign Portal --config "$2" --team web --rollout "$1" \
    --expires "$expires" --reason "$3" --signing-key "$workdir/demo.dailies-key" \
    --output "$workdir/web-$1.json"
}
sign_web 41 examples/teams.yaml "Initial review rules"
sign_web 42 examples/web-revision-2.yaml "Require release notes"
sign_web 43 examples/teams.yaml "Return to the original checks"
```

## 3. Enroll the project and pass review

The developer previews the first package, then applies it to **Portal**. Enrollment pins the public key and a copy of the optional organization baseline. In real use, confirm these and the current rollout number independently with the maintainer.

<!-- walkthrough -->
```sh
dailies policy preview Portal "$workdir/web-41.json" --trust "$public" \
  --checkpoint 41 --baseline examples/organization.yaml
dailies policy apply Portal "$workdir/web-41.json" --trust "$public" \
  --checkpoint 41 --baseline examples/organization.yaml
dailies plan WEB-8 "Improve keyboard navigation" --project Portal
dailies stage WEB-8 build
dailies note WEB-8 "Ready for review"
head=1111111111111111111111111111111111111111
dailies pr WEB-8 team/web#83 review --head "$head"
```

The next function records three **simulated** results. For real issues, obtain current evidence for the exact commit and identify the actual reviewer or CI run. Never copy a practice result into live work.

<!-- walkthrough -->
```sh
report_demo_checks() {
  dailies review WEB-8 team/web#83 tests pass --source ci \
    --head "$head" --evidence "Demo job $1"
  dailies review WEB-8 team/web#83 accessibility pass --source human \
    --head "$head" --evidence "Demo keyboard check $1"
  dailies review WEB-8 team/web#83 code-review pass --source human \
    --head "$head" --evidence "Demo review $1"
}
report_demo_checks 41
dailies gate WEB-8
dailies stage WEB-8 review
```

Expect **PASS** for rollout 41. The review confirmation stores the decision. The next stage is release. A passing checklist alone does not establish a merge or deployment.

## 4. Preview a new requirement

<!-- walkthrough -->
```sh
dailies policy preview Portal "$workdir/web-42.json"
dailies gate WEB-8
```

Look for **Open 1**, **Passes reset 1** and **Added ['release-notes']**. The gate still passes on 41. Preview leaves the issue history unchanged. The numbers cover only this database.

<!-- walkthrough -->
```sh
dailies policy apply Portal "$workdir/web-42.json"
report_demo_checks 42
dailies delivery WEB-8
status=0
dailies gate WEB-8 || status=$?
test "$status" = 1
```

The new check remains pending. The shell captures the expected blocked result so the exercise can continue. Run `dailies watch WEB-8` and press **7** to see the delivery view pictured above. Press **q** to return.

## 5. Restore revision 1 with rollout 43

<!-- walkthrough -->
```sh
dailies policy apply Portal "$workdir/web-43.json"
dailies policy history Portal
dailies timeline WEB-8
```

The build confirmation, note and previous review remain. All three active checks are pending. The new rollout prevents the old approval from silently authorizing release. Applying the identical package again leaves the current evidence alone.

<!-- walkthrough -->
```sh
report_demo_checks 43
dailies gate WEB-8
dailies policy apply Portal "$workdir/web-43.json"
dailies gate WEB-8 --json
```

Expect `result` to be `unchanged` on the repeated apply. The final gate shows `"passed": true`, `"assurance": "local"` and rollout 43. Release is still unconfirmed.

## 6. Rehearse recovery

A policy rollback leaves your work in place. Database recovery is a separate exercise. Here you restore to a new path, confirm the current rollout and inspect the history.

<!-- walkthrough -->
```sh
dailies backup "$workdir/backup.db"
export DAILIES_DB="$workdir/recovered.db"
dailies restore "$workdir/backup.db"
dailies policy status Portal
dailies policy apply Portal "$workdir/web-43.json" --checkpoint 43
dailies sharing status
dailies timeline WEB-8
```

The policy hold clears. Leave the separate restore pause active for this exercise. Local history remains readable while event publication is paused. The recovered issue needs fresh evidence. The original practice database is still at `$workdir/practice.db`. Close this exercise shell before returning to regular work. The temporary directory contains the practice key and both copies of the database.

[What can block an update?](rollouts.md#resolve-an-update-problem) · [Backup and recovery](recovery.md) · [Policy commands](commands.md#policy)
