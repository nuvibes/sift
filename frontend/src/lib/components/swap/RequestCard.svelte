<script lang="ts">
	import AssetLink from '$lib/components/common/AssetLink.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { hrefOf, markOfLinkKind, whenText } from '$lib/components/common/history';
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
		sentBefore,
		USERS_HREF,
		type MySwapRequest,
		type RequestedFile,
		type SentBefore,
		type SwapRequestRow
	} from '$lib/swap/requests';
	import SentFiles from './SentFiles.svelte';

	interface Props {
		request: MySwapRequest | SwapRequestRow;
		now: number;
		busy?: boolean;
		linked?: boolean;
		onwithdraw?: () => void;
		ondecline?: () => void;
		onapprove?: (sendAgain: boolean) => void;
		onopenswap?: (sessionId: string) => void;
		oncopy?: (token: string) => void;
	}

	let {
		request,
		now,
		busy = false,
		linked = false,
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

	let further = $state<{ total: number; files: RequestedFile[] }>({ total: 0, files: [] });
	const files = $derived.by(() => {
		const first = request.files.items;
		if (further.total !== total) return first;
		const held = new Set(first.map((file) => file.id));
		return [...first, ...further.files.filter((file) => !held.has(file.id))];
	});
	const steps = new FirstFew(() => total, { held: () => files.length, fetch: readMore });
	const first = $derived(files[0]);
	const second = $derived(total === 2 ? files[1] : undefined);
	const unshared = $derived(row?.no_longer_shared ?? 0);
	const lone = $derived(unshared === 1 ? files.find((file) => !file.shared) : undefined);
	const isThing = (file: RequestedFile) => (file.kind ?? 'asset') !== 'asset';
	const things = $derived(files.some(isThing));
	const pageOfThing = (file: RequestedFile) =>
		hrefOf({ kind: file.kind ?? 'asset', id: file.id } as Parameters<typeof hrefOf>[0]);
	const deleted = $derived(row?.deleted_things ?? 0);
	const sent = $derived(row?.already_sent ?? 0);
	let sendAgain = $state(false);
	let sentOne = $state<SentBefore | null>(null);
	$effect(() => {
		const id = request.id;
		sentOne = null;
		if (sent !== 1) return;
		void sentBefore(id, 0).then(
			(page) => {
				if (request.id === id) sentOne = page.items[0] ?? null;
			},
			() => {}
		);
	});

	async function readMore(): Promise<void> {
		try {
			const page = await filesOfRequest(request.id, files.length);
			further = {
				total: page.total,
				files: [...(further.total === page.total ? further.files : []), ...page.items]
			};
		} catch (error) {
			toasts.show(REQUEST_WORDS.filesFailed, { tone: 'error', failure: error });
		}
	}
</script>

{#snippet nameLink(file: RequestedFile)}<span class="name">
		<Tooltip label={file.name ?? ''} stretch shrinks>
			<span class="cut">
				{#if isThing(file)}<a class="who" href={pageOfThing(file)}>
						{file.name ?? REQUEST_WORDS.unnamed(file)}
					</a>{:else}<AssetLink id={file.id}>
						{file.name ?? REQUEST_WORDS.unnamed(file)}
					</AssetLink>{/if}
			</span>
		</Tooltip>
	</span>{/snippet}

{#snippet named(file: RequestedFile)}{#if file.name}{REQUEST_WORDS.the(
			file
		)}{' '}{/if}{@render nameLink(file)}{/snippet}

{#snippet again()}
	<Checkbox
		state={sendAgain ? 'on' : 'off'}
		label={REQUEST_WORDS.sendAgain}
		onchange={(next) => (sendAgain = next === 'on')}
	/>
{/snippet}

{#snippet picture(file: RequestedFile)}
	<span class="picture">
		{#if isThing(file)}
			<Thumb
				kind={file.kind ?? ''}
				id={file.id}
				standIn={markOfLinkKind(file.kind ?? '') ?? 'article'}
			/>
		{:else}
			<Thumb
				kind="asset"
				id={file.id}
				art={file.art}
				href="/asset/{file.id}"
				onclick={(event) => openAssetInstead(event, file.id)}
			/>
		{/if}
	</span>
{/snippet}

{#snippet holds(
	file: RequestedFile
)}{#if file.shared && file.files !== null && file.files !== undefined}<span class="note">
			{REQUEST_WORDS.holds(file.files, guest)}
		</span>{/if}{/snippet}

<div class="card" class:linked>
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
								total - 1,
								things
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
					<p class="note">{@render nameLink(lone)} {REQUEST_WORDS.isNoLongerShared(guest)}</p>
				{:else if guest && unshared > 0}
					<p class="note">{REQUEST_WORDS.noLongerShared(unshared, total, guest, things)}</p>
				{/if}
				{#if total === 1 && first && isThing(first)}
					<p class="note">{@render holds(first)}</p>
				{/if}
				{#if guest && deleted > 0}
					<p class="note">{REQUEST_WORDS.deleted(deleted, guest)}</p>
				{/if}
				{#if guest && sent === 1 && sentOne}
					<p class="note">
						{REQUEST_WORDS.sentOne(guest)}
						{REQUEST_WORDS.sentOneFile}
						{@render nameLink(sentOne)}
						{REQUEST_WORDS.sentOn(whenText(sentOne.sent_at, now))}
					</p>
				{:else if guest && sent > 1}
					<p class="note">{REQUEST_WORDS.sentSome(sent, guest)}</p>
				{/if}
				{#if guest && sent > 0 && row?.state === 'waiting'}
					<p class="note">{REQUEST_WORDS.leavesOut(sent, guest)}</p>
				{/if}
			</div>
			{#if mine?.state === 'waiting'}
				<div class="finish">
					<Button tone="quiet" {busy} onclick={onwithdraw}>{REQUEST_WORDS.withdraw}</Button>
				</div>
			{:else if row?.state === 'waiting'}
				<div class="finish">
					{#if sent > 0}
						{#if phoneWidth.yes}
							<label class="again">{@render again()}{REQUEST_WORDS.sendAgain}</label>
						{:else}
							{@render again()}
						{/if}
					{/if}
					<Button tone={phoneWidth.yes ? 'secondary' : 'quiet'} {busy} onclick={ondecline}>
						{REQUEST_WORDS.decline}
					</Button>
					<Button tone="primary" {busy} onclick={() => onapprove?.(sendAgain)}>
						{REQUEST_WORDS.approve}
					</Button>
				</div>
			{:else if row?.session_id && (row.state === 'open' || row.state === 'moving')}
				{@const sessionId = row.session_id}
				<div class="finish">
					<Button onclick={() => onopenswap?.(sessionId)}>{REQUEST_WORDS.openSwap}</Button>
				</div>
			{/if}
		</div>

		{#if total > 1}
			{#key linked}
				<Fold summary={REQUEST_WORDS.each} open={linked}>
					<ul class="files">
						{#each steps.of(files) as file (file.id)}
							<li>
								{@render picture(file)}<span class="file">
									{@render named(file)}{#if guest && !file.shared}{' '}<span class="note">
											{REQUEST_WORDS.unshared(guest)}
										</span>{/if}
									{@render holds(file)}
								</span>
							</li>
						{/each}
					</ul>
					<ShowMore of={steps} noun="files" />
				</Fold>
			{/key}
		{/if}

		{#if guest && sent > 1}
			<Fold summary={REQUEST_WORDS.sentWhich}>
				<SentFiles total={sent} read={(offset) => sentBefore(request.id, offset)} {now} />
			</Fold>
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

	.card.linked {
		border-radius: var(--radius-lg);
		outline: var(--focus-outline);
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
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-2);
	}

	.again {
		display: flex;
		flex-basis: 100%;
		align-items: center;
		gap: var(--space-2);
		min-block-size: var(--touch-target);
	}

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
