<script lang="ts">
	/* NOT ON THE GALLERY: it reads this library's real requests and opens real swaps. */
	/*
	 * Requests for a swap. A guest sees their own: the state, how many files they may still see,
	 * the token to paste into their own Sift once an admin approves, and Withdraw while one waits.
	 * An admin sees every guest's: the first few files as pictures, how many are no longer shared,
	 * Approve through the tunnel chosen above the list, and Decline.
	 */
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { ApiError } from '$lib/api/client';
	import { Button, Empty, Panel, Problem, ShowMore } from '$lib/components/common';
	import { FirstFew, FirstFewEach } from '$lib/components/common/show-more.svelte';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import SwapTunnelChooser from '$lib/components/swap/SwapTunnelChooser.svelte';
	import { jobChanges, messageChanges, whenChanged } from '$lib/library/changes.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { sayAgo } from '$lib/shell/when';
	import {
		approveRequest,
		declineRequest,
		everyRequest,
		everyWords,
		mineWords,
		myRequests,
		REQUEST_WORDS,
		withdrawRequest,
		type MySwapRequest,
		type SwapRequestRow
	} from '$lib/swap/requests';

	const admin = $derived(session.isAdmin);

	let mine = $state<MySwapRequest[] | null>(null);
	let every = $state<SwapRequestRow[] | null>(null);
	let problem = $state<string | null>(null);
	let busy = $state<string | null>(null);
	let tunnelId = $state('');
	/* How many of each request's pictures are drawn, by its id. */
	const pictures = new FirstFewEach();
	const steps = (row: SwapRequestRow) => pictures.of(row.id, () => row.files.length);
	/* The requests themselves: the first few, then more by a press. */
	const listed = new FirstFew(() => (admin ? every : mine)?.length ?? 0);

	async function read(): Promise<void> {
		try {
			now = Date.now() / 1000;
			if (admin) every = await everyRequest();
			else mine = await myRequests();
			problem = null;
		} catch {
			problem = REQUEST_WORDS.failed;
		}
	}
	onMount(() => void read());
	/* An answer, a new request or a withdrawal posts a message, which rings this bell. */
	whenChanged(messageChanges, () => void read());
	/* The swap a request opened moves on with the jobs. */
	whenChanged(jobChanges, () => void read());

	async function press(id: string, act: () => Promise<unknown>): Promise<void> {
		busy = id;
		try {
			await act();
		} catch (error) {
			const words = error instanceof ApiError ? (error.detail ?? null) : null;
			toasts.show(words ?? REQUEST_WORDS.notDone, { tone: 'error' });
		} finally {
			busy = null;
			await read();
		}
	}

	async function approve(id: string): Promise<void> {
		let opened: SwapRequestRow | null = null;
		await press(id, async () => {
			opened = await approveRequest(id, tunnelId);
		});
		const sessionId = (opened as SwapRequestRow | null)?.session_id;
		if (sessionId) void goto(`/swap?${new URLSearchParams({ session: sessionId })}`);
	}

	async function copy(token: string): Promise<void> {
		const done = await copyText(token);
		toasts.show(done ? REQUEST_WORDS.copied : REQUEST_WORDS.notCopied, {
			tone: done ? 'success' : 'error'
		});
	}

	/* Read again with the list, so "how long ago" moves with it. */
	let now = $state(Date.now() / 1000);
	const asked = (at: number) => sayAgo(at, now);
</script>

