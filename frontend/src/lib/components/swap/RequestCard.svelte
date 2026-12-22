<script lang="ts">
	/*
	 * One request for a swap, the same card for the admin who answers it and the guest who sent it:
	 * the file's picture, who asked for what by name, where it stands and since when, and what its
	 * reader can press. Several files name the first and list the rest under Show each. The server
	 * names only what this reader may see; every file opens in place.
	 */
	import AssetLink from '$lib/components/common/AssetLink.svelte';
	import { Button, Panel, ShowMore, Tooltip } from '$lib/components/common';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import { openAssetInstead } from '$lib/player/asset-view';
	import { followSettingsLink } from '$lib/settings-ui/settings-link';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { sayAgo } from '$lib/shell/when';
	import {
		everyWords,
		filesOfRequest,
		mineWords,
		REQUEST_WORDS,
		USERS_HREF,
		type MySwapRequest,
		type RequestedFile,
		type SwapRequestRow
	} from '$lib/swap/requests';

	interface Props {
		/** The guest's own request, or an admin's row, which says who asked. */
		request: MySwapRequest | SwapRequestRow;
		/** The time the list was read, in seconds, so "how long ago" moves with it. */
		now: number;
		busy?: boolean;
		onwithdraw?: () => void;
		ondecline?: () => void;
		onapprove?: () => void;
		onopenswap?: (sessionId: string) => void;
		oncopy?: (token: string) => void;
	}

	let {
		request,
		now,
		busy = false,
		onwithdraw,
		ondecline,
		onapprove,
		onopenswap,
		oncopy
	}: Props = $props();

	const row = $derived('guest_name' in request ? request : null);
	const mine = $derived('guest_name' in request ? null : request);
	const guest = $derived(row?.guest_name ?? null);
	const total = $derived(request.files.total);

	/* The pages of files read after the first, dropped when the request holds a different number. */
	let further = $state<{ total: number; files: RequestedFile[] }>({ total: 0, files: [] });
	const files = $derived.by(() => {
		const first = request.files.items;
		if (further.total !== total) return first;
		const held = new Set(first.map((file) => file.id));
		return [...first, ...further.files.filter((file) => !held.has(file.id))];
	});
	const steps = new FirstFew(() => total, { held: () => files.length, fetch: readMore });
	const first = $derived(files[0]);
	/* Two are both named; of more, the first is and the rest are counted. */
	const second = $derived(total === 2 ? files[1] : undefined);
	const unshared = $derived(row?.no_longer_shared ?? 0);
	const lone = $derived(unshared === 1 ? files.find((file) => !file.shared) : undefined);

	async function readMore(): Promise<void> {
		try {
			const page = await filesOfRequest(request.id, files.length);
			further = {
				total: page.total,
				files: [...(further.total === page.total ? further.files : []), ...page.items]
			};
		} catch {
			toasts.show(REQUEST_WORDS.filesFailed, { tone: 'error' });
		}
	}
</script>

<!-- A long name is cut short, and said whole on hover and on focus. -->
{#snippet linked(file: RequestedFile)}<span class="name">
		<Tooltip label={file.name ?? ''} stretch shrinks>
			<span class="cut">
				<AssetLink id={file.id}>{file.name ?? REQUEST_WORDS.unnamed(file)}</AssetLink>
			</span>
		</Tooltip>
	</span>{/snippet}

{#snippet named(file: RequestedFile)}{#if file.name}{REQUEST_WORDS.the(
			file
		)}{' '}{/if}{@render linked(file)}{/snippet}

