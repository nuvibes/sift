<script lang="ts" module>
	import type { DownloadItem as Item } from './queue.svelte';

	export interface DetailCan {
		cookies?: boolean;
		retry?: boolean;
		resume?: boolean;
	}

	export function detailOffers(
		item: Item,
		sentence: string | null | undefined,
		can: DetailCan
	): Set<string> {
		const offers = new Set<string>();
		if (item.status === 'paused' && can.resume) offers.add('resume');
		const failing = item.status === 'failed' || item.status === 'blocked';
		if (failing && sentence) {
			if (item.status === 'blocked' && can.cookies && (item.site_key ?? item.site)) {
				offers.add('cookies');
			}
			if (can.retry) offers.add('retry');
		}
		return offers;
	}
</script>

<script lang="ts">
	import AssetLink from '$lib/components/common/AssetLink.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { whenText } from '$lib/components/common/history';
	import { copyText } from '$lib/shell/clipboard';
	import ExitAddress from '$lib/settings-ui/ExitAddress.svelte';
	import { addressPhrase } from '$lib/settings-ui/tunnels-state.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { destinationWord, type DownloadItem } from './queue.svelte';
	import { api, type ApiPath } from '$lib/api/client';
	import type { components } from '$lib/api/schema';

	interface Props {
		item: DownloadItem;
		now: number;
		sentence?: string | null;
		raw?: string | null;
		oncookies?: (site: string) => void;
		onretry?: (id: string) => void;
		onresume?: (id: string) => void;
		onopen?: (assetId: string) => void;
		gone?: boolean;
	}

	let { item, sentence, raw, oncookies, onretry, onresume, onopen, gone = false }: Props = $props();

	type DownloadFiles = components['schemas']['DownloadFiles'];
	type DownloadFile = DownloadFiles['files'][number];
	type LeftOut = DownloadFiles['left_out'][number];
	const manyFiles = $derived(item.status === 'done' && (item.progress?.total_files ?? 0) > 1);
	let files = $state<DownloadFile[] | null>(null);
	const lost = $derived(
		['done', 'duplicate'].includes(item.status) ? (item.files_left_out ?? 0) : 0
	);
	const keptWhich = $derived(lost > 0 && Boolean(item.left_out_name));
	let leftOut = $state<LeftOut[]>([]);
	let unread = $state(false);
	let failure: unknown = $state(null);
	const steps = new FirstFew(() => leftOut.length);
	const id = $derived(item.id);
	$effect(() => {
		if (!manyFiles && !keptWhich) return;
		api.get<DownloadFiles>(`/downloads/${id}/files` as ApiPath).then(
			(page) => {
				files = page.files;
				leftOut = page.left_out;
				unread = false;
			},
			(error: unknown) => {
				files = [];
				[unread, failure] = [true, error];
			}
		);
	});

	const failing = $derived(item.status === 'failed' || item.status === 'blocked');

	const offers = $derived(
		detailOffers(item, sentence, {
			cookies: oncookies !== undefined,
			retry: onretry !== undefined,
			resume: onresume !== undefined
		})
	);

	const held = $derived(item.status === 'paused');

	const waiting = $derived(
		item.status === 'queued' || item.status === 'running' ? (item.waiting ?? '') : ''
	);

	const consequence = $derived(
		item.status === 'blocked'
			? 'You need to add cookies for this Site before you can download from it.'
			: "This link didn't download any files."
	);

	const shownUrl = $derived(item.shown_url ?? item.url ?? '');

	const tunnel = $derived(item.via && item.via.toLowerCase() !== 'direct' ? item.via : null);

	const folder = $derived(item.folder ?? null);

	const named = $derived(item.filename ?? item.remembered_filename ?? '');

	const toFolder = $derived(destinationWord(item.status));

	function copyDetails() {
		const lines = [sentence, raw, item.url].filter(Boolean).join('\n');
		void copyText(lines).then((landed) => {
			if (landed) toasts.show('Details copied', { tone: 'success' });
		});
	}
</script>

