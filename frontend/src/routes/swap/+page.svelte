<script lang="ts">
	/* Swaps: for an admin the three doors (Start a swap, Join a swap, Exchange), the requests,
	 * what is in progress, the devices met and the past swaps; for a guest how to ask, and their
	 * requests. With a session or a door in the address, that one screen and a way back. */
	import { onDestroy, tick } from 'svelte';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { ApiError, isMissing } from '$lib/api/client';
	import {
		Button,
		Empty,
		Panel,
		Pressable,
		Problem,
		SectionHeading,
		SettingLink
	} from '$lib/components/common';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import JoinSwap from '$lib/components/swap/JoinSwap.svelte';
	import OfferScreen from '$lib/components/swap/OfferScreen.svelte';
	import StartSwap from '$lib/components/swap/StartSwap.svelte';
	import SwapCode from '$lib/components/swap/SwapCode.svelte';
	import ManifestOffer from '$lib/components/swap/ManifestOffer.svelte';
	import SwapManifest from '$lib/components/swap/SwapManifest.svelte';
	import SwapProgress from '$lib/components/swap/SwapProgress.svelte';
	import SwapReceipt from '$lib/components/swap/SwapReceipt.svelte';
	import SwapToken from '$lib/components/swap/SwapToken.svelte';
	import { LABELS } from '$lib/components/common/Badge.svelte';
	import {
		deviceWords,
		reachingWords,
		rejoinWords,
		retryWords,
		secondsTo,
		swappedBeforeWords
	} from '$lib/components/swap/manifest';
	import { takeExchangePicks, type ExchangePick } from '$lib/swap/exchange';
	import {
		answerCode,
		cutOffWords,
		gaveUp,
		endSwap,
		hostJoined,
		isExchange,
		isLive,
		keptWords,
		landingWords,
		readSession,
		retrySwap,
		stageOf,
		takeOffer,
		forWords,
		TOKEN_STILL_NEEDED,
		type Chosen,
		type SwapSession
	} from '$lib/components/swap/swap';
	import PastSwaps from '$lib/components/swap/PastSwaps.svelte';
	import SwapAgainStart from '$lib/components/swap/SwapAgainStart.svelte';
	import SwapPartners from '$lib/components/swap/SwapPartners.svelte';
	import SwapRequests from '$lib/components/swap/SwapRequests.svelte';
	import SwapsRunning from '$lib/components/swap/SwapsRunning.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { swapMode } from '$lib/swap/mode.svelte';
	import { requestIn, SWAPS_HREF, SWAPS_WORDS } from '$lib/swap/swaps-page';
	import { session as viewer } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';

	/** How often a running session is read between bells. */
	const POLL_MS = 2000;

	/* A guest starts and joins nothing here: the address opens one swap or a door for an admin. */
	const admin = $derived(viewer.isAdmin);
	const asked = (name: string) => (admin ? page.url.searchParams.get(name) : null);
	const sessionId = $derived(asked('session'));
	const door = $derived(asked('door'));
	/* Swap again with one device, from its row under the devices. */
	const againDevice = $derived(asked('again'));
	/* Joined from the Exchange door: what the person meant, which the server cannot know. */
	const meantExchange = $derived(page.url.searchParams.get('exchange') === '1');

	let session = $state<SwapSession | null>(null);
	let problem = $state<string | null>(null);
	let compared = $state(false);
	let took = $state(false);
	let busy = $state(false);
	/* What the guest of a swap that sends and receives sends them, chosen beside the code. */
	let offering = $state<Chosen[]>([]);
	let offeringBoxes = $state(true);
	const picksHere = $derived(session?.two_way === true && session.role === 'guest');
	/* What the guest picked in swap mode before it pasted the token, waiting for this session. */
	let pickedBefore = $state<ExchangePick[]>([]);
	/* A swap that goes both ways is an exchange, and its screens say so; one that goes only from
	   the guest to the host is a swap. */
	const noun = $derived(session && isExchange(session) ? 'exchange' : 'swap');

	const stage = $derived(session ? stageOf(session, compared, took) : null);

	function sayError(error: unknown, otherwise: string): string {
		return error instanceof ApiError ? (error.detail ?? error.message) : otherwise;
	}

	async function refresh(): Promise<void> {
		const id = sessionId;
		if (!id) return;
		try {
			const read = await readSession(id);
			if (id === sessionId) session = read;
		} catch (error) {
			if (id === sessionId && isMissing(error)) {
				session = null;
				problem = "Sift couldn't find that swap. The swap may have ended when Sift last restarted.";
			}
			// Anything else is the server briefly out of reach: the next poll or bell asks again.
		}
	}

	/* A new session in the address starts from nothing: its own code, its own answer. */
	$effect(() => {
		const id = sessionId;
		session = null;
		compared = false;
		took = false;
		problem = null;
		busy = false;
		pickedBefore = id ? takeExchangePicks(id) : [];
		if (id) void refresh();
	});

	/* A bell reads a running session again; one that is over has nothing more to say, and its
	   receipt reads itself. */
	whenChanged(jobChanges, () => {
		if (session === null || isLive(session)) void refresh();
	});

	let timer: ReturnType<typeof setInterval> | undefined;
	$effect(() => {
		const running = isLive(session);
		if (running && timer === undefined) timer = setInterval(() => void refresh(), POLL_MS);
		if (!running && timer !== undefined) {
			clearInterval(timer);
			timer = undefined;
		}
	});
	onDestroy(() => {
		if (timer !== undefined) clearInterval(timer);
	});

	function open(params: Record<string, string>): void {
		void goto(`${SWAPS_HREF}?${new URLSearchParams(params)}`);
	}

	/* A guest's walls, each press picking what the request asks for. */
	function pickToAsk(): void {
		swapMode.enter();
		void goto('/browse');
	}

	/* Join's other half, whose door a phone draws none of. */
	const joinInstead = (to: string) =>
		void goto(`${SWAPS_HREF}?${new URLSearchParams({ door: to })}`, { replaceState: true });

	/* The way back to the page from one swap or one door. */
	const DOORS: Readonly<Record<string, string>> = {
		start: SWAPS_WORDS.start,
		join: SWAPS_WORDS.join,
		both: SWAPS_WORDS.startExchange,
		'both-join': SWAPS_WORDS.joinExchange
	};
	const here = $derived(
		sessionId
			? SWAPS_WORDS.swap
			: againDevice
				? SWAPS_WORDS.again
				: door
					? (DOORS[door] ?? null)
					: null
	);
	const crumbs = $derived<Crumb[] | undefined>(
		here ? [{ label: SWAPS_WORDS.title, href: SWAPS_HREF }, { label: here }] : undefined
	);

	/* A link to one section: once the page is drawn, bring its heading into view. */
	const hash = $derived(decodeURIComponent(page.url.hash.slice(1)));
	/* A request's own link is brought into view by the list, once the list has read the request. */
	const request = $derived(requestIn(hash));
	$effect(() => {
		const to = hash;
		if (to === '' || here || request) return;
		void tick().then(() => document.getElementById(to)?.scrollIntoView?.({ block: 'start' }));
	});

	/* One write about the swap on screen, and whether its answer was drawn. Once another swap is
	   open the answer is dropped, and a refusal is said in a toast. */
	async function wrote(
		write: (id: string) => Promise<SwapSession>,
		otherwise: string
	): Promise<boolean> {
		if (!session) return false;
		const { id } = session;
		busy = true;
		try {
			const answered = await write(id);
			if (id !== sessionId) return false;
			session = answered;
			return true;
		} catch (error) {
			const why = sayError(error, otherwise);
			if (id === sessionId) problem = why;
			else toasts.show(why, { tone: 'error', failure: error });
			return false;
		} finally {
			if (id === sessionId) busy = false;
		}
	}

	async function answer(match: boolean): Promise<void> {
		if (!session) return;
		const sends = match && picksHere;
		if (sends && offering.length === 0) {
			problem = 'Choose what to send, then press They match.';
			return;
		}
		problem = null;
		const offered = sends ? { chosen: offering, shareBoxes: offeringBoxes } : undefined;
		if (await wrote((id) => answerCode(id, match, offered), "Your answer couldn't be sent."))
			compared = match;
	}

	async function take(
		skipped: number[],
		unticked: string[] = [],
		skippedGroups: string[] = [],
		ticked: string[] = []
	): Promise<void> {
		const answered = await wrote(
			(id) => takeOffer(id, skipped, unticked, skippedGroups, ticked),
			"Your answer couldn't be sent."
		);
		if (answered) took = true;
	}

	/* The guest cut off: dial now rather than at the next try. */
	async function retry(): Promise<void> {
		problem = null;
		await wrote(retrySwap, "Sift couldn't try again. Press Try again now.");
	}

	/* The other device as the screens name it: its name where there is one, its id grouped. */
	const peer = $derived(
		session
			? (deviceWords(session.peer_name, session.peer_device) ??
					(session.role === 'guest' ? hostJoined(session.id) : null))
			: null
	);
	const known = $derived(swappedBeforeWords(session?.swapped_before));

	/* A clock of the page's own for the cut-off's countdowns; the session is read at its pace. */
	let now = $state(Date.now() / 1000);
	$effect(() => {
		if (session?.state !== 'cut_off') return;
		now = Date.now() / 1000;
		const timer = setInterval(() => (now = Date.now() / 1000), 1000);
		return () => clearInterval(timer);
	});
	const retryIn = $derived(secondsTo(session?.retry_at, now));

	async function end(): Promise<void> {
		await wrote(endSwap, "The swap couldn't be ended.");
	}