{#snippet picture(file: RequestedFile)}
	<span class="picture">
		<Thumb
			kind="asset"
			id={file.id}
			art={file.art}
			href="/asset/{file.id}"
			onclick={(event) => openAssetInstead(event, file.id)}
		/>
	</span>
{/snippet}

<div class="card">
	<Panel label={guest ? REQUEST_WORDS.from(guest) : REQUEST_WORDS.yours} gap="sm">
		<div class="head">
			{#if first}{@render picture(first)}{/if}
			<div class="words">
				<p class="what">
					{#if guest}<a
							class="who"
							href={USERS_HREF}
							onclick={(event) => followSettingsLink(event, USERS_HREF)}
						>
							{guest}
						</a>{:else}{REQUEST_WORDS.you}{/if}
					{REQUEST_WORDS.askedFor}
					{#if first}{@render named(first)}{#if second}{' '}{REQUEST_WORDS.and}
							{@render named(second)}{:else if total > 1}{' '}{REQUEST_WORDS.andMore(
								total - 1
							)}{/if}{:else}{REQUEST_WORDS.aSwap}{/if}
				</p>
				<p class="state">
					{row ? everyWords(row) : mine ? mineWords(mine.state) : ''}
					{'\u00b7'}
					{REQUEST_WORDS.asked(sayAgo(request.asked_at, now))}
				</p>
				{#if total === 0}
					<p class="note">
						{guest ? REQUEST_WORDS.noneFrom(guest) : REQUEST_WORDS.noneOfYours}
					</p>
				{:else if guest && lone && total > 1}
					<p class="note">{@render linked(lone)} {REQUEST_WORDS.isNoLongerShared(guest)}</p>
				{:else if guest && unshared > 0}
					<p class="note">{REQUEST_WORDS.noLongerShared(unshared, total, guest)}</p>
				{/if}
			</div>
			{#if mine?.state === 'waiting'}
				<div class="finish">
					<Button tone="quiet" {busy} onclick={onwithdraw}>{REQUEST_WORDS.withdraw}</Button>
				</div>
			{:else if row?.state === 'waiting'}
				<div class="finish">
					<Button tone="quiet" {busy} onclick={ondecline}>{REQUEST_WORDS.decline}</Button>
					<Button tone="primary" {busy} onclick={onapprove}>{REQUEST_WORDS.approve}</Button>
				</div>
			{:else if row?.session_id && (row.state === 'open' || row.state === 'moving')}
				{@const sessionId = row.session_id}
				<div class="finish">
					<Button onclick={() => onopenswap?.(sessionId)}>{REQUEST_WORDS.openSwap}</Button>
				</div>
			{/if}
		</div>

		{#if total > 1}
			<details class="each">
				<summary>{REQUEST_WORDS.each}</summary>
				<ul class="files">
					{#each steps.of(files) as file (file.id)}
						<li>
							{@render picture(file)}<span class="file">
								{@render named(file)}{#if guest && !file.shared}{' '}<span class="note">
										{REQUEST_WORDS.unshared(guest)}
									</span>{/if}
							</span>
						</li>
					{/each}
				</ul>
				<ShowMore of={steps} noun="files" />
			</details>
		{/if}

		{#if mine?.token}
			{@const token = mine.token}
			<p class="note">{REQUEST_WORDS.tokenHow}</p>
			<div class="token">
				<code>{token}</code>
				<Button onclick={() => oncopy?.(token)}>{REQUEST_WORDS.copy}</Button>
			</div>
		{:else if mine?.code}
			<p class="note">{REQUEST_WORDS.codeHow}</p>
			<p class="code"><code>{mine.code}</code></p>
		{/if}
	</Panel>
</div>

<style>
	.what,
	.state,
	.note,
	.code {
		margin: 0;
	}

	.card {
		container-type: inline-size;
	}

	.head {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.picture {
		flex: none;
	}

	.words {
		display: grid;
		flex: 1;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.what {
		overflow-wrap: anywhere;
		color: var(--sift-ink);
	}

	/* Never wider than the line it is on, so a long one is cut and nothing is pushed out. */
	.name {
		display: inline-flex;
		max-inline-size: 100%;
		vertical-align: bottom;
	}

	.cut {
		display: block;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.who {
		border-radius: var(--radius-sm);
		color: var(--sift-accent-text);
		text-decoration: none;
		text-underline-offset: 2px;
	}

	.who:hover,
	.who:focus-visible {
		text-decoration: underline;
	}

	.state,
	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.each summary {
		cursor: pointer;
		border-radius: var(--radius-sm);
		font: var(--text-label);
		color: var(--sift-ink-2);
		transition: color var(--dur-instant) var(--ease);
	}

	.each summary:hover {
		color: var(--hover-ink);
		text-decoration: underline;
	}

	.files {
		display: grid;
		gap: var(--space-2);
		margin: var(--space-2) 0 0;
		padding: 0;
		list-style: none;
	}

	.files li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.file {
		flex: 1;
		min-inline-size: 0;
	}

	.token {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.token code {
		min-inline-size: 0;
		overflow-wrap: anywhere;
		font: var(--text-data);
		user-select: all;
	}

	.finish {
		display: flex;
		flex: none;
		flex-wrap: wrap;
		justify-content: flex-end;
		gap: var(--space-2);
	}

	/* A narrow card has no room beside the words: the buttons go under them. */
	@container (width < 560px) {
		.head {
			flex-wrap: wrap;
		}

		.words {
			flex-basis: calc(100% - 44px - var(--space-3));
		}

		.finish {
			flex-basis: 100%;
		}
	}
</style>
