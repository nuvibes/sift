<script lang="ts">
	/* NOT ON THE GALLERY: it reads this library's real requests and opens real swaps. */
	/*
	 * Requests for a swap, a card each (`RequestCard`): a guest's own, or every guest's for an
	 * admin, whose Approve goes through the tunnel chosen above the list.
	 */
	import { faultOr } from '$lib/api/fault';
	import { onMount, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { ApiError } from '$lib/api/client';
	import {
		Button,
		Empty,
		Loading,
		Panel,
		Problem,
		RowSkeleton,
		SectionHeading,
		ShowMore
	} from '$lib/components/common';
	import { FIRST_FEW } from '$lib/components/common/first-few';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { jobChanges, messageChanges, whenChanged } from '$lib/library/changes.svelte';
	import { place } from '$lib/components/common/toast-pieces';
	import { copyText } from '$lib/shell/clipboard';
	import { session } from '$lib/shell/session.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import { toasts } from '$lib/shell/toasts.svelte';
	import {
		approveRequest,
		declinedToast,
		declineRequest,
		everyRequest,
		myRequests,
		putBackToast,
		REQUEST_WORDS,
		undoDecline,
		USERS_HREF,
		withdrawRequest,
		type MySwapRequest,
		type RequestPage,
		type SwapRequestRow
	} from '$lib/swap/requests';
	import { requestAnchor, swapHref, SWAPS_SECTION } from '$lib/swap/swaps-page';
	import RequestCard from './RequestCard.svelte';
	import SentToGuests from './SentToGuests.svelte';
	import SwapTunnelChooser from './SwapTunnelChooser.svelte';

	interface Props {
		/** The request a link leads to: brought into view, with what it asks for listed. */
		request?: string | null;
	}

	let { request = null }: Props = $props();

	const admin = $derived(session.isAdmin);
	const here = stillHere();

	let mine = $state<RequestPage<MySwapRequest> | null>(null);
	let every = $state<RequestPage<SwapRequestRow> | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state<string | null>(null);
	let tunnelId = $state('');
	const held = $derived(admin ? every : mine);
	/* The first few requests, then more by a press, read a page at a time. */
	const listed = new FirstFew(() => held?.total ?? 0, {
		held: () => held?.items.length ?? 0,
		fetch: read
	});

	async function read(wanted = held?.items.length ?? 0): Promise<void> {
		try {
			now = Date.now() / 1000;
			const holding = request ?? undefined;
			if (admin) every = await everyRequest(wanted, holding);
			else mine = await myRequests(wanted, holding);
			looked = holding ?? null;
			problem = null;
		} catch (error) {
			problem = faultOr(error, REQUEST_WORDS.failed);
		}
	}
	onMount(() => void read());
	/* Rung for an answer, a new request or a withdrawal, and for the guest who asked when their
	 * swap's token or code changes or the swap ends: a guest is never sent the jobs bell. */
	whenChanged(messageChanges, () => void read());
	/* For an admin, the swap a request opened moves on with the jobs. */
	whenChanged(jobChanges, () => void read());

	/* The link's request, looked for by the last read, and the one already brought into view. */
	let looked = $state<string | null>(null);
	let landed: string | null = null;
	$effect(() => {
		const to = request;
		if (to === null) landed = null;
		if (to === null || held === null || to === landed) return;
		const there = held.items.some((one) => one.id === to);
		if (!there && looked !== to) {
			void read();
			return;
		}
		landed = to;
		const at = there ? requestAnchor(to) : SWAPS_SECTION.requests;
		void tick().then(() =>
			document.getElementById(at)?.scrollIntoView?.({ block: there ? 'center' : 'start' })
		);
	});

	/* One past the first few stands first, so a link always lands on a card that is drawn. */
	function ordered<T extends { id: string }>(rows: T[]): T[] {
		const at = rows.findIndex((one) => one.id === request);
		return at < FIRST_FEW ? rows : [rows[at], ...rows.slice(0, at), ...rows.slice(at + 1)];
	}

	/** Whether the act was done; one refused says why. */
	async function press(id: string, act: () => Promise<unknown>): Promise<boolean> {
		busy = id;
		try {
			await act();
			return true;
		} catch (error) {
			const words = error instanceof ApiError ? (error.detail ?? null) : null;
			toasts.show(words ?? REQUEST_WORDS.notDone, { tone: 'error', failure: error });
			return false;
		} finally {
			busy = null;
			await read();
		}
	}

	/* The swap opened is shown, or only offered to an admin who has left the requests. */
	async function approve({ id, guest_name }: SwapRequestRow, sendAgain: boolean): Promise<void> {
		if (!tunnelId) {
			toasts.show(REQUEST_WORDS.noTunnel, { tone: 'error' });
			return;
		}
		let opened: SwapRequestRow | null = null;
		await press(id, async () => {
			opened = await approveRequest(id, tunnelId, sendAgain);
		});
		const sessionId = (opened as SwapRequestRow | null)?.session_id;
		if (!sessionId) return;
		const swap = swapHref(sessionId);
		if (here()) void goto(swap);
		else
			toasts.show(['Approved ', place(guest_name, USERS_HREF), "'s request"], {
				tone: 'success',
				action: { label: REQUEST_WORDS.openSwap, run: () => void goto(swap) }
			});
	}

	/* Named from the row as it was pressed: the list is read again before the toast shows. */
	async function decline(row: SwapRequestRow): Promise<void> {
		if (!(await press(row.id, () => declineRequest(row.id)))) return;
		toasts.show(declinedToast(row), {
			action: { label: REQUEST_WORDS.undo, run: () => void putBack(row) }
		});
	}

	async function putBack(row: SwapRequestRow): Promise<void> {
		if (await press(row.id, () => undoDecline(row.id))) toasts.show(putBackToast(row));
	}

	async function copy(token: string): Promise<void> {
		const done = await copyText(token);
		toasts.show(done ? REQUEST_WORDS.copied : REQUEST_WORDS.notCopied, {
			tone: done ? 'success' : 'error'
		});
	}

	/* Read again with the list, so "how long ago" moves with it. */
	let now = $state(Date.now() / 1000);
</script>

<section class="requests">
	<SectionHeading id={SWAPS_SECTION.requests}>{REQUEST_WORDS.title}</SectionHeading>
	<Problem message={problem}>
		{#snippet action()}
			<Button onclick={() => void read()}>{REQUEST_WORDS.again}</Button>
		{/snippet}
	</Problem>

	{#if admin}
		{#if every === null}
			{#if !problem}<Loading scope="part" label="Loading the requests">
					<RowSkeleton edges rows={2} ends={['press']} />
				</Loading>{/if}
		{:else if every.total === 0}
			<Empty icon="swap_horiz" scope="block">{REQUEST_WORDS.everyEmpty}</Empty>
		{:else}
			{#if every.items.some((row) => row.state === 'waiting')}
				<div class="tunnel">
					<Panel label="Tunnel">
						<p class="note">{REQUEST_WORDS.tunnel}</p>
						<SwapTunnelChooser side="host" bind:value={tunnelId} />
					</Panel>
				</div>
			{/if}
			<ul class="list">
				{#each listed.of(ordered(every.items)) as row (row.id)}
					<li id={requestAnchor(row.id)}>
						<RequestCard
							request={row}
							linked={row.id === request}
							{now}
							busy={busy === row.id}
							ondecline={() => void decline(row)}
							onapprove={(sendAgain) => void approve(row, sendAgain)}
							onopenswap={(sessionId) => void goto(swapHref(sessionId))}
						/>
					</li>
				{/each}
			</ul>
			<ShowMore of={listed} noun={REQUEST_WORDS.noun} />
		{/if}
		<SentToGuests />
	{:else if mine === null}
		{#if !problem}<Loading scope="part" label="Loading the requests">
				<RowSkeleton edges rows={2} ends={['press']} />
			</Loading>{/if}
	{:else if mine.total === 0}
		<Empty icon="swap_horiz" scope="block">{REQUEST_WORDS.mineEmpty}</Empty>
	{:else}
		<ul class="list">
			{#each listed.of(ordered(mine.items)) as one (one.id)}
				<li id={requestAnchor(one.id)}>
					<RequestCard
						request={one}
						linked={one.id === request}
						{now}
						busy={busy === one.id}
						onwithdraw={() => void press(one.id, () => withdrawRequest(one.id))}
						oncopy={(token) => void copy(token)}
					/>
				</li>
			{/each}
		</ul>
		<ShowMore of={listed} noun={REQUEST_WORDS.noun} />
	{/if}
</section>

<style>
	.requests {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	/* As many cards across as fit at a card's reading width, so a wide page is filled. */
	.list {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(100%, var(--reading-measure)), 1fr));
		align-items: start;
		gap: var(--space-4);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	/* A choice, not a list: no wider than one card. */
	.tunnel {
		max-inline-size: var(--page-measure);
	}

	.note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
