<script lang="ts" module>
	import { personRow } from '$lib/people/person-row';
	import { refusedChoice } from '$lib/swap/refused';
	import { thinChoice } from '$lib/people/thin-fingerprints';
	import type { KnownPerson } from '$lib/people/faces.svelte';

	/** A known person with the two marks the roster carries beside her picture. */

	/** The facial fingerprints sheet's rows: people with a page and faces of their own, each drawn
	 *  by their picture, refused by the same two marks as on the people sheet, and marked with
	 *  their page's band where they have under twenty confirmed faces. */
	export function fingerprintChoices(known: readonly KnownPerson[]) {
		return known
			.filter((one) => one.id && one.faces > 0)
			.map((one) => refusedChoice(thinChoice(personRow(one), one), one));
	}
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: its Start restarts a real tunnel with a listener and hands out a real token. The gallery draws the steps a session hands over instead (`a-swap-step-by-step`). */
	/*
	 * Start a swap: what to offer, whether stash-box ids go with it, and which tunnel it goes through.
	 *
	 * ## What can be offered, and through which pickers
	 *
	 * People, Sites, tags, collections and Photo Sets, chosen through the same sheet the "Add to"
	 * verbs use, and at most one saved filter from the filters kept on the Files wall. And facial
	 * fingerprints: the people this Sift can recognize, offered with no files, chosen from the same
	 * list Settings > Faces shows. It is the one kind that is not a way of choosing files. What leaves is
	 * decided by the host's own scoped read of those things when the codes match (nothing in the
	 * vault, nothing kept local) so this screen names things and never lists files.
	 *
	 * A person, a Site or a tag that will not go (kept local, or kept out of swaps) is in the sheet,
	 * so nobody wonders where they went, wearing the refused state with the reason on its row, and
	 * a press on it ticks nothing (`refusedChoice`): the rule swap mode's walls hold for the same
	 * thing on a card. The facial fingerprints sheet reads Settings > Faces' list, which carries the
	 * same two marks as the person's People row, so somebody whose fingerprints will not go is
	 * drawn refused there too.
	 *
	 * ## The tunnel and Start
	 *
	 * `SwapLaunch`, the same as swap mode's drawer: how a swap goes out is one question whichever
	 * way its contents were chosen.
	 *
	 * ## Exchange, and the guest's own offer
	 *
	 * Start offers three ways: Send, what is chosen here; Receive, nothing chosen here, only what
	 * they offer, taken into a folder; Exchange, both. `both` opens it on Exchange. Under Receive and
	 * Exchange `SwapLaunch` asks where what comes back lands. With `pickOnly`, the pickers alone: the guest of an exchange
	 * says what it sends them with the same pickers, on its code step, and its They match sends it
	 * (`chosen` and `shareBoxes` are bound out; there is no Start). `initial` is what it picked in
	 * swap mode before it pasted the token, which the pickers start from.
	 */
	import { faultOr } from '$lib/api/fault';
	import { onMount, untrack } from 'svelte';
	import {
		Button,
		Chip,
		ChipRow,
		Panel,
		PickDialog,
		Pressable,
		Problem,
		SectionHeading,
		Select,
		type Choice,
		type PickChoice
	} from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { people, sites } from '$lib/people/people.svelte';
	import { tags } from '$lib/entity/tags.svelte';
	import { collections } from '$lib/library/collections.svelte';
	import { photoSets } from '$lib/library/photo-sets.svelte';
	import { pickRow } from '$lib/entity/entity-picture';
	import { siteRow } from '$lib/entity/site-row';
	import { ASSET_WALL, savedSearches } from '$lib/search/saved-searches.svelte';
	import { knownPeople } from '$lib/people/faces.svelte';
	import type { IconName } from '$lib/design/icons';
	import SendingWeight from './SendingWeight.svelte';
	import ShareBoxes from './ShareBoxes.svelte';
	import SwapLaunch from './SwapLaunch.svelte';
	import { ChoiceCard, ChoiceGroup } from '$lib/components/common';
	import { forWords, TOKEN_STILL_NEEDED } from './swap';
	import type { Chosen, SwapAgain, SwapStarted, SwapWay } from './swap';

	interface Props {
		onstarted?: (started: SwapStarted) => void;
		/** Exchange: they offer too, and what comes back lands in a folder chosen here. */
		both?: boolean;
		/** The pickers alone, for the guest's own offer: what is chosen is bound out. */
		pickOnly?: boolean;
		/** With `pickOnly`: they only receive, so this side only sends. */
		sendsOnly?: boolean;
		chosen?: Chosen[];
		shareBoxes?: boolean;
		/** What the pickers start with: picks made in swap mode before the token was pasted. */
		initial?: readonly { kind: Exclude<Chosen['kind'], 'filter'>; id: string; name: string }[];
		/** Swap again, where it could not start at once: the device, and the last swap's way. */
		again?: SwapAgain | null;
	}

	let {
		onstarted = () => undefined,
		both = false,
		pickOnly = false,
		sendsOnly = false,
		chosen = $bindable([]),
		shareBoxes = $bindable(true),
		initial = [],
		again = null
	}: Props = $props();

	type EntityKind = Exclude<Chosen['kind'], 'filter'>;

	interface Picker {
		kind: EntityKind;
		/** The button that opens the sheet. */
		label: string;
		/** What it chooses, as a phone's row reads. */
		name: string;
		title: string;
		/** What the sheet says under its title: what offering these sends. */
		subject: string;
		placeholder: string;
		icon: IconName;
		ask: (typed: string) => Promise<PickChoice[]>;
	}

	const FILES_SUBJECT =
		'The other person sees the files in what you choose after you both confirm the code. Hidden files are never included.';

	/** The category's own line, under the pickers: what it offers, and what it does not. */
	const FINGERPRINTS_LINE =
		"Send facial fingerprints so the other person's Sift can recognize the same People. This doesn't include any files.";

	const PICKERS: readonly Picker[] = [
		{
			kind: 'person',
			label: 'Choose People',
			name: 'People',
			title: 'Choose People to offer',
			subject: FILES_SUBJECT,
			placeholder: "Person's name",
			icon: 'person',
			ask: async (typed) =>
				(await people.choices(typed)).items.map((one) => refusedChoice(personRow(one), one))
		},
		{
			kind: 'site',
			label: 'Choose Sites',
			name: 'Sites',
			title: 'Choose Sites to offer',
			subject: FILES_SUBJECT,
			placeholder: 'Site name',
			icon: 'public',
			ask: async (typed) =>
				(await sites.choices(typed)).items.map((one) => refusedChoice(siteRow(one), one))
		},
		{
			kind: 'tag',
			label: 'Choose Tags',
			name: 'Tags',
			title: 'Choose Tags to offer',
			subject: FILES_SUBJECT,
			placeholder: 'Tag name',
			icon: 'shoppingmode',
			ask: async (typed) =>
				(await tags.choices(typed)).items.map((one) => refusedChoice(pickRow('tag', one), one))
		},
		{
			kind: 'collection',
			label: 'Choose Collections',
			name: 'Collections',
			title: 'Choose Collections to offer',
			subject: FILES_SUBJECT,
			placeholder: 'Collection name',
			icon: 'box',
			ask: async (typed) =>
				(await collections.choices(typed)).items.map((one) => pickRow('collection', one))
		},
		{
			kind: 'photo_set',
			label: 'Choose Photo Sets',
			name: 'Photo Sets',
			title: 'Choose Photo Sets to offer',
			subject: FILES_SUBJECT,
			placeholder: 'Photo Set name',
			icon: 'photo_library',
			ask: async (typed) =>
				(await photoSets.choices(typed)).items.map((one) => pickRow('photo_set', one))
		},
		{
			kind: 'facial_fingerprints',
			label: 'Choose facial fingerprints',
			name: 'Facial fingerprints',
			title: 'Choose whose facial fingerprints to offer',
			subject:
				"The other person can receive the facial fingerprints of the People you choose after you both confirm the code. This doesn't include any of their files.",
			placeholder: "Person's name",
			icon: 'face',
			// Only people with a page of their own: a name a file is holding for has nothing here yet.
			// Each drawn by the picture the rest of the app draws them by, as the people picker above
			// draws them (`personRow`), rather than as a bare name, and refused by the same marks.
			ask: async (typed) => fingerprintChoices((await knownPeople(typed)).items)
		}
	];

	/** What Start starts. */
	const WAYS: readonly { value: SwapWay; name: string; note: string }[] = [
		{
			value: 'send',
			name: 'Send',
			note: 'You choose what to offer, and the other person chooses what to receive.'
		},
		{
			value: 'receive',
			name: 'Receive',
			note: 'The other person chooses what to offer, and you choose what to receive.'
		},
		{ value: 'exchange', name: 'Exchange', note: 'You and the other person each send files.' }
	];
	let way = $state<SwapWay>(untrack(() => again?.way ?? (both ? 'exchange' : 'send')));
	const noun = $derived(way === 'exchange' ? 'exchange' : 'Swap');

	/** What is offered so far, each with the name it was picked by: from the picks made in swap
	 *  mode before, where there were any, once. */
	let picked = $state<{ kind: EntityKind; id: string; name: string }[]>(
		untrack(() => initial.map(({ kind, id, name }) => ({ kind, id, name })))
	);
	let filterId = $state('');
	let problem = $state<string | null>(null);

	/** The sheet that is open, and what it offers. */
	let picking = $state<Picker | null>(null);
	let sheetOpen = $state(false);
	let choices = $state<PickChoice[]>([]);
	/** Which opening an answer belongs to, so a slow one cannot fill the next sheet. */
	let opening = 0;

	async function open(picker: Picker): Promise<void> {
		const mine = ++opening;
		picking = picker;
		choices = [];
		problem = null;
		sheetOpen = true;
		try {
			const answer = await picker.ask('');
			if (mine === opening) choices = answer;
		} catch (error) {
			if (mine === opening) problem = faultOr(error, "Sift couldn't load the list. Try again.");
		}
	}

	function add(kind: EntityKind, chosen: Choice[]): void {
		const have = new Set(picked.map((one) => `${one.kind}:${one.id}`));
		picked = [
			...picked,
			...chosen
				.filter((one) => !have.has(`${kind}:${one.id}`))
				.map((one) => ({ kind, id: one.id, name: one.name }))
		];
	}

	function drop(kind: EntityKind, id: string): void {
		picked = picked.filter((one) => !(one.kind === kind && one.id === id));
	}

	const chosenOf = (kind: EntityKind) =>
		picked
			.filter((one) => one.kind === kind)
			.map((one) => one.name)
			.join(', ');

	const filters = $derived(savedSearches.on(ASSET_WALL));
	const filterOptions = $derived([
		{ value: '', label: 'No saved filter' },
		...filters.map((one) => ({ value: one.id, label: one.name }))
	]);

	const picks = $derived<Chosen[]>([
		...picked.map((one) => ({ kind: one.kind, id: one.id })),
		...(filterId ? [{ kind: 'filter' as const, id: filterId }] : [])
	]);
	/* Bound out for the guest's offer, which its They match sends. */
	$effect(() => {
		chosen = picks;
	});

	onMount(() => {
		void savedSearches.ensure().catch(() => undefined);
	});
