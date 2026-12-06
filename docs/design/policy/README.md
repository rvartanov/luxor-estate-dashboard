# The policy table and the policy function

[Back to the action catalogue page](../16-action-catalogue.md)

[actions.yaml](actions.yaml) is the single source for every permission check. From it the generator writes the policy table, `led/common/policy/table.py`, which the code and the permission tests use. Nobody edits the table by hand.

## Regenerating the table

After any change to `actions.yaml`:

```sh
uv run python -m led.common.policy.generate          # write led/common/policy/table.py
uv run python -m led.common.policy.generate --check  # what CI runs: fail if the table is stale
```

Commit the catalogue and the table together. The table's header names the source file and its SHA-256 digest. CI fails when the committed table differs from a fresh generation, and a test does the same.

The generator reads the file strictly and stops with every problem it finds, among them:

- an unknown field, actor, permission, effect, class, executor, phase, channel or binding, and a duplicate YAML key;
- a duplicate action id, or a `not_offered` entry that is also an action;
- an irreversible action that is not high, and a high action open to `token_agent` or `concierge`;
- a class below the floor of its effects, and `inherits` on an action that is not derived;
- a token or acting Concierge without a scope, and `actions:run:<x>` that does not name the action itself;
- a passkey or approval cell on an action that binds to `none`;
- a derived action without a class rule in `led/common/policy/derived.py`, or a rule without its action.

## Deciding

Every action goes through one function, `decide(actor, act, context)` in `led/common/policy/decide.py`. The checks run in this order:

1. **Access.** May this actor read the target? If not, the answer is `not_found`, exactly as for a target that does not exist. For a Memory action the person must be a member of the space.
2. **The action.** Unknown ids are refused (`unknown_action`), things LED does not offer too (`not_offered`). An action whose phase is not switched on is refused (`not_in_this_phase`). Phase 1 switches on only `phase: 1`; later phases add to the set. The Concierge is not an actor before phase 4 (`actor_not_active`).
3. **The table.** The `who` value for the actor. `never` is refused (`not_permitted`). A personal token gets at most what its person's role allows, and never an act that needs a passkey.
4. **The channel.** `channel: browser` needs a person in a signed-in browser, `channel: machine` the `led` command on the machine (`wrong_channel`).
5. **The class.** A derived action gets its class from its rule, per request. Inputs that are missing or unreadable are refused (`class_unknown`); an undeclared job or pipeline is `not_offered`.
6. **The scope.** A token acts itself only with a scope that covers the action's `scope`. A `<source>` part is matched by one concrete name. Without the scope, a **low** act becomes an approval request (`needs_approval`), as 02 and the catalogue header say; a medium or high act, or a low act that binds to `none`, is refused (`scope_missing`). The Concierge acts itself only in mode Autonomous, with the action on its list and the scope held; otherwise its request becomes a proposal, and a proposal needs no scope. Mode Off is refused (`concierge_off`). Then, for a derived action, 02 applies on top of the class it came out at: at medium a token needs approval and the Concierge only proposes; at high a person needs a passkey and a token or the Concierge is refused (`too_high_for_actor`).
7. **Confirmation and approval.** See below.

### The decision values

| Value | Meaning |
|---|---|
| `allow` | Go ahead. The reason is `confirmed` or `approved` when a passkey confirmation or an approval made it so |
| `allow_with_passkey` | Allowed after a fresh passkey confirmation of this exact act. `digest` is what the confirmation must sign; the executor verifies the signature |
| `needs_approval` | A person approves the request in a signed-in browser session. The approval binds to `digest`. Reason `approval_void` means an approval was given but no longer covers the act |
| `draft_only` | The actor may only propose it as a card |
| `refuse` | Not done and not queued. `reason` is a stable code; `policy.reason.<code>` is its text in English and Dutch |

### Approvals bound to the act

The digest covers the action, the target, every parameter, the object revision, the requester, the expiry and what was shown. `approval_binds_to` names what must be in it besides the act: the preview digest (`act_preview`), the expanded effects (`effects_expanded`, as the parameter `expanded_effects`), the task, the grant, the forget scope, or the digest of the approved request. `act` needs nothing more. When anything in the act changes after the approval, for example a scene that now sets one more device, the digest differs and the approval is void. A medium or high approval also needs a passkey confirmation.

## Handlers and the audit log

Action handlers are registered with `@REGISTRY.handler("<action id>")` in `led/common/policy/registry.py`. A registered handler cannot be called directly; `REGISTRY.perform` decides, writes the decision to the audit chain and runs the handler only on `allow`. A test scans `led/` for ways around it: a second registry, reaching into a handler, or an action id used anywhere other than a registration or an `Act`.

Every decision, allowed or refused, can be written with `led.common.policy.record.record`. The entry holds the actor, the action, the target and the decision with its reason, class and digest, never parameter values.

## Tests

`tests/test_policy_table.py` runs over the table: for every action and every actor one test that the table's value comes out, one that the actor is refused once the one thing that lets it in is taken away, and per action one test that access comes first and one that only phase 1 is on by default. Each case has its own test id, `<action>-<actor>`.

## Open points

- Four scopes in the catalogue are written as prose, not as machine names: `vault grant that may delegate`, `write:<folder> (vault grant)`, `use:<consumer> (vault grant)` and `Memory grant for that collection or topic`. Until the vault and Memory designs give them machine names, a token covers one only by holding exactly that text.
