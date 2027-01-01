<script lang="ts">
	import { untrack } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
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
		onapplied?: () => void;
	}

	let { open = $bindable(false), targets, onapplied }: Props = $props();

	noPlace();

	let users = $state<ShareableUser[]>([]);
	let recorded = $state<Grant[][]>([]);
	let sources = $state<GrantSource[]>([]);
	let concealing = $state<VaultSource[]>([]);
	let staged = $state<Record<string, Standing>>({});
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

	const guests = $derived(users.filter((user) => user.role === 'guest'));
	const subject = $derived(subjectOf(targets));
	const about = $derived(JSON.stringify(targets.map(({ type, id }) => [type, id])));
	const changes = $derived(Object.keys(staged).length + Object.keys(groupStaged).length);
	const direct = $derived(recorded.map((grants) => grants.filter(isDirect)));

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
			concealing = [];
			try {
				const [everybody, current, from, hiddenBy] = await Promise.all([
					fetchUsers(),
					Promise.all(opened.map((target) => fetchGrants(target))),
					opened.length === 1 ? fetchSources(opened[0]) : Promise.resolve([]),
					opened.length === 1 ? fetchVaultSources(opened[0]) : Promise.resolve([])
				]);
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
			.catch(() => {});
	});

	whenChanged(settingChanges, () => {
		const asked = about;
		if (!open) return;
		void fetchUsers()
			.then((everybody) => {
				if (about === asked) users = everybody;
			})
			.catch(() => {});
	});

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

	function localReading(user: ShareableUser): Reading {
		return staged[user.id] ?? readingOf(direct, user.id);
	}

	function groupReading(group: GuestGroup): Reading {
		return groupStaged[group.id] ?? groupReadingOf(groupRecorded, group.id);
	}

	function chooseGroup(group: GuestGroup, word: Standing) {
		setGroup(group, groupReading(group) === word ? 'private' : word);
	}

	function setGroup(group: GuestGroup, desired: Standing) {
		if (saving) return;
		const next = { ...groupStaged };
		if (desired === groupReadingOf(groupRecorded, group.id)) delete next[group.id];
		else next[group.id] = desired;
		groupStaged = next;
	}

	function through(user: ShareableUser): { group_id: string; name: string; effect: Effect }[] {
		return (recorded[0] ?? [])
			.filter((grant) => grant.subject_user_id === user.id)
			.flatMap((grant) => throughOf(grant).map((one) => ({ ...one, effect: grant.effect })));
	}

	function stillThrough(user: ShareableUser): { group_id: string; name: string }[] {
		if (staged[user.id] !== 'private' || readingOf(direct, user.id) !== 'shared') return [];
		return through(user).filter(
			(one) => one.effect === 'share' && (groupStaged[one.group_id] ?? 'shared') === 'shared'
		);
	}

	function stopSharingWith(groupId: string) {
		groupStaged = { ...groupStaged, [groupId]: 'private' };
	}

	function reading(user: ShareableUser): Reading {
		const chosen = staged[user.id];
		if (chosen === 'shared' || chosen === 'restricted') return chosen;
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

	function elsewhere(user: ShareableUser): Reading {
		const reaching = sources.filter((source) => source.subject_user_id === user.id && !source.here);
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

	function reasons(user: ShareableUser): SharingReason[] {
		const kind = targets[0]?.type ?? 'item';
		const chosen = staged[user.id];
		const decisive = wordToEffect(reading(user));
		const held = (source: GrantSource) =>
			(recorded[0] ?? []).find(
				(grant) => grant.subject_user_id === user.id && grant.effect === source.effect
			);
		return sources
			.filter((source) => source.subject_user_id === user.id)
			.filter((source) => !(chosen !== undefined && source.here))
			.filter((source) => !(source.here && held(source) && !isDirect(held(source) as Grant)))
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
							: 'This has no effect, because Restricted always overrides Shared'
				}))
			);
	}

	function choose(user: ShareableUser, word: Standing) {
		setGuest(user, localReading(user) === word ? 'private' : word);
	}

	function setGuest(user: ShareableUser, desired: Standing) {
		const stored = readingOf(direct, user.id);
		const next = { ...staged };
		if (desired === stored) delete next[user.id];
		else next[user.id] = desired;
		staged = next;
	}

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
			libraryChanges.changed();
			const who = {
				groups: groups.filter((one) => one.id in groupStaged),
				guests: users.filter((one) => one.id in staged)
			};
			const said = sharingSaid(targets, who, task);
			staged = {};
			groupStaged = {};
			open = false;
			toasts.show(said, { tone: 'success' });
			onapplied?.();
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't save your sharing changes"), {
				tone: 'error',
				failure: error
			});
		} finally {
			saving = false;
		}
	}
</script>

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
	{#each given as reason, at (`${at}:${reason.verb}${reason.lead}${reason.name ?? ''}`)}
		{#if reason.decides}
			<span class="reason">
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
			This guest can't see anything because their sign-in is off. Turn it on in {@render management()}.
		</p>
	{/if}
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

{#snippet rows()}
	{#if sectioned}
		<SectionHeading level={3}>Groups</SectionHeading>
		<ul class="rows" aria-label="Groups">
			{#each groups as group (group.id)}
				{@const held = groupReading(group)}
				<li class="row" data-kind="group">
					<span class="who">
						<span class="name">{group.name}</span>
						<span class="kind">{guestsSaid(group.members)}</span>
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
					<Problem failure={groupsFailure} message="Sift couldn't load your groups." />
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
				{@const beatenShare = shared && word !== 'shared'}
				{@const beatenRestrict = restricted && word !== 'restricted'}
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
			message="Sift couldn't load your guests. Close this panel and open it again."
		/>
	{:else if guests.length === 0 && groups.length === 0}
		<p class="note">
			You don't have any guests yet. Add one in
			{@render management()}to share with them.
		</p>
	{:else}
		{#if phoneWidth.yes}
			{@render rows()}
		{:else}
			<div class="rows-box">
				<Scroller>{@render rows()}</Scroller>
			</div>
		{/if}

		<SharingHelp folded={phoneWidth.yes} {subject} several={targets.length > 1} />
	{/if}

	{#if !phoneWidth.yes}{@render answers()}{/if}
</Modal>

<style>
	:global(.share-sheet) {
		--sheet-inline: 460px;
	}

	.rows-box {
		margin-block-end: var(--space-4);
	}

	.rows-box .rows:last-child {
		margin-block-end: 0;
	}

	.rows-box :global([data-scroll-area-viewport]) {
		padding-inline-end: var(--space-3);
	}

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
		padding-block: var(--space-2);
		flex-wrap: wrap;
	}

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

	.kind {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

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

	.signin-off {
		flex: 1 0 100%;
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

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

	.choices :global(.choice) {
		min-inline-size: var(--choice-width);
	}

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