</script>

{#snippet pickers()}
	{#if phoneWidth.yes}
		<ul class="rows">
			{#each PICKERS as picker (picker.kind)}
				{@const names = chosenOf(picker.kind)}
				<li>
					<Pressable class="pick-row" feedback="wash" radius="md" onclick={() => void open(picker)}>
						<Icon name={picker.icon} size={20} />
						<span class="kind">{picker.name}</span>
						<span class="says" class:some={names !== ''}>{names || 'None'}</span>
						<Icon name="chevron_right" size={20} />
					</Pressable>
				</li>
			{/each}
		</ul>
	{:else}
		<div class="pickers">
			{#each PICKERS as picker (picker.kind)}
				<Button icon={picker.icon} onclick={() => void open(picker)}>
					{picker.label}
				</Button>
			{/each}
		</div>
	{/if}
	<p class="line">{FINGERPRINTS_LINE}</p>
	{#if picked.length > 0}
		<ChipRow>
			{#each picked as one (`${one.kind}:${one.id}`)}
				<Chip
					icon={PICKERS.find((picker) => picker.kind === one.kind)?.icon ??
						(one.kind === 'asset' ? 'article' : undefined)}
					onremove={() => drop(one.kind, one.id)}
					removeLabel="Remove {one.name}"
				>
					{one.name}
				</Chip>
			{/each}
		</ChipRow>
	{/if}

	<label class="named" for="swap-filter">Also offer a saved filter</label>
	<Select id="swap-filter" bind:value={filterId} options={filterOptions} />

	<Problem message={problem} />
{/snippet}

{#if pickOnly}
	<Panel label="What you send">
		<p class="line">
			{sendsOnly
				? 'The other person only receives files in this Swap. Choose what to send, then confirm the code.'
				: 'You both send files in an exchange. Choose what to send, then confirm the code.'}
		</p>
		{@render pickers()}
		<ShareBoxes bind:on={shareBoxes} />
		<SendingWeight chosen={picks} />
	</Panel>
{:else}
	<Panel label={way === 'exchange' ? 'Start an exchange' : 'Start a Swap'}>
		{#if again}
			<p class="line">{forWords(again.device, again.name)}</p>
			<p class="line">{TOKEN_STILL_NEEDED}</p>
		{/if}
		<ChoiceGroup
			label="What the Swap does"
			bind:value={() => way, (next) => (way = next as SwapWay)}
		>
			{#each WAYS as one (one.value)}
				<ChoiceCard value={one.value} name={one.name} note={one.note} />
			{/each}
		</ChoiceGroup>
		{#if way !== 'receive'}
			<SectionHeading>{way === 'exchange' ? 'What to send' : 'What to offer'}</SectionHeading>
			{@render pickers()}
		{/if}
		<SectionHeading>Start the {noun}</SectionHeading>
		<SwapLaunch
			chosen={way === 'receive' ? [] : picks}
			{onstarted}
			{way}
			forDevice={again?.device ?? null}
		/>
	</Panel>
{/if}

{#if picking}
	<PickDialog
		bind:open={sheetOpen}
		title={picking.title}
		subject={picking.subject}
		{choices}
		onsearch={picking.ask}
		placeholder={picking.placeholder}
		confirmLabel={(on: number) => (on === 1 ? 'Add' : `Add ${on}`)}
		onpick={(chosen: Choice[]) => picking && add(picking.kind, chosen)}
	/>
{/if}

<style>
	.pickers {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	/* The Filter sheet's rows: what is chosen, and its values at the end of the line. */
	.rows {
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.rows > li + li {
		border-block-start: 1px solid var(--sift-line);
	}

	.rows :global(.pick-row) {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: 100%;
		min-block-size: var(--touch-target);
		padding-inline: var(--space-2);
		font: var(--text-body);
	}

	.kind {
		flex: none;
	}

	.says {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sift-ink-3);
		text-align: end;
	}

	.says.some {
		color: var(--sift-accent-text);
	}

	.line {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.named {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}
</style>