<PageFrame>
	{#snippet header()}
		<PageHeader title={REQUEST_WORDS.title} icon="swap_horiz" />
	{/snippet}

	<div class="requests">
		<Problem message={problem}>
			{#snippet action()}
				<Button size="small" onclick={() => void read()}>{REQUEST_WORDS.again}</Button>
			{/snippet}
		</Problem>

		{#if admin}
			{#if every === null}
				{#if !problem}<Empty busy scope="block">Reading the requests</Empty>{/if}
			{:else if every.length === 0}
				<Empty scope="block">{REQUEST_WORDS.everyEmpty}</Empty>
			{:else}
				{#if every.some((row) => row.state === 'waiting')}
					<Panel label="Tunnel">
						<p class="note">{REQUEST_WORDS.tunnel}</p>
						<SwapTunnelChooser side="host" bind:value={tunnelId} />
					</Panel>
				{/if}
				<ul class="list">
					{#each every.slice(0, listed.shown) as row (row.id)}
						<li>
							<Panel label={row.guest_name}>
								<!-- The panel's label is spoken only: who asked is said in sight too. -->
								<p class="who">{row.guest_name}</p>
								<p class="state">
									{everyWords(row.state)}
									{'\u00b7'}
									{asked(row.asked_at)}
								</p>
								{#if row.files.length > 0}
									<p class="note">{REQUEST_WORDS.asked(row.files.length)}</p>
									<ul class="thumbs">
										{#each row.files.slice(0, steps(row).shown) as id (id)}
											<li><Thumb kind="asset" {id} /></li>
										{/each}
									</ul>
									<ShowMore of={steps(row)} noun="files" />
								{/if}
								{#if row.no_longer_shared > 0}
									<p class="note">
										{REQUEST_WORDS.noLongerShared(row.no_longer_shared, row.guest_name)}
									</p>
								{/if}
								<div class="finish">
									{#if row.state === 'waiting'}
										<Button
											tone="quiet"
											busy={busy === row.id}
											onclick={() => void press(row.id, () => declineRequest(row.id))}
										>
											{REQUEST_WORDS.decline}
										</Button>
										<Button
											tone="primary"
											busy={busy === row.id}
											onclick={() => void approve(row.id)}
										>
											{REQUEST_WORDS.approve}
										</Button>
									{:else if row.session_id && (row.state === 'open' || row.state === 'moving')}
										<Button
											onclick={() =>
												void goto(
													`/swap?${new URLSearchParams({ session: row.session_id ?? '' })}`
												)}
										>
											{REQUEST_WORDS.openSwap}
										</Button>
									{/if}
								</div>
							</Panel>
						</li>
					{/each}
				</ul>
				<ShowMore of={listed} noun={REQUEST_WORDS.noun} />
			{/if}
		{:else if mine === null}
			{#if !problem}<Empty busy scope="block">Reading the requests</Empty>{/if}
		{:else if mine.length === 0}
			<Empty scope="block">{REQUEST_WORDS.mineEmpty}</Empty>
		{:else}
			<ul class="list">
				{#each mine.slice(0, listed.shown) as one (one.id)}
					<li>
						<Panel label={REQUEST_WORDS.asked(one.files)}>
							<p class="state">
								{mineWords(one.state)}
								{'\u00b7'}
								{asked(one.asked_at)}
							</p>
							<p class="note">{REQUEST_WORDS.asked(one.files)}</p>
							{#if one.token}
								<p class="note">{REQUEST_WORDS.tokenHow}</p>
								<div class="token">
									<code>{one.token}</code>
									<Button size="small" onclick={() => void copy(one.token ?? '')}>
										{REQUEST_WORDS.copy}
									</Button>
								</div>
							{:else if one.code}
								<p class="note">{REQUEST_WORDS.codeHow}</p>
								<p class="code"><code>{one.code}</code></p>
							{/if}
							{#if one.state === 'waiting'}
								<div class="finish">
									<Button
										tone="quiet"
										busy={busy === one.id}
										onclick={() => void press(one.id, () => withdrawRequest(one.id))}
									>
										{REQUEST_WORDS.withdraw}
									</Button>
								</div>
							{/if}
						</Panel>
					</li>
				{/each}
			</ul>
			<ShowMore of={listed} noun={REQUEST_WORDS.noun} />
		{/if}
	</div>
</PageFrame>

<style>
	.requests,
	.list {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	/* A page of reading: no wider on a wide window. */
	.requests {
		max-inline-size: var(--page-measure);
	}

	.who {
		margin: 0;
		font: var(--text-h3);
		color: var(--sift-ink);
	}

	.list,
	.thumbs {
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.state,
	.note,
	.code {
		margin: 0;
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.thumbs {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(4rem, 1fr));
		gap: var(--space-2);
	}

	.token {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.token code {
		min-width: 0;
		overflow-wrap: anywhere;
		font: var(--text-data);
		user-select: all;
	}

	.finish {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
