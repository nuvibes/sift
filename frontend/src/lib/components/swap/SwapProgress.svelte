<script lang="ts">
	/*
	 * A swap moving: how many files and how much of them, and how long is left.
	 *
	 * The estimate is the session's own. It divides what is left by the rate this session measured
	 * over its last ten seconds (never a figure borrowed from another transfer or from the tunnel)
	 * and until the first ten seconds are in it says what every estimate says while it measures,
	 * "Not enough to say yet". See `timeLeft`. The server keeps that pace through a window that
	 * moved nothing (the last files checked while nothing is in flight), so once it has said how
	 * long, it keeps saying it to the end.
	 *
	 * The bytes are a size on its way to a total (`sizeOf`): both in the total's unit, to one
	 * decimal, so the figure keeps moving to the last tenth.
	 *
	 * ## What the receiver says
	 *
	 * Both of its figures, received and filed (`receivedWords`): a file is received when its last
	 * piece is in and checks, and filed once the landing has put it in the library, one at a time
	 * after that. The sender's side says what it sent and, beside it, what the other side says it has
	 * added (`sentWords`); a file sent is not yet a file added, so once every file is sent and some
	 * are still being added it says it waits for them (`addingWords`) rather than a time left, and a
	 * direction is Done only once the other side says every file is added. An older Sift that says
	 * no count is shown what was sent alone.
	 *
	 * ## Ended, and adding what came
	 *
	 * End on either side adds every file received whole before the swap is over; while it does, the
	 * screen says so (`endingWords`) and End is not offered again.
	 *
	 * ## The Manifest under it
	 *
	 * The same rows the offer drew, each group's state the server's (crossing, landed, sent), the
	 * file crossing now on its group's row, the rate over its streams and the time gone by this
	 * screen's own clock: nothing here asks the server more often than the page already does.
	 *
	 * ## Both ways
	 *
	 * A swap that sends and receives draws each direction under the drawer's own words, Send and
	 * Receive: its files and its size, or what it waits for while it is not moving yet, and its own
	 * rate over its own streams. A direction whose every file has crossed says Done with its
	 * total, never the last rate it had. Under both, one estimate for the whole
	 * (`timeLeftBothWays`): the two move at the same time, so the whole takes as long as the
	 * slower.
	 */
	import {
		Button,
		Empty,
		FirstFew,
		Panel,
		ProgressBar,
		SectionHeading,
		ShowMore
	} from '$lib/components/common';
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

	/* A clock of this screen's own for the time gone; the session is read at the page's pace. */
	let now = $state(Date.now() / 1000);
	$effect(() => {
		const timer = setInterval(() => (now = Date.now() / 1000), 1000);
		return () => clearInterval(timer);
	});
	/* An exchange says each direction's rate under its own heading; the time gone is the whole's. */
	const pace = $derived(
		joined(
			session.two_way ? null : rateWords(session.rate_bps, session.streams),
			elapsedWords(session.moving_since, now)
		)
	);
	/* The session names a first page of them; the rest is read as "Show N more" reaches it. */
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

	/* An exchange is a swap that sends and receives, and says so. */
	const noun = $derived(isExchange(session) ? 'exchange' : 'swap');
	const files = $derived(
		session.role === 'host'
			? sentWords(session.sent_files, session.added_files, session.wanted_files)
			: receivedWords(session.received_files, session.sent_files, session.wanted_files)
	);
	/* The sender, every file sent: it waits for them to add what it sent, not for time to pass. */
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

	/* Each direction from this side, and what it waits for while it is not moving yet: its offer
	   answered by them, or theirs answered here (Take what you chose) and the first file on its way. */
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

	/* A finished direction's total, or a moving one's rate on its streams. */
	function stateOf(one: SwapDirection): string {
		if (one.done) return 'Done';
		return rateWords(one.rate_bps, one.streams) ?? '';
	}
</script>

<Panel label="The {noun}">
	{#if session.two_way}
		<!-- A swap one way from the guest to the host has its one direction only. -->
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
		<ProgressBar value={fraction} label="How much of the swap is done" />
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
		<!-- The count, then a first few by name and why. -->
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

	/* A direction: its heading, its files, its bar and its size, as one group. */
	.way {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	/* The one estimate for both ways, at the right as a swap one way has it. */
	.whole {
		justify-content: flex-end;
	}
</style>
