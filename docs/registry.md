# Organization policy registry

Use one versioned TOML file per policy in a shared folder. To distribute it
remotely, serve that directory from an existing static HTTPS host. The publisher
needs write access to the folder. Consumers only need read access. The registry
uses hard links for atomic publication and installation, so those directories
must be on filesystems that support them.

## Publish a policy

Save this example as `policy.toml` on the publishing machine.

```toml
[policy]
name = "engineering"
version = "1.2.0"
required-categories = ["lint", "tests"]
```

Publish it to the directory that backs your registry.

```sh
pyrepnix registry publish policy.toml --to ./registry
```

For a policy declaring name `engineering` and version `1.2.0`, the command creates `registry/engineering/1.2.0.toml` and reports the policy's SHA256 digest. Publish changes under a new version.

## Synchronize a trusted version

Distribute the exact version and digest to repositories through a trusted channel. Synchronization requires an explicit digest and accepts either a local registry directory or an HTTPS base URL.

```sh
# Set POLICY_SHA256 to the digest provided by the publisher.
pyrepnix registry sync engineering 1.2.0 --from ./registry --sha256 "$POLICY_SHA256"
# For a remote registry, use your HTTPS base URL in place of ./registry.
pyrepnix registry list
```

Policies are installed under `$XDG_DATA_HOME/pyrepnix/policies` (default `~/.local/share/pyrepnix/policies`). Installation verifies the downloaded bytes, their declared name and version, and the organization policy schema. HTTPS requests reject redirects and embedded credentials. Downloads have a one MiB limit and a 10-second network operation timeout.

## Enforce a policy offline

Pass the pinned reference returned by synchronization to policy-aware commands. Policy resolution verifies the locally installed file against the pin and requires no network connection. Policy application retains the same validation and repository execution authorization rules described in [organization policies](organization.md).

The registry commands print JSON. `publish` and `sync` return a policy object containing
a ready-to-use `reference`. The `list` command inventories locally installed policies
by name, version, path and `observedSha256`. The observed digest describes the file currently
on disk and is not a trusted pin. Continue using the original publisher's digest
received through a trusted channel.

```sh
POLICY_REF="@engineering/1.2.0#$POLICY_SHA256"
pyrepnix audit --policy "$POLICY_REF"
pyrepnix check --policy "$POLICY_REF"
pyrepnix explain lint --policy "$POLICY_REF"
pyrepnix policy "$POLICY_REF" ./service-a ./service-b
```

Missing versions, invalid references and changed policy contents fail with an error.
To roll back, select a previously synchronized version and its original digest.
Local TOML paths remain supported, including `@policy.toml` and
`@org/policy.toml`. Prefix unusual local paths with `./` when their names
begin with `@` and lack a TOML extension or contain `#`.
