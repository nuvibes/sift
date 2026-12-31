<script lang="ts">
	import { untrack } from 'svelte';
	import { Button, Problem, SectionHeading } from '$lib/components/common';
	import Scroller from '$lib/components/common/Scroller.svelte';
	/*
	 * Who can see this, and the two ways of changing it, for any kind of thing or selection. Not
	 * shared is no row; Shared hands it over; Restricted promises never. Nothing is written until
	 * Apply, and the server decides everything.
	 */
	import Icon from '$lib/components/Icon.svelte';
	import UserManagementLink from '$lib/components/UserManagementLink.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import SharingHelp from '$lib/components/SharingHelp.svelte';
	import { sayStillHidden } from '$lib/library/hiding';
	import { libraryChanges, settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { saveProblem } from '$lib/entity/records.svelte';
	import { loadCounts } from '$lib/entity/related.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import {
		fetchUsers,
		fetchGrants,
		fetchSources,
		fetchVaultSources,
		beatenBy,
		breadthOf,
		canUnhide,
		hiddenLabel,
		opens,
		includesSitesWithin,
		put,
		putAll,
		sharingSaid,
		readingOf,
		sourceHref,
		sourceLabel,
		subjectOf,
		unhide,
		type Effect,
		type Grant,
		type GrantSource,
		type Reading,
		type ShareTarget,
		type ShareableUser,
		type ShareableType,
		type SharingReason,
		type Standing,
		type VaultSource
	} from '$lib/library/sharing';
	import { HIDDEN_EXPLAINS, HIDDEN_VERB } from '$lib/library/sharing-marks';
	import {
		fetchGroupGrants,
		fetchGroups,
		groupReadingOf,
		groupsSaid,
		guestsSaid,
		isDirect,
		putGroup,
		putGroupAll,
		throughOf,
		type GroupGrant,
		type GuestGroup
	} from '$lib/library/guest-groups';
	import { noPlace } from '$lib/settings-ui/settings-path';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		targets: ShareTarget[];
		/** Only on an Apply that wrote something; cancelling keeps the caller's selection. */
		onapplied?: () => void;
	}

	let { open = $bindable(false), targets, onapplied }: Props = $props();

	/* Opened from a settings pane too, and its headings name no setting. */
	noPlace();

	let users = $state<ShareableUser[]>([]);
	let recorded = $state<Grant[][]>([]);
	/* Every grant that REACHES the thing, asked only for one thing. */
	let sources = $state<GrantSource[]>([]);
	/* What is CONCEALING it; empty means nothing, or a shut vault that names nothing. */
	let concealing = $state<VaultSource[]>([]);
	let staged = $state<Record<string, Standing>>({});
	/* The groups of guests, what each holds on each thing, and the choices not yet applied. */
	let groups = $state<GuestGroup[]>([]);
	let groupRecorded = $state<GroupGrant[][]>([]);
	let groupStaged = $state<Record<string, Standing>>({});
	let groupsFailed = $state(false);
	let groupsFailure = $state<unknown>(null);
	let loading = $state(false);
	let failed = $state(false);
	let failure = $state<unknown>(null);
	let saving = $state(false);
	let unhiding = $state<string | null>(null);
	let within = $state(0);

	/* Guests only: an admin is past every rule, and the server refuses such a grant. */
	const guests = $derived(users.filter((user) => user.role === 'guest'));
	const subject = $derived(subjectOf(targets));
	/* What the panel is open on, by value: a page's read again of the same things clears no choice. */
	const about = $derived(JSON.stringify(targets.map(({ type, id }) => [type, id])));
	const changes = $derived(Object.keys(staged).length + Object.keys(groupStaged).length);
	/* What was made to each guest themselves: the two buttons on a guest's row set only that. */
	const direct = $derived(recorded.map((grants) => grants.filter(isDirect)));

	/* Two lists are told apart by a heading each; guests alone need none. */
	const sectioned = $derived(groups.length > 0 || groupsFailed);

	const SAID: Record<Reading, string> = {
		shared: 'Shared',
		restricted: 'Restricted',
		mixed: 'Mixed',
		private: 'Not shared'
	};

	const nothingToDecide = $derived(!loading && !failed && guests.length === 0);

	$effect(() => {
		const asked = about;
		if (!open || asked === '[]') return;
		const opened = untrack(() => targets);
		void (async () => {
			loading = true;
			failed = false;
			staged = {};
			// Cleared on the way in, or the hidden block would describe the last thing.
			concealing = [];
			try {
				const [everybody, current, from, hiddenBy] = await Promise.all([
					fetchUsers(),
					Promise.all(opened.map((target) => fetchGrants(target))),
					opened.length === 1 ? fetchSources(opened[0]) : Promise.resolve([]),
					opened.length === 1 ? fetchVaultSources(opened[0]) : Promise.resolve([])
				]);
				// Opened on something else since: these are the last thing's.
				if (about !== asked) return;
				users = everybody;
				recorded = current;
				sources = from;
				concealing = hiddenBy;
			} catch (error) {
				if (about === asked) [failed, failure] = [true, error];
			} finally {
				if (about === asked) loading = false;
			}
		})();
	});

	/* The groups, read apart so they cannot fail the panel; a failure is said in their place. */
	async function readGroups(opened: ShareTarget[]) {
		const asked = about;
		try {
			const [every, held] = await Promise.all([
				fetchGroups(),
				Promise.all(opened.map((target) => fetchGroupGrants(target)))
			]);
			if (about !== asked) return;
			groups = every;
			groupRecorded = held;
			groupsFailed = false;
		} catch (error) {
			if (about === asked) [groupsFailed, groupsFailure] = [true, error];
		}
	}

	$effect(() => {
		if (!open || about === '[]') return;
		groupStaged = {};
		void readGroups(untrack(() => targets));
	});

	/* The bell this panel rang itself, which it has already drawn. */
	let rang = -1;
	whenChanged(libraryChanges, () => {
		const opened = targets;
		const asked = about;
		if (!open || opened.length === 0 || loading || saving) return;
		if (libraryChanges.generation === rang) return;
		void readGroups(opened);
		void Promise.all([
			fetchUsers(),
			Promise.all(opened.map((target) => fetchGrants(target))),
			opened.length === 1 ? fetchSources(opened[0]) : Promise.resolve([]),
			opened.length === 1 ? fetchVaultSources(opened[0]) : Promise.resolve([])
		])
			.then(([everybody, current, from, hiddenBy]) => {
				if (about !== asked || !open) return;
				const same = (held: unknown, read: unknown) =>
					JSON.stringify(held) === JSON.stringify(read);
				if (!same(users, everybody)) users = everybody;
				if (!same(recorded, current)) recorded = current;
				if (!same(sources, from)) sources = from;
				if (!same(concealing, hiddenBy)) concealing = hiddenBy;
			})
			.catch(() => {
				// The panel as drawn stays.
			});
	});

	/* A guest's sign-in turned on or off rings the settings bell alone. */
	whenChanged(settingChanges, () => {
		const asked = about;
		if (!open) return;
		void fetchUsers()
			.then((everybody) => {
				if (about === asked) users = everybody;
			})
			.catch(() => {
				// The panel as drawn stays.
			});
	});

	/*
	 * The Sites within ONE site (`sites_within`, the tab's own number); its own effect, so it
	 * cannot fail the panel.
	 */
	$effect(() => {
		const only = targets.length === 1 && targets[0].type === 'site' ? targets[0].id : null;
		if (!open || !only) {
			within = 0;
			return;
		}
		let current = true;
		void loadCounts('site', only).then((counts) => {
			if (current) within = counts.sites_within ?? 0;
		});
		return () => {
			current = false;
		};
	});

	/** What is recorded ON the thing, which is what the two buttons change. */
	function localReading(user: ShareableUser): Reading {
		return staged[user.id] ?? readingOf(direct, user.id);
	}

	/** What a group holds on the thing, the staged choice first. */
	function groupReading(group: GuestGroup): Reading {
		return groupStaged[group.id] ?? groupReadingOf(groupRecorded, group.id);
	}

	function chooseGroup(group: GuestGroup, word: Standing) {
		setGroup(group, groupReading(group) === word ? 'private' : word);
	}

	function setGroup(group: GuestGroup, desired: Standing) {
		// Nothing is chosen while the last choices are being written.
		if (saving) return;
		const next = { ...groupStaged };
		if (desired === groupReadingOf(groupRecorded, group.id)) delete next[group.id];
		else next[group.id] = desired;
		groupStaged = next;
	}

	/** The groups that give this guest the thing, with what each gives, as recorded. */
	function through(user: ShareableUser): { group_id: string; name: string; effect: Effect }[] {
		return (recorded[0] ?? [])
			.filter((grant) => grant.subject_user_id === user.id)
			.flatMap((grant) => throughOf(grant).map((one) => ({ ...one, effect: grant.effect })));
	}

	/**
	 * The groups a guest still sees the thing through once the share made to them is taken off:
	 * that press alone would change nothing they see.
	 */
	function stillThrough(user: ShareableUser): { group_id: string; name: string }[] {
		if (staged[user.id] !== 'private' || readingOf(direct, user.id) !== 'shared') return [];
		return through(user).filter(
			(one) => one.effect === 'share' && (groupStaged[one.group_id] ?? 'shared') === 'shared'
		);
	}

	function stopSharingWith(groupId: string) {
		groupStaged = { ...groupStaged, [groupId]: 'private' };
	}

	/** The word beside the name: the outcome, counting everything above; the staged choice wins. */
	function reading(user: ShareableUser): Reading {
		const chosen = staged[user.id];
		if (chosen === 'shared' || chosen === 'restricted') return chosen;
		/* Taking the local decision off leaves whatever reaches it from elsewhere. */
		if (chosen === 'private') return elsewhere(user);
		const decisive = sources.find((source) => source.subject_user_id === user.id && source.decides);
		if (decisive) return decisive.effect === 'restrict' ? 'restricted' : 'shared';
		return readingOf(recorded, user.id);
	}

	function wordToEffect(word: Reading): Effect | null {
		if (word === 'shared') return 'share';
		if (word === 'restricted') return 'restrict';
		return null;
	}

	/** The resolver's ladder less its first rung, as a preview. */
	function elsewhere(user: ShareableUser): Reading {
		const reaching = sources.filter((source) => source.subject_user_id === user.id && !source.here);
		/* A group's choice not yet applied counts as it will stand. */
		const given = through(user).flatMap((one) => {
			const chosen = groupStaged[one.group_id];
			if (chosen === undefined) return [{ effect: one.effect }];
			if (chosen === 'private') return [];
			return [{ effect: chosen === 'restricted' ? ('restrict' as const) : ('share' as const) }];
		});
		if ([...reaching, ...given].some((one) => one.effect === 'restrict')) return 'restricted';
		if (reaching.length > 0 || given.length > 0) return 'shared';
		return 'private';
	}

	/** Restricts first; every grant that reaches the file is listed. */
	function reasons(user: ShareableUser): SharingReason[] {
		const kind = targets[0]?.type ?? 'item';
		const chosen = staged[user.id];
		const decisive = wordToEffect(reading(user));
		const held = (source: GrantSource) =>
			(recorded[0] ?? []).find(
				(grant) => grant.subject_user_id === user.id && grant.effect === source.effect
			);
		return (
			sources
				.filter((source) => source.subject_user_id === user.id)
				/* A staged decision replaces the line describing the current one. */
				.filter((source) => !(chosen !== undefined && source.here))
				/* A grant on the thing itself that only a group gives is said by its group below. */
				.filter((source) => !(source.here && held(source) && !isDirect(held(source) as Grant)))
				// In force first, then narrowest-first: the resolver's order.
				.sort((a, b) => Number(b.decides) - Number(a.decides) || breadthOf(a) - breadthOf(b))
				.map((source) => {
					const decides = chosen === undefined ? source.decides : source.effect === decisive;
					const words = sourceLabel(source, kind);
					return {
						effect: source.effect,
						verb: source.effect === 'restrict' ? 'Restricted' : 'Shared',
						lead: words.lead,
						name: words.name,
						...opens(words, source),
						here: source.here,
						decides,
						why: decides ? '' : beatenBy(source)
					};
				})
				.concat(
					through(user).map((one) => ({
						effect: one.effect,
						verb: one.effect === 'restrict' ? 'Restricted' : 'Shared',
						lead: `through ${one.name}`,
						name: null,
						type: kind,
						id: null,
						here: false,
						decides: one.effect === decisive,
						why:
							one.effect === decisive
								? ''
								: 'Has no effect, because Restricted always overrides Shared'
					}))
				)
		);
	}

	/**
	 * Three states on two buttons: pressing the lit one turns it off; both together is never
	 * offered.
	 */
	function choose(user: ShareableUser, word: Standing) {
		// Against what is recorded HERE, not the resolved answer.
		setGuest(user, localReading(user) === word ? 'private' : word);
	}

	function setGuest(user: ShareableUser, desired: Standing) {
		const stored = readingOf(direct, user.id);
		// Choosing back what is recorded is not a change.
		const next = { ...staged };
		if (desired === stored) delete next[user.id];
		else next[user.id] = desired;
		staged = next;
	}

	/** Out of the vault from the line naming it, immediately: it is not a grant to stage. */
	async function takeOut(source: VaultSource) {
		unhiding = source.source_id;
		try {
			sayStillHidden(source, await unhide(source));
			concealing = concealing.filter((each) => each.source_id !== source.source_id);
			libraryChanges.changed();
			rang = libraryChanges.generation;
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't unhide what you chose"), {
				tone: 'error',
				failure: error
			});
		} finally {
			unhiding = null;
		}
	}

	function cancel() {
		staged = {};
		groupStaged = {};
		open = false;
	}

	async function apply() {
		if (changes === 0) {
			open = false;
			return;
		}
		saving = true;
		let task = false;
		try {
			for (const [groupId, desired] of Object.entries(groupStaged)) {
				const handed =
					targets.length === 1
						? await putGroup(targets[0], groupId, desired, groupRecorded[0] ?? [])
						: await putGroupAll(targets, groupId, desired, groupRecorded);
				task = handed || task;
			}
			for (const [subjectUserId, desired] of Object.entries(staged)) {
				const handed =
					targets.length === 1
						? await put(targets[0], subjectUserId, desired, direct[0] ?? [])
						: await putAll(targets, subjectUserId, desired, direct);
				task = handed || task;
			}
			// Tiles' badges and who sees what both move.
			libraryChanges.changed();
			const who = {
				groups: groups.filter((one) => one.id in groupStaged),
				guests: users.filter((one) => one.id in staged)
			};
			const said = sharingSaid(targets, who, task);
			staged = {};
			groupStaged = {};
			open = false;
			// Said out loud: nothing on this screen moves.
			toasts.show(said, { tone: 'success' });
			onapplied?.();
		} catch (error) {
			toasts.show(saveProblem(error, "The sharing change couldn't be saved"), {
				tone: 'error',
				failure: error
			});
		} finally {
			saving = false;
		}
	}
