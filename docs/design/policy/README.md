# The policy table and the policy function

[Back to the action catalogue page](../16-action-catalogue.md)

[actions.yaml](actions.yaml) is the single source for every permission check. From it the generator writes the policy table, `led/common/policy/table.py`, which the code and the permission tests use. Nobody edits the table by hand.

## Regenerating the table

After any change to `actions.yaml`:

```sh
uv run python -m led.common.policy.generate          # write led/common/policy/table.py
uv run python -m led.common.policy.generate --check  # what CI runs: fail if the table is stale
```

Commit the catalogue and the table together. The table's header names the source file and its SHA-256 digest. CI fails when the committed table differs from a fresh generation, and a test does the same. A second test reads `actions.yaml` with plain `yaml.safe_load`, without the generator or the validator, and compares every row and every actor value with the table.

The generator reads the file strictly and stops with every problem it finds, among them:

- an unknown field, actor, permission, effect, class, executor, phase, channel or binding, and a duplicate YAML key;
- a duplicate action id, or a `not_offered` entry that is also an action;
- an irreversible action that is not high, and a high action open to `token_agent` or `concierge`;
- a medium action `allowed` for a token or the Concierge without approval, unless it is on the exception list (below);
- a class below the floor of its effects, and `inherits` on an action that is not derived;
- a token or acting Concierge without a scope, and `actions:run:<x>` that does not name the action itself;
- a passkey or approval cell on an action that binds to `none`;
- a derived action without a class rule in `led/common/policy/derived.py`, or a rule without its action.

### The medium exception list

A medium act is never done by a token or the Concierge without a person's approval (02 Policy). `MEDIUM_OPEN_TO_AGENTS` in `led/common/policy/catalogue.py` lists the rows where a standing approval stands in for it, each with its reason. It holds one row: `vault.entry.put`, because the vault write grant for that folder is the standing approval, given by a person with a passkey. The generator also refuses an entry on the list that is no longer such a row.

## Deciding

Every action goes through one function, `decide(actor, act, context)` in `led/common/policy/decide.py`. The checks run in this order:

1. **The actor.** Only a `Person` with a known role, a `Token` or the `Concierge`; anything else is refused (`unknown_actor`).
2. **Access.** May this actor read the target? If not, the answer is `not_found`, exactly as for a target that does not exist, and before the action is looked up, so an unknown action on a hidden target is `not_found` too. A target in a Memory space reads as absent to every actor that is not a member of that space: persons, tokens and the Concierge alike.
3. **The action.** Unknown ids are refused (`unknown_action`), things LED does not offer too (`not_offered`). An action whose phase is not switched on is refused (`not_in_this_phase`). Phase 1 switches on only `phase: 1`; later phases add to the set. The Concierge is not an actor before phase 4 (`actor_not_active`).
4. **The table.** The `who` value for the actor. `never` is refused (`not_permitted`). A personal token gets at most what its person's role allows, and never an act that needs a passkey.
5. **The channel.** `channel: browser` needs a person in a signed-in browser session, `channel: machine` the `led` command on the machine (`wrong_channel`).
6. **The class.** A derived action gets its class from its rule, per request, over **trusted facts** only (below). Facts that are missing or unreadable are refused (`class_unknown`); an undeclared job or pipeline is `not_offered`.
7. **The scope.** A token acts itself only when it holds the action's scope exactly, with each placeholder bound to this act's object: `signals:raise:<source>` for an act on the source `backup-job` needs `signals:raise:backup-job`. A held scope with a wildcard (`*`, `<`, `>`) is refused when the token is built; 02 has no wildcard. Without the scope, a **low** act becomes an approval request (`needs_approval`), as 02 and the catalogue header say; a medium or high act, a low act that binds to `none`, or a scope written as prose is refused (`scope_missing`). The Concierge acts itself only in mode Autonomous, with the action on its list and the scope held; otherwise its request becomes a proposal, and a proposal needs no scope. Mode Off is refused (`concierge_off`). Then, for a derived action, 02 applies on top of the class it came out at: at medium a token needs approval and the Concierge only proposes; at high a person needs a passkey and a token or the Concierge is refused (`too_high_for_actor`).
8. **Confirmation and approval.** See below.

