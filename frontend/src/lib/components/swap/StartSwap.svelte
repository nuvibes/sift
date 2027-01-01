<script lang="ts" module>
	import { personRow } from '$lib/people/person-row';
	import { refusedChoice } from '$lib/swap/refused';
	import { thinChoice } from '$lib/people/thin-fingerprints';
	import type { KnownPerson } from '$lib/people/faces.svelte';

	export function fingerprintChoices(known: readonly KnownPerson[]) {
		return known
			.filter((one) => one.id && one.faces > 0)
			.map((one) => refusedChoice(thinChoice(personRow(one), one), one));
	}
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: its Start restarts a real tunnel with a listener and hands out a real token. */
	import { faultOr } from '$lib/api/fault';
	import { onMount, untrack } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import ChipRow from '$lib/components/common/ChipRow.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import PickDialog from '$lib/components/common/PickDialog.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import type { Choice } from '$lib/components/common/PickDialog.svelte';
	import type { PickChoice } from '$lib/components/common/verbs';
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
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import ChoiceGroup from '$lib/components/common/ChoiceGroup.svelte';
	import { forWords, TOKEN_STILL_NEEDED } from './swap';
	import type { Chosen, SwapAgain, SwapStarted, SwapWay } from './swap';

	interface Props {
		onstarted?: (started: SwapStarted) => void;
		both?: boolean;
		pickOnly?: boolean;
		sendsOnly?: boolean;
		chosen?: Chosen[];
		shareBoxes?: boolean;
		initial?: readonly { kind: Exclude<Chosen['kind'], 'filter'>; id: string; name: string }[];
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
		label: string;
		name: string;
		title: string;
		subject: string;
		placeholder: string;
		icon: IconName;
		ask: (typed: string) => Promise<PickChoice[]>;
	}

	const FILES_SUBJECT =
		'The other person sees the files in what you choose after you both confirm the code. Hidden files are never included.';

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
			ask: async (typed) => fingerprintChoices((await knownPeople(typed)).items)
		}
	];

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

	let picked = $state<{ kind: EntityKind; id: string; name: string }[]>(
		untrack(() => initial.map(({ kind, id, name }) => ({ kind, id, name })))
	);
	let filterId = $state('');
	let problem = $state<string | null>(null);

	let picking = $state<Picker | null>(null);
	let sheetOpen = $state(false);
	let choices = $state<PickChoice[]>([]);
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