</script>

<!-- A link where the thing has a page (`sourceHref`), closing the panel on the way. -->
{#snippet named(type: ShareableType, id: string | null, label: string)}
	{@const href = sourceHref(type, id)}
	{#if href}
		<a class="named" {href} onclick={() => (open = false)}>{label}</a>
	{:else}
		<span class="named">{label}</span>
	{/if}
{/snippet}

{#snippet management()}
	<UserManagementLink {changes} onleave={cancel} />
{/snippet}

{#snippet whys(word: Reading, given: SharingReason[])}
	<!-- POSITION in the key: neither words nor names are unique. -->
	{#each given as reason, at (`${at}:${reason.verb}${reason.lead}${reason.name ?? ''}`)}
		{#if reason.decides}
			<span class="reason">
				<!--
				Weight on the verb and the name, never a whole red line. The
				verb the line above already says is not said again.
				-->
				{#if reason.verb.toLowerCase() !== word}
					<span class="verb" data-effect={reason.effect}>{reason.verb}</span>
				{/if}
				{reason.lead}
				{#if reason.name}
					{@render named(reason.type, reason.id, reason.name)}
				{/if}
			</span>
		{:else}
			<Tooltip label={reason.why} placement="bottom">
				<span class="reason beaten">
					<span class="verb">{reason.verb}</span>
					{reason.lead}
					{#if reason.name}
						{@render named(reason.type, reason.id, reason.name)}
					{/if}
				</span>
			</Tooltip>
		{/if}
	{/each}
{/snippet}

{#snippet notes(user: ShareableUser)}
	{#if user.disabled}
		<p class="signin-off">
			This guest's sign-in is turned off, so they see nothing until you turn on sign-in in {@render management()}.
		</p>
	{/if}
	<!-- Taking off their own share while a group still gives it changes nothing
	     they see: said under the row, with the press that does. -->
	{#each stillThrough(user) as one (one.group_id)}
		<p class="still">
			<span>
				{user.disabled
					? `This is still shared with ${user.username}`
					: `${user.username} still sees this`} through the group {one.name}. To stop that, remove
				{user.username} from the group in
				{@render management()}, or stop sharing with the whole group.
			</span>
			<Button onclick={() => stopSharingWith(one.group_id)}>
				Stop sharing with {one.name}
			</Button>
		</p>
	{/each}
{/snippet}

<!-- The groups and the guests, each a name, its standing in words, and Share and Restrict. -->
{#snippet rows()}
	{#if sectioned}
		<SectionHeading level={3}>Groups</SectionHeading>
		<ul class="rows" aria-label="Groups">
			{#each groups as group (group.id)}
				{@const held = groupReading(group)}
				<li class="row" data-kind="group">
					<span class="who">
						<span class="name">{group.name}</span>
						<span class="kind">Group of {guestsSaid(group.members)}</span>
						<span class="standing" data-standing={held}>
							{SAID[held]}
						</span>
					</span>
					<span class="choices">
						<Button
							class="choice"
							icon="group"
							pressed={held === 'shared'}
							aria-label="Share with {group.name}"
							onclick={() => chooseGroup(group, 'shared')}
						>
							Share
						</Button>
						<Button
							class="choice restrict"
							icon="block"
							pressed={held === 'restricted'}
							aria-label="Restrict for {group.name}"
							onclick={() => chooseGroup(group, 'restricted')}
						>
							Restrict
						</Button>
					</span>
				</li>
			{/each}
			{#if groupsFailed}
				<li class="row">
					<Problem failure={groupsFailure} message="The groups couldn't be loaded." />
				</li>
			{/if}
		</ul>
	{/if}
	{#if guests.length > 0}
		{#if sectioned}<SectionHeading level={3}>Guests</SectionHeading>{/if}
		<ul class="rows" aria-label="Guests">
			{#each guests as user (user.id)}
				{@const word = reading(user)}
				{@const local = localReading(user)}
				{@const shared = local === 'shared'}
				{@const restricted = local === 'restricted'}
				{@const reachedShare = !shared && word === 'shared'}
				{@const reachedRestrict = !restricted && word === 'restricted'}
				<!-- Recorded here and BEATEN by something that outranks it. -->
				{@const beatenShare = shared && word !== 'shared'}
				{@const beatenRestrict = restricted && word !== 'restricted'}
				<!-- The word is the OUTCOME; the buttons are what is set HERE. -->
				<li class="row">
					<span class="who">
						<span class="name">{user.username}</span>
						<span class="standing" data-standing={word}>
							{SAID[word]}
						</span>

						{@render whys(word, reasons(user))}
					</span>

					<span class="choices">
						<Button
							class="choice {reachedShare ? 'reached' : ''} {beatenShare ? 'beaten' : ''}"
							icon="group"
							pressed={shared && !beatenShare}
							disabled={momentary(saving)}
							onclick={() => choose(user, 'shared')}
						>
							Share
						</Button>
						<Button
							class="choice restrict {reachedRestrict ? 'reached' : ''} {beatenRestrict
								? 'beaten'
								: ''}"
							icon="block"
							pressed={restricted && !beatenRestrict}
							disabled={momentary(saving)}
							onclick={() => choose(user, 'restricted')}
						>
							Restrict
						</Button>
					</span>
					{@render notes(user)}
				</li>
			{/each}
		</ul>
	{/if}
{/snippet}

{#snippet answers()}
	<div class="buttons">
		<!-- ONE BUTTON when there is nothing to decide. -->
		{#if nothingToDecide}
			<Button tone="primary" onclick={cancel}>Close</Button>
		{:else}
			<Button onclick={cancel}>Cancel</Button>
			<Button tone="primary" disabled={momentary(saving || loading)} onclick={() => void apply()}>
				Apply{changes > 0 ? ` (${changes})` : ''}
			</Button>
		{/if}
	</div>
{/snippet}

<Modal
	bind:open
	onOpenChange={(next) => {
		if (!next) {
			staged = {};
			groupStaged = {};
		}
	}}
	title="Sharing"
	description={subject}
	sheetClass="share-sheet"
	scrolls={phoneWidth.yes}
	footer={phoneWidth.yes ? answers : undefined}
>
	<!--
	What is hiding this from YOU, above the rows because it outranks them; solid where it is on this
	very thing.
	-->
	{#if concealing.length > 0}
		<ul class="hidden-by">
			{#each concealing as source, at (`${at}:${source.source_type}:${source.source_id ?? ''}`)}
				{@const words = hiddenLabel(source, targets[0]?.type ?? 'item')}
				{@const to = opens(words, source)}
				<li>
					<Icon name="visibility_off" size={16} filled={source.here} />
					<span class="said">
						<span class="verb hidden-verb">{HIDDEN_VERB}</span>
						{words.lead}
						{#if words.name}
							{@render named(to.type, to.id, words.name)}
						{/if}
					</span>
					{#if canUnhide(source)}
						<!-- On each line: unhiding the folder is not unhiding the file. -->
						<Button
							icon="visibility"
							disabled={momentary(unhiding !== null)}
							onclick={() => void takeOut(source)}
						>
							Unhide
						</Button>
					{/if}
				</li>
			{/each}
			<li class="explains">{HIDDEN_EXPLAINS}</li>
		</ul>
	{/if}

	<!-- What else a Site's decision covers: the Sites within it. -->
	{#if includesSitesWithin(within)}
		<p class="reaches">
			<Icon name="hub" size={16} />
			<span>{includesSitesWithin(within)}</span>
		</p>
	{/if}

	{#if loading}
		<p class="note">Loading&hellip;</p>
	{:else if failed}
		<Problem
			{failure}
			message="The guests couldn't be loaded. Close this panel and open it again."
		/>
	{:else if guests.length === 0 && groups.length === 0}
		<!-- No guests is the ordinary state: said as a fact. -->
		<p class="note">
			You have no guests to share with yet. Add a guest in
			{@render management()}, and the guest appears here.
		</p>
	{:else}
		<!-- ONE list for every width, so a phone's presses are a wide window's. A phone's sheet is
		     the one thing that scrolls there, so the list is not a scroller of its own. -->
		{#if phoneWidth.yes}
			{@render rows()}
		{:else}
			<div class="rows-box">
				<Scroller>{@render rows()}</Scroller>
			</div>
		{/if}

		<!-- The same rows at every width; a phone folds the long explanation under them. -->
		<SharingHelp folded={phoneWidth.yes} {subject} several={targets.length > 1} />
	{/if}

	{#if !phoneWidth.yes}{@render answers()}{/if}
</Modal>

<style>
	:global(.share-sheet) {
		/* The width only; `.sheet` clamps it (app.css). */
		--sheet-inline: 460px;
	}

	/* The room under the list is outside the box that scrolls, so its last row in view stops short
	   of the note as the end of the list does. */
	.rows-box {
		margin-block-end: var(--space-4);
	}

	.rows-box .rows:last-child {
		margin-block-end: 0;
	}

	/* The bar floats over the content: room for it, as every sheet's scrolling body has
	   (`.sheet-scroll-view` in app.css). */
	.rows-box :global([data-scroll-area-viewport]) {
		padding-inline-end: var(--space-3);
	}

	/* The cap on the box that SCROLLS, anchored to `.rows-box`; on the `<ul>` it would spill. */
	.rows-box :global(.scroll-root) {
		max-block-size: 40vh;
	}

	.rows {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0 0 var(--space-4);
		padding: 0;
		list-style: none;
	}

	.row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		/* The names start where their heading does. */
		padding-block: var(--space-2);
		flex-wrap: wrap;
	}

	/* Every row gives its words the same room, so the presses sit at the right of each or under
	   each, never one row one way and the next the other. */
	.who {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
		flex: 1 1 10rem;
		min-inline-size: 0;
	}

	.name {
		font: var(--text-label);
		color: var(--sift-ink);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.reason {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	/* Beaten: no green "Shared" on a line doing nothing. */
	/* How many guests a group holds, quieter than the name. */
	.kind {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	/* A share that stays through a group, under the reasons: the sentence, then its press. */
	/* Under the row, its whole width: the sentence, then the press that ends it. */
	.still {
		flex: 1 0 100%;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	/* Under the row too, the sentence alone. */
	.signin-off {
		flex: 1 0 100%;
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	/* The link's reach on a phone, which the end of the list would cut. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.signin-off {
			padding-block-end: var(--space-2);
		}
	}

	.reason.beaten,
	.reason.beaten .verb,
	.reason.beaten .named {
		color: var(--sift-ink-3);
	}

	/* What is hiding this, a fact rather than a control, above the users. */
	.hidden-by {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0 0 var(--space-4);
		padding: var(--space-3);
		list-style: none;
		border-radius: var(--radius-md);
		background: var(--sift-surface-3);
	}

	.hidden-by li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.hidden-by .explains {
		color: var(--sift-ink-3);
		padding-block-start: var(--space-1);
		padding-inline-start: calc(16px + var(--space-2));
	}

	.hidden-verb {
		color: var(--sift-ink);
	}

	/* The thing pointed at carries the weight, not the verb, which never varies. */
	.named {
		font-weight: 600;
		color: var(--sift-ink);
	}

	a.named {
		text-decoration: none;
		border-radius: var(--radius-sm);
		transition: color var(--dur-instant) var(--ease);
	}

	a.named:hover {
		color: var(--sift-ink);
		text-decoration: underline;
	}

	a.named:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	/* A quiet way out, pushed over by the sentence growing. */
	.said {
		display: inline-flex;
		align-items: baseline;
		gap: var(--word-gap);
		flex-wrap: wrap;
		min-width: 0;
		margin-inline-end: auto;
	}

	.verb[data-effect='share'] {
		color: var(--sift-ok);
	}

	.verb[data-effect='restrict'] {
		color: var(--sift-bad-text);
	}

	.standing {
		display: flex;
		align-items: baseline;
		gap: var(--space-2);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.standing[data-standing='shared'] {
		color: var(--sift-ok);
	}

	.standing[data-standing='restricted'] {
		color: var(--sift-bad-text);
	}

	.choices {
		display: flex;
		gap: var(--space-1);
		flex: none;
	}

	/* One width for both, so the row does not jump; `:global` for the shared button. */
	.choices :global(.choice) {
		min-inline-size: var(--choice-width);
	}

	/* In force from elsewhere: a tint, since this button does not undo it. */
	.choices :global(.choice.reached) {
		border-color: var(--sift-accent);
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}

	.choices :global(.choice.restrict.reached) {
		border-color: var(--sift-bad-text);
		background: var(--sift-bad-bg);
		color: var(--sift-bad-text);
	}

	.choices :global(.choice[aria-pressed='true']) {
		border-color: transparent;
		background: var(--sift-accent);
		color: var(--primary-foreground);
	}

	/* The label token for this fill: 3.29:1. */
	.choices :global(.choice.restrict[aria-pressed='true']) {
		background: var(--sift-bad);
		color: var(--destructive-foreground);
	}

	.choices :global(.choice.beaten) {
		background: none;
		border-color: var(--sift-line);
		color: var(--sift-ink-3);
	}

	.note {
		margin: 0 0 var(--space-4);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.reaches {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin: 0 0 var(--space-3);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	:global(.share-sheet .confirm:disabled) {
		opacity: 0.5;
		cursor: default;
	}
</style>
