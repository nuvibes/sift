<script lang="ts">
	import { onDestroy, tick } from 'svelte';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { ApiError, isMissing } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import JoinSwap from '$lib/components/swap/JoinSwap.svelte';
	import KeptFiles from '$lib/components/swap/KeptFiles.svelte';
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

	const POLL_MS = 2000;

	const admin = $derived(viewer.isAdmin);
	const asked = (name: string) => (admin ? page.url.searchParams.get(name) : null);
	const sessionId = $derived(asked('session'));
	const door = $derived(asked('door'));
	const againDevice = $derived(asked('again'));
	const meantExchange = $derived(page.url.searchParams.get('exchange') === '1');

	let session = $state<SwapSession | null>(null);
	let problem = $state<string | null>(null);
	let compared = $state(false);
	let took = $state(false);
	let busy = $state(false);
	let offering = $state<Chosen[]>([]);
	let offeringBoxes = $state(true);
	const picksHere = $derived(session?.two_way === true && session.role === 'guest');
	let pickedBefore = $state<ExchangePick[]>([]);
	const noun = $derived(session && isExchange(session) ? 'exchange' : 'Swap');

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
				problem = "Sift couldn't find that Swap. It may have ended when Sift restarted.";
			}
		}
	}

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

	function pickToAsk(): void {
		swapMode.enter();
		void goto('/browse');
	}

	const joinInstead = (to: string) =>
		void goto(`${SWAPS_HREF}?${new URLSearchParams({ door: to })}`, { replaceState: true });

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

	const hash = $derived(decodeURIComponent(page.url.hash.slice(1)));
	const request = $derived(requestIn(hash));
	$effect(() => {
		const to = hash;
		if (to === '' || here || request) return;
		void tick().then(() => document.getElementById(to)?.scrollIntoView?.({ block: 'start' }));
	});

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
			problem = 'Choose what to send, then click They match.';
			return;
		}
		problem = null;
		const offered = sends ? { chosen: offering, shareBoxes: offeringBoxes } : undefined;
		if (await wrote((id) => answerCode(id, match, offered), "Sift couldn't send your answer."))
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
			"Sift couldn't send your answer."
		);
		if (answered) took = true;
	}

	async function retry(): Promise<void> {
		problem = null;
		await wrote(retrySwap, "Sift couldn't try again. Click Try again now.");
	}

	const peer = $derived(
		session
			? (deviceWords(session.peer_name, session.peer_device) ??
					(session.role === 'guest' ? hostJoined(session.id) : null))
			: null
	);
	const known = $derived(swappedBeforeWords(session?.swapped_before));

	let now = $state(Date.now() / 1000);
	$effect(() => {
		if (session?.state !== 'cut_off') return;
		now = Date.now() / 1000;
		const timer = setInterval(() => (now = Date.now() / 1000), 1000);
		return () => clearInterval(timer);
	});
	const retryIn = $derived(secondsTo(session?.retry_at, now));

	async function end(): Promise<void> {
		await wrote(endSwap, "Sift couldn't end the Swap.");
	}
</script>

<svelte:head><title>Swaps</title></svelte:head>

{#snippet waiting(words: string, groups: SwapSession['manifest'] = null)}
	<Panel label="The {noun}">
		<Empty busy scope="block">{words}</Empty>
		{#if groups?.length}
			<SwapManifest {groups} label="What you offered" />
		{/if}
		<div class="finish">
			{@render ends()}
		</div>
	</Panel>
{/snippet}

{#snippet ends()}
	<Button tone={phoneWidth.yes ? 'secondary' : 'quiet'} {busy} onclick={() => void end()}>
		End the {noun}
	</Button>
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
						{@render ends()}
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
						<p class="lands">You're only receiving files in this Swap.</p>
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
					<p class="lands">{landingWords('the folder you chose', session.short_id)}</p>
					{#if session.manifest?.length}
						<ManifestOffer {session} {busy} ontake={take} />
					{:else}
						<OfferScreen screen={session.offer} sessionId={session.id} {busy} ontake={take} />
					{/if}
					<div class="finish">
						{@render ends()}
					</div>
				{:else if stage === 'starting'}
					{@render waiting(LABELS.running)}
				{:else if stage === 'progress'}
					<SwapProgress {session} {busy} onend={() => void end()} />
				{:else if stage === 'cut-off'}
					<Panel label="The {noun}">
						<p class="ended">{cutOffWords(session)}</p>
						{#if !gaveUp(session) && rejoinWords(session.rejoin_until, now, session.role)}
							<p class="lands">{rejoinWords(session.rejoin_until, now, session.role)}</p>
						{/if}
						<KeptFiles {session} />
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
							{@render ends()}
						</div>
					</Panel>
					{#if session.role === 'host' && session.token}
						<SwapToken token={session.token} sentence={session.sentence ?? ''} />
					{/if}
				{:else if stage === 'ended'}
					<SwapReceipt sessionId={session.id} />
				{/if}
			{:else if !problem}
				<Empty busy scope="block">Loading the Swap</Empty>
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
			{@render instead('join', 'Join a Swap instead')}
		{:else if !admin}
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
				<ul class="ways">
					{@render way('start', 'swap_horiz', SWAPS_WORDS.start, SWAPS_WORDS.startNote)}
					{@render way('join', 'content_paste', SWAPS_WORDS.join, SWAPS_WORDS.joinNote)}
				</ul>
			{:else}
				<div class="doors">
					<Panel label="Start a Swap">
						<p class="door">Send files to another person's Sift, receive files from it, or both.</p>
						<div class="finish">
							<Button tone="primary" onclick={() => open({ door: 'start' })}>Start a Swap</Button>
						</div>
					</Panel>
					<Panel label="Join a Swap">
						<p class="door">Join a Swap.</p>
						<div class="finish">
							<Button onclick={() => open({ door: 'join' })}>Join a Swap</Button>
						</div>
					</Panel>
					<Panel label="Exchange">
						<p class="door">
							You and the other person each send files. One of you starts the exchange, and the
							other joins.
						</p>
						<div class="finish">
							<Button onclick={() => open({ door: 'both-join' })}>Join an exchange</Button>
							<Button onclick={() => open({ door: 'both' })}>Start an exchange</Button>
						</div>
					</Panel>
				</div>
			{/if}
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
		container-type: inline-size;
	}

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

	.sections {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}

	.sections > div {
		min-inline-size: 0;
	}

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
		flex-wrap: wrap;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-2);
	}

	.doors .finish {
		align-self: end;
	}
</style>