<div class="detail">
	{#if held}
		<div class="held">
			<p class="consequence">Paused. Resume continues from where the download stopped.</p>
			<div class="fixes">
				{#if offers.has('resume')}
					<Button tone="primary" icon="play_arrow" onclick={() => onresume?.(item.id)}>
						Resume
					</Button>
				{/if}
			</div>
		</div>
	{/if}

	{#if waiting}
		<div class="waits">
			<p class="consequence">{waiting}</p>
		</div>
	{/if}

	{#if failing && sentence}
		<div class="failure">
			<Problem message={sentence} />
			<p class="consequence">{consequence}</p>
			{#if raw}
				<p class="raw">{raw}</p>
			{/if}
			<div class="fixes">
				{#if offers.has('cookies')}
					<Button
						tone="primary"
						icon="cookie"
						onclick={() => oncookies?.(item.site_key ?? item.site ?? '')}
					>
						Add cookies
					</Button>
				{/if}
				{#if offers.has('retry')}
					<Button tone="secondary" icon="sync" onclick={() => onretry?.(item.id)}>Try again</Button>
				{/if}
				<Button tone="quiet" onclick={copyDetails}>Copy the details</Button>
			</div>
		</div>
	{/if}

	<dl class="facts">
		{#if shownUrl}
			<dt>Link</dt>
			<dd>
				{#if gone || !item.url}
					<span class="address gone">{shownUrl}</span>
				{:else}
					<a
						class="address"
						href={item.url}
						target="_blank"
						rel="noreferrer noopener"
						aria-label="Open this address in a new tab"
					>
						{shownUrl}
					</a>
				{/if}
			</dd>
		{/if}

		<dt>Site</dt>
		<dd>
			{#if item.site_id && !gone}
				<a class="plain" href={`/sites/${item.site_id}`}>{item.site ?? item.site_name}</a>
			{:else}
				{item.site ?? item.site_name ?? 'Not recognized'}
			{/if}
		</dd>

		{#if tunnel}
			<dt>Tunnel</dt>
			<dd>{tunnel}</dd>
			{#if item.via_address}
				<dt>Tunnel server</dt>
				<dd>
					<span class="via">
						<ExitAddress address={item.via_address} what={addressPhrase(tunnel, 'then')} />
					</span>
				</dd>
			{/if}
		{:else}
			<dt>IP used</dt>
			<dd>{item.via ? 'Your own' : 'Not recorded'}</dd>
		{/if}

		<dt>{toFolder}</dt>
		<dd>
			{#if folder}
				<span class="folder">{folder.name}</span>
				{#if folder.path}<span class="where">{folder.path}</span>{/if}
			{:else}
				No download folder
			{/if}
		</dd>

		<dt>Added</dt>
		<dd>{whenText(item.created_at)}</dd>

		{#if manyFiles && files && files.length > 0}
			<dt>Files</dt>
			<dd>
				<ul class="files">
					{#each files as file (file.asset_id)}
						<li>
							{#if onopen}
								<Button tone="link" onclick={() => onopen?.(file.asset_id)}>
									{file.filename ?? file.asset_id}
								</Button>
							{:else}
								<AssetLink id={file.asset_id}>{file.filename ?? file.asset_id}</AssetLink>
							{/if}
						</li>
					{/each}
				</ul>
			</dd>
		{/if}

		{#if lost > 0}
			<dt>Files that weren't downloaded</dt>
			<dd>
				{#if !keptWhich}
					{lost === 1
						? "1 file. Sift didn't save its filename."
						: `${counted(lost)} files. Sift didn't save their filenames.`}
				{:else if unread}
					<Problem
						{failure}
						message="Sift couldn't load the files it didn't download. Reload the page to try again."
					/>
				{:else}
					<ul class="losses">
						{#each steps.of(leftOut) as one, at (at)}
							<li>
								<span>{one.name}</span>
								<span class="reason">{one.reason}</span>
							</li>
						{/each}
					</ul>
					<ShowMore of={steps} noun="files" />
					{#if leftOut.length > 0 && lost > leftOut.length}
						<p class="reason">
							Sift only saved the names of the first {counted(leftOut.length)} of the {counted(
								lost
							)} files it didn't download.
						</p>
					{/if}
				{/if}
			</dd>
		{/if}

		{#if named}
			<dt>File</dt>
			<dd>
				{#if item.asset_id && !gone}
					{#if onopen}
						<Button tone="link" onclick={() => onopen?.(item.asset_id ?? '')}>{named}</Button>
					{:else}
						<AssetLink id={item.asset_id}>{named}</AssetLink>
					{/if}
				{:else}
					<span class="gone">{named}</span>
				{/if}
			</dd>
		{/if}
	</dl>
</div>

<style>
	.detail {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-end: var(--space-2);
		padding: var(--space-3) var(--space-4);
		background: var(--sift-card);
		border-radius: var(--radius-md);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.failure,
	.held,
	.waits {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.consequence,
	.raw {
		margin: 0;
	}

	.raw {
		color: var(--sift-ink-3);
		font: var(--text-data);
	}

	.fixes {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.facts {
		display: grid;
		grid-template-columns: max-content 1fr;
		align-items: baseline;
		gap: var(--space-1) var(--space-3);
		margin: 0;
	}

	.facts dt {
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.facts dd {
		margin: 0;
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.via {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}

	.folder,
	.where {
		display: block;
	}

	.where {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.gone {
		text-decoration: line-through;
		color: var(--sift-ink-3);
	}

	.address {
		color: var(--sift-ink-3);
		text-decoration: none;
		transition: color var(--dur-instant) var(--ease);
	}

	.address:hover {
		color: var(--sift-accent);
		text-decoration: underline;
	}

	.address:focus-visible,
	.plain:focus-visible {
		outline: none;
		border-radius: var(--radius-sm);
		box-shadow: var(--focus-ring);
	}

	.plain {
		color: inherit;
		text-decoration: none;
		transition: color var(--dur-instant) var(--ease);
	}

	.plain:hover {
		color: var(--sift-ink);
		text-decoration: underline;
	}

	.reason {
		display: block;
		margin: 0;
		color: var(--sift-ink-3);
	}

	.files,
	.losses {
		margin: 0;
		padding: 0;
		list-style: none;
		display: grid;
		gap: var(--space-1);
	}

	.files :global(:is(.btn.link, a)) {
		overflow-wrap: anywhere;
		text-align: start;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.files li {
			display: flex;
			align-items: center;
			min-block-size: var(--touch-target);
		}

		.files {
			margin-block-end: var(--space-3);
		}
	}
</style>
