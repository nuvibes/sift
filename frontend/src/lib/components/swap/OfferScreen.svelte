<script lang="ts">
	import { SvelteSet } from 'svelte/reactivity';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import {
		filesAndSize,
		roomWords,
		weighAnswer,
		type OfferScreen,
		type PersonRow,
		type SwapWeight
	} from './swap';
	import SharedUnderTwo from './SharedUnderTwo.svelte';
	import { HELD_SEEN, heldFileWords, heldWords, uncomparedWords } from './manifest';
	import { GREYED } from '$lib/tips/greyed';
	import { sentenceOf } from '$lib/tips/hints';

	const line = $derived(phoneWidth.yes ? 'label' : 'span');

	interface Props {
		screen: OfferScreen;
		sessionId?: string;
		busy?: boolean;
		ontake: (skipped: number[], unticked: string[], groups: string[], ticked: string[]) => void;
	}

	let { screen, sessionId, busy = false, ontake }: Props = $props();

	const skipped = new SvelteSet<number>();
	const ticked = new SvelteSet<string>();

	let weighed = $state<SwapWeight | null>(null);
	let asked = 0;
	$effect(() => {
		const answer = [...skipped].sort((a, b) => a - b);
		const looks = [...ticked].sort();
		const mine = ++asked;
		if (!sessionId) {
			weighed = null;
			return;
		}
		weighAnswer(sessionId, answer, [], [], looks).then(
			(weight) => {
				if (mine === asked) weighed = weight;
			},
			() => {
				if (mine === asked) weighed = null;
			}
		);
	});

	const offered = $derived(
		filesAndSize(screen.offered_files ?? screen.files, screen.offered_bytes ?? screen.bytes)
	);
	const room = $derived(weighed?.room ?? null);
	const short = $derived(room !== null && !room.fits);
	const bringing = $derived(
		weighed ? filesAndSize(weighed.files, weighed.bytes) : filesAndSize(screen.files, screen.bytes)
	);

	const heldSteps = new FirstFew(() => screen.held.length);

	let everyoneOpen = $state(false);
	let heldOpen = $state(false);
	let find = $state('');

	const everyone = $derived(
		screen.everyone.filter((one) => one.name.toLowerCase().includes(find.trim().toLowerCase()))
	);

	function take(row: PersonRow): void {
		skipped.delete(row.index);
	}

	function skip(row: PersonRow): void {
		skipped.add(row.index);
	}

	function detail(row: PersonRow): string {
		if (row.files === 0 && row.held === 0 && row.faces > 0) {
			const prints =
				row.faces === 1
					? '1 facial fingerprint'
					: `${row.faces.toLocaleString()} facial fingerprints`;
			const from =
				row.confirmed === null || row.confirmed === undefined
					? ''
					: `, learned from ${row.confirmed === 1 ? '1 face' : `${row.confirmed.toLocaleString()} faces`}`;
			return `${prints}${from}, no files`;
		}
		const bringing = filesAndSize(row.files, row.bytes);
		return row.held > 0
			? `${bringing} \u00b7 you have ${row.held.toLocaleString()} already`
			: bringing;
	}

	function here(row: PersonRow): string {
		if (!row.match_id || !row.match_name) return 'New to your library';
		if (row.matched_by === 'box') return `Matches your ${row.match_name} by stash-box ID`;
		if (row.matched_by === 'alias') return `Matches your ${row.match_name} by an alias`;
		return `Matches your ${row.match_name}`;
	}

	const whyHeld = (reason: string) =>
		reason === 'same' ? 'You already have this file' : 'You have a file that looks the same';
	const same = $derived(screen.held.filter((one) => one.reason === 'same').length);
</script>

