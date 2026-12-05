# 15 Safeguards across domains

[Back to the design index](README.md)

Written on 5 December 2026 after the second independent review ([10](10-review.md#second-review-5-december-2026)). That review found that documents 11 to 14 promised more than they backed with mechanisms. This page supplies the mechanisms. **Where this page and 11, 12, 13 or 14 disagree, this page decides.**

## 1. Three things that were mixed up

"Owner" meant three things. They are now separate, and none implies another.

| Concept | What it is | Who can hold it | What it gives |
|---|---|---|---|
| **Account role** ([02](02-identity-access.md)) | Estate administrator, operator, viewer | People | Rights in the policy table. The administrator's "everything" excludes other people's Memory spaces |
| **Space ownership** | A person's own space in Memory, and what they put in a shared space | People | The only way to read that space. Cannot be granted by an administrator, only by the person |
| **Responsibility** on a thing: accountable, steward, follower | Who decides, who keeps it working, who wants to know | Accountable: a person. Steward and follower: a person or an agent | **Nothing.** No access, no approval authority. It only says where a signal is sent |

The thing-level role called "owner" in [12](12-inventory.md) is renamed **accountable / verantwoordelijke**. Approvals always follow the policy table: an agent never approves.

**Access is checked before anything is shown or sent.** Routing, search results, counts, roll-ups, snippets, digests and the event stream each pass the same check: may this person or token read this thing, and this space? A steward who lost access gets nothing. If nobody who may read the thing is left to route to, the estate administrator receives a notice without content ("a signal in a private space has no recipient") and the signal stays open.

Signals about things in Memory need a Memory scope; `estate:read` does not reach them. In lists and notifications such a signal shows a neutral title ("A document expires on 3 March") until it is opened by someone who may read it.

## 2. Actions are classed by what they cause

The risk class of an action is the class of its **effects**, not of its name.

- A scene or automation has the highest class of anything it can set. A scene that unlocks a door is high, whatever it is called.
- Switching an automation on or off has the class of what the automation does. Switching off the one that arms the alarm is high.
- If the effects cannot be read (a script, a nested automation the adapter cannot expand), LED does not run it. It links to the home system.
- An approval is bound to the revision of the configuration that was shown. If the scene changed since, the approval is void.
- **Direction matters for the house**: making it more closed (lock, close, arm) is medium; making it more open (unlock, open, disarm) is high, a person with a passkey only.
- A route roll-back has the class of the state it restores: back to public is high, like publishing.
- Running a pipeline again is low only when the pipeline is declared to have no deploy, publish or spending step. Unknown is medium.
- Narrowing an agent's scopes or limits is low. Widening is not an edit: it is a new grant, by a person, with a passkey.
- An action is either reversible, with its undo stated, or **declared irreversible**: then it is high and a person confirms it. Forgetting is the main example.

A complete action catalogue, generated from the policy table with for each action its effects, executor, approver and revision binding, is a deliverable of phase 0. The classes in [12](12-inventory.md) are examples until then.

## 3. Memory has its own guard

The vault is safe from a broken web application because another process decides. Memory gets the same shape.

- A worker **`led-memory`** is the only process that can read the archive's catalogue, pages and search. It holds the grants for Memory, as the vault does for secrets ([01](01-architecture.md#process-layout)).
- **Opening a space** is a fresh passkey confirmation by its owner, verified by the worker itself, valid for a limited time. The gateway cannot open a space on its own.
- **Read budgets** are kept by the worker: per session, per token and per day, in items and in volume. They are generous for reading and searching, and far too small to copy an archive. Reaching one raises a signal and stops further reads until the owner confirms.
- **Agents** hold a Memory grant issued by the worker for named collections or topics, with a budget and an end date. They ask; the worker returns passages with their source.
- **What a compromised gateway can still do**, stated plainly: while a person has their space open, it can read as that person, within the budget. It cannot open a space, raise a budget, read another person's space or read at rest.

Until `led-memory` exists, LED shows only the list of collections with their freshness and size: no content.

## 4. Data classes travel with the data

- **The most restrictive rule wins**, in this order: space, collection, room, thing, field. A wider permission lower down never overrides a ban higher up.
- **Derived content inherits.** A passage, a summary, a chat message, an agent's note or a signal built from intimate data is intimate. The worker that produced the content attaches the class and the sources; `led-egress` checks that label, never the caller's word. Content without a label is refused.
- **A conversation is as restricted as the most restricted thing it has read.** Once the Concierge reads intimate data, the rest of that conversation may only go to a destination allowed for intimate data. A fallback model is checked again; there is no silent fallback to a wider provider.
- **A local model is not a free pass.** It runs with the asker's rights and only on the spaces the asker has open. Its prompts and answers are kept under the same class.
- **Other people's data.** A collection is assumed to contain other people's data unless the owner marked it as free of it. Collections that contain it (mail, messages, photos, contacts) cannot be opened to a provider outside the estate at all. The per-collection exception in [11](11-domains.md#the-memory-domain-in-short) applies only to collections marked free of it.
- The same rules hold for House (presence, cameras) and are available to every domain.

## 5. Forgetting is a protocol

- **Lineage.** Every derived fact, index entry, memory-bank entry, page excerpt and agent note records the items it came from.
- **Each adapter declares** what it can delete: the original, its own index, nothing (an outside service).
- **Before confirming**, the person sees the scope: the item, what was derived from it, where copies are, and what LED cannot remove.
- **A durable job** carries out the deletion, retries, and ends per store in one of three outcomes: removed and checked; remains until a named date (a backup that expires); not removable here (a copy held by an outside service, with where to ask).
- **A list of forgotten items** (identifiers only, no content) stops them returning through a re-import, a re-index or a restore from backup. A restore applies the list before LED serves anything.
- Replaced versions of a fact go with it. A switched-off module's data is still forgotten.
- Chat histories and agent notes that quoted the item are covered through lineage; where an agent's own memory lies outside LED, the outcome says so.

## 6. A signal does not give orders

- A signal sent to an agent steward arrives as a task that is **for information or for a draft**. It carries who raised it and from which source.
- An agent acts on a signal without a person only under a **standing rule the owner approved**, which binds: the source, the condition, the thing, the one typed action, and its limits. This is the same list the Concierge's autonomous mode uses ([04](04-concierge.md#modes)); there is one list, not two.
- Policy is checked again when the agent claims the task and when the action runs. A source that may raise signals gains no power to start work.
- Text inside a signal is data, never an instruction.

## 7. Safety signals

Smoke, water, gas, alarm, and any signal a module registers as **safety** (a registration the core reviews) form a fixed category:

- Opens on the first event. No waiting for a second failing check.
- Severity 1, as a floor. Importance, overrides and thresholds cannot lower it.
- Not held by quiet hours, mutes, maintenance windows or the storm guard, and never grouped under another signal.
- Shown above everything in Reception, also above requests.
- Acknowledging says "seen", it does not stop escalation. Escalation continues on its timer until the source reports clear or a person records what was done.
- If the source goes silent while a safety signal is open, that is shown as "unknown, last state: alarm", not as resolved.
- Tested at every gate: a lost event, a source that fails, a channel that is down.

LED remains a second route. The devices and the home system keep their own alarms.

## 8. Modules, stated more exactly

- A module is classed on two axes: **what it can change** (nothing, through typed actions, system rights) and **what data it can read** (public or private; personal; intimate; secret). A module that reads personal or intimate data is not a "display module" however little it changes: it needs a worker boundary of its own or runs inside `led-memory`.
- "Modules talk only through the core's service layer" is about module-to-module calls. The direct protocols between a client and a worker (the vault's listener, Memory's opening of a space) stand as designed in [01](01-architecture.md).
- **Switching a module off** stops its workers, jobs and subscriptions, revokes the credentials and grants issued for it, and settles queued operations one by one as cancelled or completed, never left hanging. Its data is kept, stays under its data class, and remains subject to forgetting.
- Whether an action is high, whether a signal is safety, and what data class a module has are set at a **registration gate in the core** that a person confirms. A module's own description is a request, not a fact.

## 9. Where things live: the hard cases

One identity per real thing, and kinds carry their module's name, so two modules can each have an "item" without confusion (Memory's is renamed **record**).

When one real-world thing serves two purposes, it is **two things with a link**, each with its own access rules. Rights are never merged through a link.

| Case | Decision |
|---|---|
| A document that is both a personal record and a runbook | Two things: the record in Memory, the runbook in Knowledge and records. The runbook may quote; it does not expose the record |
| A person | Three linked things: the account (Security and privacy), the profile (Memory), and for others the contact (Memory) |
| A household project (a renovation) | A project in Studio, with a label. Its private papers are records in Memory |
| "Remind me" | A request in Reception, about whatever thing it concerns. Not a thing of its own |
| A subscription or contract that is not for AI or hosting (insurance, energy, streaming) | A record in Memory with an end date. Hosting and software subscriptions: Infrastructure. Model subscriptions: AI |
| A note made while reading an article | Stays in Personal. Saving it to Memory is an explicit act that makes a new record |
| A scheduled job that calls a model | AI. Every other scheduled job: Infrastructure |
| Where something is (L13) | An optional fact on any thing. A home address or a room with a person in it is personal data. Location never decides the domain or who may act |

## 10. Daily use on a phone: flows that must pass

Search is in the header on every screen size; [06](06-interface.md) is corrected. These flows are acceptance tests, in both languages, on the supported phones:

1. **A notification is tapped while the session has expired.** After sign-in the person lands on the signal, not on the front page.
2. **The phone is not on the private network.** The page says so in one sentence and what to do. No endless spinner.
3. **An approval is interrupted** (the phone locks, the connection drops). On return the page shows one of: not carried out, carried out, needs checking. The operation's identifier makes this certain ([01](01-architecture.md)).
4. **A double tap** on an action runs it once.
5. **An alert arrives but LED cannot be reached.** The notification alone says what, which thing, how bad and since when.
6. **The lock screen.** A notification shows no intimate content and no detail that helps a thief ("the front door is unlocked" appears only after unlocking the phone; the lock screen says "House: act now").

## 11. Lessons from the landscape, after review

This replaces the status column in [14](14-landscape.md#what-changes-in-the-design).

| # | Lesson | Decision |
|---|---|---|
| L2 | Data policy per thing or room | **Changed**: the precedence and inheritance rules of section 4 |
| L3 | `led.yaml` per repository | **Changed**: a suggestion only. Schema-checked, shown with its source and as a difference, accepted by a person. It can never set a steward, a grant, a destination or a check by itself |
| L4 | Scorecards | **Changed**: a few checks per kind, each with "does not apply", each naming who can fix it |
| L5 | Read from existing monitors | **Adopted**, with source authority, freshness and handling of doubles as in [03](03-modules.md#observations) |
| L6 | Discovery from container labels | **Changed**: discovered things are staged. No probing, routing or tasks until a person accepts |
| L7 | ntfy as first push channel | **Changed**: a candidate. Chosen only after delivery tests, private topics with their own access, and the lock-screen rule of section 10 |
| L8 | Intended next to observed state | **Changed**: intent is versioned and approved by the owner. LED reports the difference and never repairs it by itself |
| L9 | A check from outside | **Adopted**: from a place that does not fail together with the estate, for targets the owner approved. It never implies making something public |
| L10 | A status view for others | **Deferred** until audience and fields are specified |
| L11 | "Sign in with LED" | **Out of this design.** A separate proposal later, with its own threat model |
| L12 | Own routing or an existing gateway | **Changed**: any gateway must meet the same rules for destination, retention, credentials and data class on every route behind it, or it is not used |
| L13 | Location | **Adopted** as in section 9 |

## 12. Gates for Memory and House

Added to the roadmap ([07](07-migration-roadmap.md#gates-for-memory-and-house)). Each is passed separately, with its threat-model checks and policy tests, before real data or real control is connected.

| Gate | Passes when |
|---|---|
| **House, reading** | Presence and camera states are classed and withheld from providers; safety signals pass the tests of section 7 |
| **House, controls** | Effects are read for every scene and automation offered; unknown effects are refused; opening actions need a passkey verified by the executing worker; the Concierge cannot reach them in any mode |
| **Memory, reading** | `led-memory` enforces opening and budgets; a test with a taken-over gateway reads no closed space; one owner cannot read another's space, also through search, counts and the Concierge |
| **Memory, agents** | Grants per collection with budget; labels reach `led-egress`; a conversation that read intimate data cannot reach a provider that is not allowed |
| **Memory, forgetting** | A forgotten record is gone from archive, indexes, banks and notes, does not return after re-import or restore, and the outcome per store is truthful |
