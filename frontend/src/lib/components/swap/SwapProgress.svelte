<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { elapsedWords, joined, rateWords, refusedWords } from './manifest';
	import SwapManifest from './SwapManifest.svelte';
	import { LABELS } from '$lib/components/common/Badge.svelte';
	import { size, sizeOf } from '$lib/library/facts';
	import {
		endingWords,
		addingWords,
		isExchange,
		LIST_UNREAD,
		receivedWords,
		refusedFiles,
		sentWords,
		timeLeft,
		timeLeftBothWays,
		type SwapDirection,
		type SwapSession
	} from './swap';
	import type { RefusedFile } from './wire';

	interface Props {
		session: SwapSession;
		busy?: boolean;
		onend: () => void;
	}

	let { session, busy = false, onend }: Props = $props();

	let now = $state(Date.now() / 1000);
	$effect(() => {
		const timer = setInterval(() => (now = Date.now() / 1000), 1000);
		return () => clearInterval(timer);
	});
	const pace = $derived(
		joined(
			session.two_way ? null : rateWords(session.rate_bps, session.streams),
			elapsedWords(session.moving_since, now)
		)
	);
	let further = $state<RefusedFile[]>([]);
	const refused = $derived([...(session.refused ?? []), ...further]);
	const refusedCount = $derived(session.refused_count ?? refused.length);
	const refusedSteps = new FirstFew(() => refusedCount, {
		held: () => refused.length,
		fetch: async () => {
			try {
				further = [...further, ...(await refusedFiles(session.id, refused.length)).files];
			} catch (error) {
				toasts.show(LIST_UNREAD, { tone: 'error', failure: error });
			}
		}
	});
	const refusedSummary = $derived(
		refusedCount === 1
			? "1 file couldn't be imported"
			: `${counted(refusedCount)} files couldn't be imported`
	);

	const noun = $derived(isExchange(session) ? 'exchange' : 'Swap');
	const files = $derived(
		session.role === 'host'
			? sentWords(session.sent_files, session.added_files, session.wanted_files)
			: receivedWords(session.received_files, session.sent_files, session.wanted_files)
	);
	const left = $derived(
		(session.role === 'host' ? addingWords(session) : null) ?? timeLeft(session)
	);
	const bytes = $derived(
		session.wanted_bytes
			? (sizeOf(session.sent_bytes, session.wanted_bytes) ?? '')
			: (size(session.sent_bytes) ?? '')
	);
	const fraction = $derived(
		session.wanted_bytes ? Math.min(100, (session.sent_bytes / session.wanted_bytes) * 100) : null
	);

	interface Way {
		heading: string;
		verb: 'sent' | 'received';
		bar: string;
		direction: SwapDirection | null | undefined;
		waiting: string;
	}

	const ways = $derived<Way[]>([
		{
			heading: 'Send',
			verb: 'sent',
			bar: "How much you've sent",
			direction: session.sending,
			waiting: 'Waiting for the other person to choose what to take'
		},
		{
			heading: 'Receive',
			verb: 'received',
			bar: "How much you've received",
			direction: session.receiving,
			waiting: session.answered ? LABELS.running : "Waiting for the other person's offer"
		}
	]);

	function filesOf(way: Way, one: SwapDirection): string {
		if (way.verb === 'received') {
			return receivedWords(one.received_files, one.files, one.wanted_files);
		}
		return sentWords(one.files, one.added_files, one.wanted_files);
	}

	function bytesOf(one: SwapDirection): string {
		if (one.done) return size(one.wanted_bytes || one.bytes) ?? '';
		return one.wanted_bytes ? (sizeOf(one.bytes, one.wanted_bytes) ?? '') : (size(one.bytes) ?? '');
	}

	function fractionOf(one: SwapDirection): number | null {
		if (one.done) return 100;
		return one.wanted_bytes ? Math.min(100, (one.bytes / one.wanted_bytes) * 100) : null;
	}

	function stateOf(one: SwapDirection): string {
		if (one.done) return 'Done';
		return rateWords(one.rate_bps, one.streams) ?? '';
	}
</script>

<Panel label="The {noun}">
	{#if session.two_way}
		{#each ways.filter((way) => !session.only || way.direction) as way (way.heading)}
			<section class="way">
				<SectionHeading>{way.heading}</SectionHeading>
				{#if way.direction?.moving}
					<p class="files">{filesOf(way, way.direction)}</p>
					<ProgressBar value={fractionOf(way.direction)} label={way.bar} />
					<p class="figures">
						<span>{bytesOf(way.direction)}</span>
						<span>{stateOf(way.direction)}</span>
					</p>
				{:else}
					<Empty busy scope="block">{way.waiting}</Empty>
				{/if}
			</section>
		{/each}
		<p class="figures whole"><span>{timeLeftBothWays(session)}</span></p>
	{:else}
		<p class="files">{files}</p>
		<ProgressBar value={fraction} label="How much of the Swap is done" />
		<p class="figures">
			<span>{bytes}</span>
			<span>{left}</span>
		</p>
	{/if}
	{#if pace}<p class="figures">{pace}</p>{/if}
	{#if session.manifest && session.manifest.length > 0}
		<SwapManifest
			groups={session.manifest}
			label="What the {noun} carries"
			sessionId={session.id}
			now={session.now ?? null}
		/>
	{/if}
	{#if refusedCount > 0}
		<p class="refused-count">{refusedSummary}</p>
		<ul class="refused">
			{#each refusedSteps.of(refused) as one, at (at)}
				<li><span>{one.title}</span> <span class="why">{refusedWords(one.reason)}</span></li>
			{/each}
		</ul>
		<ShowMore of={refusedSteps} noun="files" />
	{/if}
	{#if session.ending}
		<Empty busy scope="block">{endingWords(session)}</Empty>
	{:else}
		<div class="finish">
			<Button tone={phoneWidth.yes ? 'secondary' : 'quiet'} {busy} onclick={onend}>
				End the {noun}
			</Button>
		</div>
	{/if}
</Panel>

<style>
	.files,
	.figures {
		margin: 0;
	}

	.figures {
		display: flex;
		justify-content: space-between;
		gap: var(--space-3);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		font-variant-numeric: tabular-nums;
	}

	.finish {
		display: flex;
		justify-content: flex-end;
	}

	.refused-count {
		margin: 0;
	}

	.refused {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.why {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.way {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.whole {
		justify-content: flex-end;
	}
</style>