{#snippet person(row: PersonRow)}
	<li class="person">
		<span class="who">
			<span>{row.name}: {detail(row)}</span>
			<span class="here">{here(row)}</span>
		</span>
		<span class="choice">
			<Button tone="quiet" pressed={!skipped.has(row.index)} onclick={() => take(row)}>Take</Button>
			<Button tone="quiet" pressed={skipped.has(row.index)} onclick={() => skip(row)}>Skip</Button>
		</span>
	</li>
{/snippet}

<Panel label="What the other person offered">
	{#if screen.layout === 'whole'}
		<p class="lede">
			The other person offered {offered} from {screen.everyone.length.toLocaleString()} People. The five
			with the largest files:
		</p>
	{:else}
		<p class="lede">The other person offered {offered}.</p>
	{/if}

	<ul class="people">
		{#each screen.rows as row (row.index)}
			{@render person(row)}
		{/each}
	</ul>

	<SharedUnderTwo {screen} {sessionId} />
	{#if screen.unfiled_files > 0}
		<p class="note">
			The offer also includes {filesAndSize(screen.unfiled_files, screen.unfiled_bytes)} without any of
			these People.
		</p>
	{/if}

	{#if screen.layout === 'whole'}
		<div class="fold">
			<Button
				tone="quiet"
				trailing={everyoneOpen ? 'expand_less' : 'expand_more'}
				onclick={() => (everyoneOpen = !everyoneOpen)}
			>
				Show everyone ({screen.everyone.length.toLocaleString()})
			</Button>
		</div>
		{#if everyoneOpen}
			<NarrowBox bind:value={find} label="Search the people offered" placeholder="Search People" />
			<ul class="people">
				{#each everyone as row (row.index)}
					<li>
						<svelte:element this={line} class="ticked">
							<Checkbox
								state={skipped.has(row.index) ? 'off' : 'on'}
								label="Take {row.name}"
								onchange={(next) => (next === 'on' ? take(row) : skip(row))}
							/>
							<span>{row.name}: {detail(row)}</span>
						</svelte:element>
					</li>
				{/each}
			</ul>
		{/if}
	{/if}

	{#if screen.held.length > 0}
		<div class="fold">
			<Button
				tone="quiet"
				trailing={heldOpen ? 'expand_less' : 'expand_more'}
				onclick={() => (heldOpen = !heldOpen)}
			>
				Show the files you already have ({screen.held.length.toLocaleString()})
			</Button>
		</div>
		{#if heldOpen}
			<ul class="held">
				{#each heldSteps.of(screen.held) as file (file.key)}
					<li>
						<svelte:element this={line} class="ticked">
							{#if file.reason === 'same'}
								<Hint
									onlyWhy
									heading={file.title}
									sentence={sentenceOf(heldFileWords('same') ?? '')}
								>
									<Checkbox state="off" disabled label="{file.title}, not selected" />
								</Hint>
							{:else}
								<Checkbox
									state={ticked.has(file.key) ? 'on' : 'off'}
									label="Take {file.title}"
									onchange={(next) =>
										next === 'on' ? ticked.add(file.key) : ticked.delete(file.key)}
								/>
							{/if}
							<span>{file.title}</span>
							<span class="here">{whyHeld(file.reason)}</span>
						</svelte:element>
					</li>
				{/each}
			</ul>
			<ShowMore of={heldSteps} noun="files you already have" />
		{/if}
		<p class="note">{heldWords(same, screen.held.length - same)} {HELD_SEEN}</p>
	{/if}
	{#if uncomparedWords(screen.uncompared)}
		<p class="note">{uncomparedWords(screen.uncompared)}</p>
	{/if}

	<p class="bringing">You'll receive {bringing}.</p>
	{#if room}<p class="note" class:short>{roomWords(room)}</p>{/if}

	<div class="finish">
		<Hint onlyWhy heading="Receive selected files" sentence={short ? GREYED.noRoom : ''}>
			<Button
				tone="primary"
				{busy}
				disabled={short}
				onclick={() =>
					ontake(
						[...skipped].sort((a, b) => a - b),
						[],
						[],
						[...ticked].sort()
					)}
			>
				Receive selected files
			</Button>
		</Hint>
	</div>
</Panel>

<style>
	.lede,
	.note {
		margin: 0;
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.note.short {
		color: var(--sift-bad-text);
	}

	.bringing {
		margin: 0;
		font-variant-numeric: tabular-nums;
	}

	.people,
	.held {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.person {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
	}

	.ticked {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.ticked {
			min-block-size: var(--touch-target);
		}
	}

	.who {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}

	.here {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.choice,
	.fold,
	.finish {
		display: flex;
		gap: var(--space-2);
	}

	.finish {
		justify-content: flex-end;
	}
</style>