</script>

<svelte:head><title>Swaps</title></svelte:head>

{#snippet waiting(words: string, groups: SwapSession['manifest'] = null)}
	<Panel label="The {noun}">
		<Empty busy scope="block">{words}</Empty>
		{#if groups?.length}
			<!-- On the host: what they chose fills in here the moment they answer. -->
			<SwapManifest {groups} label="What you offered" />
		{/if}
		<div class="finish">
			<Button tone="quiet" {busy} onclick={() => void end()}>End the {noun}</Button>
		</div>
	</Panel>
{/snippet}

{#snippet way(to: string, icon: IconName, name: string, note: string)}
	<li>
		<Pressable class="way" feedback="wash" onclick={() => open({ door: to })}>
			<Icon name={icon} size={20} />
			<span class="way-words">
				<span>{name}</span>
				<span class="way-note">{note}</span>
			</span>
			<Icon name="chevron_right" size={20} />
		</Pressable>
	</li>
{/snippet}

{#snippet instead(to: string, words: string)}
	{#if phoneWidth.yes}
		<div class="finish">
			<Button tone="quiet" onclick={() => joinInstead(to)}>{words}</Button>
		</div>
	{/if}
{/snippet}

{#snippet what()}{admin ? SWAPS_WORDS.lede : SWAPS_WORDS.guestLede}{/snippet}

<PageFrame {crumbs}>
	{#snippet header()}
		<!-- The page's sentence stands over the page, not over one swap or one door. -->
		<PageHeader title={SWAPS_WORDS.title} icon="swap_horiz" lede={here ? undefined : what} />
	{/snippet}

	<div class="swap" class:one-step={Boolean(sessionId || againDevice || door)}>
		<Problem message={problem} />

		{#if sessionId}
			{#if session && stage}
				{#if stage === 'token' && session.token}
					<SwapToken
						token={session.token}
						sentence={session.sentence ?? ''}
						expires={session.token_expires}
						since={session.started_at}
						{known}
					/>
					{#if session.for_device}
						<p class="lands">{forWords(session.for_device, session.for_name)}</p>
						<p class="lands">{TOKEN_STILL_NEEDED}</p>
					{/if}
					<div class="finish">
						<Button tone="quiet" {busy} onclick={() => void end()}>End the {noun}</Button>
					</div>
				{:else if stage === 'connecting'}
					{@render waiting(
						session.role === 'host'
							? 'Connecting to the other person'
							: reachingWords(peer, session.tunnel_name)
					)}
				{:else if stage === 'code' && session.code}
					{#if picksHere}
						<StartSwap
							pickOnly
							sendsOnly={session.only === 'send'}
							initial={pickedBefore}
							bind:chosen={offering}
							bind:shareBoxes={offeringBoxes}
						/>
					{:else if meantExchange && session.role === 'guest'}
						<!-- Pasted under Exchange, and their token is a swap that only sends. -->
						<p class="lands">
							This swap goes one way. You receive the other person's files and send nothing back.
						</p>
					{/if}
					<SwapCode
						code={session.code}
						device={session.peer_device}
						name={session.peer_name}
						{known}
						{busy}
						onanswer={answer}
					>
						{#if session.role === 'host' && session.two_way && session.manifest?.length}
							<SectionHeading>What you send</SectionHeading>
							<SwapManifest groups={session.manifest} label="What you send" />
						{/if}
					</SwapCode>
				{:else if stage === 'waiting-for-them'}
					{@render waiting(
						session.role === 'host'
							? 'Waiting for the other person to choose what to take'
							: "Waiting for the other person's offer",
						session.role === 'host' ? session.manifest : null
					)}
				{:else if stage === 'offer' && session.offer}
					<!-- Where what is taken will land, now there is a session to name the folder by. -->
					<p class="lands">{landingWords('the folder you chose', session.short_id)}</p>
					{#if session.manifest?.length}
						<ManifestOffer {session} {busy} ontake={take} />
					{:else}
						<OfferScreen screen={session.offer} sessionId={session.id} {busy} ontake={take} />
					{/if}
					<div class="finish">
						<Button tone="quiet" {busy} onclick={() => void end()}>End the {noun}</Button>
					</div>
				{:else if stage === 'starting'}
					{@render waiting(LABELS.running)}
				{:else if stage === 'progress'}
					<SwapProgress {session} {busy} onend={() => void end()} />
				{:else if stage === 'cut-off'}
					<!-- Not ended: a tunnel dropped under it, and the same token joins it again. The
					     host shows the token again, since a port the provider moved remakes it. -->
					<Panel label="The {noun}">
						<p class="ended">{cutOffWords(session)}</p>
						{#if !gaveUp(session) && rejoinWords(session.rejoin_until, now, session.role)}
							<p class="lands">{rejoinWords(session.rejoin_until, now, session.role)}</p>
						{/if}
						{#if keptWords(session)}
							<p class="lands">{keptWords(session)}</p>
						{/if}
						{#if session.manifest?.length}
							<SwapManifest
								groups={session.manifest}
								label="Where the {noun} stopped"
								sessionId={session.id}
							/>
						{/if}
						<div class="finish">
							{#if session.role === 'guest' && retryIn !== null}
								<span class="lands" aria-live="polite">{retryWords(retryIn)}</span>
								<Button {busy} onclick={() => void retry()}>Try again now</Button>
							{:else if gaveUp(session)}
								<Button {busy} onclick={() => void retry()}>Try again now</Button>
								<Button
									tone="primary"
									onclick={() =>
										open({ door: session && isExchange(session) ? 'both-join' : 'join' })}
								>
									Paste a new token
								</Button>
							{/if}
							<Button tone="quiet" {busy} onclick={() => void end()}>End the {noun}</Button>
						</div>
					</Panel>
					{#if session.role === 'host' && session.token}
						<SwapToken token={session.token} sentence={session.sentence ?? ''} />
					{/if}
				{:else if stage === 'ended'}
					<SwapReceipt sessionId={session.id} />
				{/if}
			{:else if !problem}
				<Empty busy scope="block">Loading the swap</Empty>
			{/if}
		{:else if againDevice}
			{#key againDevice}
				<SwapAgainStart
					device={againDevice}
					onstarted={(started) =>
						void goto(`/swap?${new URLSearchParams({ session: started.session_id })}`, {
							replaceState: true
						})}
				/>
			{/key}
		{:else if door === 'start'}
			<StartSwap onstarted={(started) => open({ session: started.session_id })} />
		{:else if door === 'join'}
			<JoinSwap onjoined={(id) => open({ session: id })} />
			{@render instead('both-join', 'Join an exchange instead')}
		{:else if door === 'both'}
			<StartSwap both onstarted={(started) => open({ session: started.session_id })} />
		{:else if door === 'both-join'}
			<JoinSwap exchange onjoined={(id) => open({ session: id, exchange: '1' })} />
			{@render instead('join', 'Join a swap instead')}
		{:else if !admin}
			<!-- How to ask first; on a wide window it stands beside the requests, in an admin's columns. -->
			<div class="sections">
				<div class="running">
					<Panel label={SWAPS_WORDS.ask.heading}>
						<SectionHeading>{SWAPS_WORDS.ask.heading}</SectionHeading>
						<p class="door">{SWAPS_WORDS.ask.how}</p>
						<p class="door">{SWAPS_WORDS.ask.next}</p>
						{#if phoneWidth.yes}
							<Button tone="primary" full onclick={pickToAsk}>{SWAPS_WORDS.ask.heading}</Button>
						{/if}
					</Panel>
				</div>
				<div class="asked"><SwapRequests {request} /></div>
			</div>
		{:else}
			{#if phoneWidth.yes}
				<!-- Start asks which way the swap goes, and Join has the exchange under it. -->
				<ul class="ways">
					{@render way('start', 'swap_horiz', SWAPS_WORDS.start, SWAPS_WORDS.startNote)}
					{@render way('join', 'content_paste', SWAPS_WORDS.join, SWAPS_WORDS.joinNote)}
				</ul>
			{:else}
				<div class="doors">
					<Panel label="Start a swap">
						<p class="door">
							Send files to another person's Sift, receive files from it, or both. Sift gives you a
							token to send to that person.
						</p>
						<div class="finish">
							<Button tone="primary" onclick={() => open({ door: 'start' })}>Start a swap</Button>
						</div>
					</Panel>
					<Panel label="Join a swap">
						<p class="door">
							Paste the token the other person sent you, and choose where the files you receive are
							saved.
						</p>
						<div class="finish">
							<Button onclick={() => open({ door: 'join' })}>Join a swap</Button>
						</div>
					</Panel>
					<Panel label="Exchange">
						<p class="door">
							You and the other person each send files. One of you starts the exchange and sends a
							token, and the other joins with that token.
						</p>
						<div class="finish both">
							<Button onclick={() => open({ door: 'both-join' })}>Join an exchange</Button>
							<Button onclick={() => open({ door: 'both' })}>Start an exchange</Button>
						</div>
					</Panel>
				</div>
			{/if}
			<!-- In reading order; on a wide window the two that grow stand on the left. -->
			<div class="sections">
				<div class="asked"><SwapRequests {request} /></div>
				<div class="running"><SwapsRunning /></div>
				<div class="devices"><SwapPartners /></div>
				<div class="finished"><PastSwaps /></div>
			</div>
			<p class="past">
				<SettingLink section="swaps">{SWAPS_WORDS.settings}</SettingLink>
			</p>
		{/if}
	</div>
</PageFrame>

<style>
	.swap {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		/* The sections lay out by the room the page has, whatever the rail takes. */
		container-type: inline-size;
	}

	/* One step's card, as wide as the receipt it ends in, so its buttons stay by its words. */
	.one-step > :global(*) {
		max-inline-size: var(--page-measure);
	}

	.doors {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr));
		gap: var(--space-4);
	}

	.ways {
		display: grid;
		gap: var(--space-3);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.ways :global(.way) {
		display: flex;
		align-items: center;
		gap: var(--space-4);
		inline-size: 100%;
		padding: var(--space-4);
		background: var(--sift-card);
	}

	.way-words {
		display: grid;
		flex: 1;
		gap: var(--space-1);
		min-inline-size: 0;
		font: var(--text-h3);
	}

	.way-note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.door,
	.ended {
		margin: 0;
	}

	/* One column in reading order: requests, in progress, devices, past swaps. */
	.sections {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}

	/* A table or a card shrinks with its column instead of pushing it wider. */
	.sections > div {
		min-inline-size: 0;
	}

	/* Wide: requests and past swaps on the left, what is in progress and the devices beside
	   them. The middle row takes the slack, so neither column opens a gap for the other. */
	@container (min-width: 1200px) {
		.sections {
			display: grid;
			grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
			grid-template-rows: auto 1fr auto;
			align-items: start;
		}

		.asked {
			grid-area: 1 / 1 / span 2;
		}

		.running {
			grid-area: 1 / 2;
		}

		.devices {
			grid-area: 2 / 2 / span 2;
		}

		.finished {
			grid-area: 3 / 1;
		}
	}

	/* The one quiet way to the swaps' own pane in Settings, under the lists. */
	.past {
		margin: 0;
		font: var(--text-body-sm);
	}

	.lands {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.finish {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-2);
	}

	/* Exchange's two presses, side by side at the right, wrapping on a narrow door. */
	.finish.both {
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	/* The doors stand side by side at one height, and each one's press sits at its foot, so
	   three sentences of different lengths do not leave three buttons at three heights. */
	.doors .finish {
		align-self: end;
	}
</style>