### The decision values

| Value | Meaning |
|---|---|
| `allow` | Go ahead. The reason is `confirmed` or `approved` when a passkey confirmation or an approval made it so |
| `allow_with_passkey` | Allowed after a fresh passkey confirmation of this exact act. `digest` is what the confirmation must sign; the executor verifies the signature |
| `needs_approval` | A person approves the request in a signed-in browser session. The approval binds to `digest`. Reason `approval_void` means an approval was given but no longer covers the act |
| `draft_only` | The actor may only propose it as a card |
| `refuse` | Not done and not queued. `reason` is a stable code; `policy.reason.<code>` is its text in English and Dutch |

### Trusted facts for derived classes

A derived class is never read from the request: text never grants authority (principle 4). The caller's trusted side supplies a `FactSource`, which gives the `ClassFacts` of an act: what was declared at registration, the module's tier and data class, the effects the executor expanded, the direction worked out from the stored current value. The register supplies it from piece 3; the tests use a fake. Nothing in the act's parameters reaches a rule, so a requester that writes a lower class into its request still gets the strict outcome. The facts that were used are part of the digest.

### Approvals bound to the act

The digest covers the action, the target, every parameter, the object revision, the requester, the expiry, what was shown, the scope objects and the trusted facts. `approval_binds_to` names what must be in it besides the act: the preview digest (`act_preview`), the expanded effects in the facts (`effects_expanded`), the task, the grant, the forget scope, or the digest of the approved request. `act` needs nothing more. When anything in the act or its facts changes after the approval, for example a scene that now sets one more device, the digest differs and the approval is void.

An approval is made only by `grant_approval`; constructing one directly fails. The approver must be a person, never a token, the Concierge or the requester (`self_approval`), in a signed-in browser session, and the act `approval.grant` must be allowed for them by `decide` itself: the owner role and a fresh passkey confirmation of that grant (`passkey_needed` without one). An approval works once: `perform` writes its request id to the approvals ledger (`led.common.policy.approvals`, its own SQLite schema) in the same step, and a second use is refused (`approval_used`). Without a ledger an approval is not trusted.

## Handlers and the audit log

Action handlers are registered with `@REGISTRY.handler("<action id>")` in `led/common/policy/registry.py`, as a decorator only. `REGISTRY.perform` decides, writes the decision to the audit chain, uses up an approval, and only then mints a ticket for this one act and calls the handler with it. A handler called without a live ticket for the same act raises `PolicyBypassError`; a ticket works once. A test scans every file under `led/`, the policy package included except `registry.py`, for ways around it: a second registry, `.handler` used other than as a decorator, the registry's private names or `vars()` and `__dict__`, and an action id used anywhere but in a registration, an `Act`, a generated table row or the policy's own id tables.

Every decision, allowed or refused, can be written with `led.common.policy.record.record` to a `DecisionLog` (an audit chain and a key of at least 32 bytes). The entry holds the actor, the action, the target and the decision with its reason, class and digest, never parameter values. For a `not_found` refusal the target id is written as a keyed hash, so the log does not show which hidden thing was probed for.

## Tests

`tests/test_policy_table.py` runs over the table: for every action and every actor one test that the table's value comes out, one that the actor is refused once the one thing that lets it in is taken away, and per action tests that access comes first, that only phase 1 is on by default, and what a token without the scope gets. Each case has its own test id, `<action>-<actor>`.

## Open points

- Four scopes in the catalogue are written as prose, not as machine names: `vault grant that may delegate`, `write:<folder> (vault grant)`, `use:<consumer> (vault grant)` and `Memory grant for that collection or topic`. They **never match**: a token is refused (`scope_missing`) and the Concierge can only propose, until the vault and Memory designs give them machine names.
