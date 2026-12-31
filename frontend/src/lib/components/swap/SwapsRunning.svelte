<script lang="ts" module>
	import { LABELS } from '$lib/components/common/Badge.svelte';

	export const RUNNING_WORDS = {
		heading: LABELS.running,
		help: "Go back to any swap that hasn't ended, whichever admin or browser opened it.",
		none: 'No swap is in progress.',
		cannotLoad: "Sift couldn't read the swaps in progress.",
		again: 'Try again',
		/* A host's swap before anyone has joined: there is no device to name yet. */
		started: 'A swap nobody has joined yet',
		joined: 'A swap joined from this Sift',
		send: 'You send files.',
		receive: 'You receive files.',
		both: 'You each send files.',
		startedAt: (ago: string) => `The swap began ${ago}.`,
		joinedAt: (ago: string) => `This Sift joined ${ago}.`,
		forToken: (who: string | null | undefined) =>
			`Waiting for ${who ?? 'the other person'} to join with the token.`,
		connecting: "Connecting to the other person's Sift.",
		compare: 'Open the swap to compare the codes.',
		goOn: 'Open the swap to continue.',
		moving: 'The files are being sent.',
		open: 'Open the swap',
		noun: 'swaps'
	} as const;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: it reads this install's real swaps. */
	/*
	 * Every swap started and not ended, as the server lists them. A swap is held by the server, so
	 * any admin's browser can go back to any of them.
	 */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import {
		Button,
		Empty,
		LabelledRow,
		Loading,
		Problem,
		RowSkeleton,
		SectionHeading,
		ShowMore
	} from '$lib/components/common';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { readTo } from '$lib/api/read-to';
	import { WalkingPace, jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { exactly, sayAgo } from '$lib/shell/when';
	import { swapHref, SWAPS_SECTION } from '$lib/swap/swaps-page';
	import { deviceWords } from './manifest';
	import { gaveUp, runningSwaps, type RunningSwap } from './swap';

	/** The fewest one read asks for. */
	const PAGE = 25;

	let running = $state<RunningSwap[] | null>(null);
	let total = $state(0);
	let problem = $state<string | null>(null);
	/* Read with the list: when each started, said against it. */
	let now = $state(Date.now() / 1000);
	const listed = new FirstFew(() => total, {
		held: () => running?.length ?? 0,
		fetch: read
	});

	async function read(wanted = running?.length ?? 0): Promise<void> {
		try {
			const page = await readTo(runningSwaps, (one) => one.session_id, Math.max(PAGE, wanted));
			now = Date.now() / 1000;
			running = page.items;
			total = page.total;
			problem = null;
		} catch (error) {
			problem = faultOr(error, RUNNING_WORDS.cannotLoad);
		}
	}

	onMount(() => void read());
	/* A swap moving on or ending is a task changing. */
	whenChanged(jobChanges, new WalkingPace(() => read()));

	function nameOf(one: RunningSwap): string {
		return (
			one.guest_name ??
			deviceWords(one.device_name, one.device) ??
			(one.role === 'host' ? RUNNING_WORDS.started : RUNNING_WORDS.joined)
		);
	}

	/* Which way the files go. The side that joined learns it only once it is connected. */
	function wayOf(one: RunningSwap): string | null {
		if (one.role === 'guest' && one.state === 'waiting') return null;
		if (one.two_way && !one.only) return RUNNING_WORDS.both;
		const sends = one.only ? one.only === 'send' : one.role === 'host';
		return sends ? RUNNING_WORDS.send : RUNNING_WORDS.receive;
	}

	function lostWords(one: RunningSwap): string {
		const lost = 'The connection to the other person was lost.';
		if (gaveUp(one))
			return `${lost} Sift is still trying, and you can open the swap to paste a new token.`;
		if (one.role === 'guest') return `${lost} Sift is trying to reach the other person again.`;
		const until = one.rejoin_until ? ` until ${exactly(one.rejoin_until)}` : '';
		return `${lost} The other person can rejoin${until}.`;
	}

	function doing(one: RunningSwap): string {
		switch (one.state) {
			case 'cut_off':
				return lostWords(one);
			case 'transferring':
				return RUNNING_WORDS.moving;
			case 'connected':
				return RUNNING_WORDS.compare;
			case 'waiting':
				return one.role === 'host'
					? RUNNING_WORDS.forToken(one.guest_name)
					: RUNNING_WORDS.connecting;
			default:
				return RUNNING_WORDS.goOn;
		}
	}

	function helpOf(one: RunningSwap): string {
		const ago = sayAgo(one.started_at, now);
		const since = one.role === 'host' ? RUNNING_WORDS.startedAt(ago) : RUNNING_WORDS.joinedAt(ago);
		return [wayOf(one), since, doing(one)].filter(Boolean).join(' ');
	}
</script>

<section>
	<SectionHeading id={SWAPS_SECTION.running}>{RUNNING_WORDS.heading}</SectionHeading>
	<p class="lede">{RUNNING_WORDS.help}</p>
	<Problem message={problem}>
		{#snippet action()}
			<Button onclick={() => void read()}>{RUNNING_WORDS.again}</Button>
		{/snippet}
	</Problem>
	{#if running === null}
		{#if !problem}<Loading scope="part" label={RUNNING_WORDS.heading}>
				<RowSkeleton edges rows={2} ends={['press']} />
			</Loading>{/if}
	{:else if running.length === 0}
		<Empty icon="swap_horiz" scope="block">{RUNNING_WORDS.none}</Empty>
	{:else}
		{#each listed.of(running) as one (one.session_id)}
			<LabelledRow label={nameOf(one)} help={helpOf(one)}>
				<Button tone="primary" onclick={() => void goto(swapHref(one.session_id))}>
					{RUNNING_WORDS.open}
				</Button>
			</LabelledRow>
		{/each}
		<ShowMore of={listed} noun={RUNNING_WORDS.noun} />
	{/if}
</section>

<style>
	.lede {
		margin: 0 0 var(--space-2);
		max-inline-size: var(--reading-measure);
		line-height: 1.5;
	}
</style>
