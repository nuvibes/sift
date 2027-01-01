<script lang="ts">
	import { onMount, tick } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import ChipRow from '$lib/components/common/ChipRow.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import TextArea from '$lib/components/common/TextArea.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { Destinations, FOLDERS_UNREAD } from '$lib/library/destinations.svelte';
	import { counted, filesSaid } from '$lib/entity/entity-counts';
	import type { components } from '$lib/api/schema';
	import { lines, type BulkPreview, type RepeatedLink } from './queue.svelte';
	import DownloadChoices from './DownloadChoices.svelte';
	import { momentary } from '$lib/tips/greyed';

	type SupportedSite = components['schemas']['SupportedSite'];

	interface Props {
		value: string;
		busy: boolean;
		error: string | undefined;
		repeated?: readonly RepeatedLink[];
		sites: readonly SupportedSite[];
		found: BulkPreview | null;
		narrow: boolean;
		onsubmit: () => void;
		onall: () => void;
		onjustone: () => void;
		dest?: string;
		onask?: () => void;
	}

	let {
		value = $bindable(),
		busy,
		error,
		repeated = [],
		sites,
		found,
		narrow,
		onsubmit,
		onall,
		onjustone,
		dest = '',
		onask
	}: Props = $props();

	const pasted = $derived(lines(value));

	const label = $derived(
		pasted.length > 1 ? `Download ${counted(pasted.length)} links` : 'Download'
	);

	function siteOf(address: string): SupportedSite | undefined {
		let host: string;
		try {
			host = new URL(address).hostname.replace(/^www\./, '').toLowerCase();
		} catch {
			return undefined;
		}
		return sites.find((site) =>
			site.hosts.some((known) => host === known || host.endsWith(`.${known}`))
		);
	}

	const recognised = $derived.by(() => {
		const seen = new Map<string, string>();
		for (const line of pasted) {
			const site = siteOf(line);
			if (site && !seen.has(site.key)) seen.set(site.key, site.name);
		}
		return [...seen].map(([key, name]) => ({ key, name }));
	});

	let form: HTMLFormElement | undefined = $state();

	export function focus(): void {
		form?.querySelector('textarea')?.focus();
	}

	const where = new Destinations();
	onMount(() => void where.load());

	const unrecognized = $derived(pasted.some((line) => siteOf(line) === undefined));

	let openedFor = $state.raw<readonly RepeatedLink[] | null>(null);
	const repeatsOpen = $derived(openedFor === repeated);
	const repeats = $derived.by(() => {
		const held = repeated;
		return new FirstFew(() => held.length);
	});

	let asking = $state<string | undefined>(undefined);
	$effect(() => {
		if (dest !== '') asking = undefined;
	});

	async function send(): Promise<void> {
		const keys = recognised.map((one) => one.key);
		if (pasted.length === 0 || !where.hasNowhereFor(dest, keys, unrecognized)) {
			asking = undefined;
			onsubmit();
			return;
		}
		if (where.foldersRead === 'failed') {
			asking = FOLDERS_UNREAD;
			void where.load();
			return;
		}
		if (where.foldersRead === 'read' && where.folders.length === 0) {
			asking = 'You need a library folder before you can download. Add one first.';
			return;
		}
		asking = "You haven't chosen a download folder. Choose one in Options > Download folder.";
		await tick();
		onask?.();
	}
</script>

<form
	bind:this={form}
	onsubmit={(event) => {
		event.preventDefault();
		void send();
	}}
>
	<Field label="Paste a link" error={error ?? asking}>
		{#snippet control({ id, describedBy, invalid })}
			<div class="row" class:narrow>
				<TextArea
					{id}
					rows={1}
					class="link"
					{invalid}
					bind:value
					{describedBy}
					placeholder={'https://\u2026'}
				/>
				<Button
					type="submit"
					tone="primary"
					icon="download"
					class="send"
					full={narrow}
					disabled={momentary(busy)}
				>
					{label}
				</Button>
			</div>
		{/snippet}
	</Field>
</form>

{#snippet repeat(one: RepeatedLink)}
	{#if one.download_id}
		<a class="repeat" href="/downloads?row={encodeURIComponent(one.download_id)}">{one.url}</a>
	{:else}
		<span class="repeat">{one.url}</span>
	{/if}
{/snippet}

{#if repeated.length > 0}
	<div class="repeats" role="status">
		<Note>
			{#if repeated.length === 1}
				{@render repeat(repeated[0])} was already in the list.
			{:else}
				{counted(repeated.length)} links were already in the list.
				<Button
					tone="link"
					aria-expanded={repeatsOpen}
					onclick={() => (openedFor = repeatsOpen ? null : repeated)}
				>
					Show which
				</Button>
			{/if}
		</Note>
		{#if repeated.length > 1 && repeatsOpen}
			<ul aria-label="The links that were already in the list">
				{#each repeats.of(repeated) as one, at (at)}
					<li>{@render repeat(one)}</li>
				{/each}
			</ul>
			<ShowMore of={repeats} noun="links" />
		{/if}
	</div>
{/if}

{#if recognised.length > 0}
	<div class="pasted-sites">
		<ChipRow gap="tight" label="Sites this paste is from">
			{#each recognised as site (site.key)}
				<li><Chip size="sm" tone="quiet">{site.name}</Chip></li>
			{/each}
		</ChipRow>
	</div>
{/if}

{#if found}
	<div class="found" role="status">
		<p class="count">
			{filesSaid(found.count)} on {found.site}.
			{#if found.truncated}Up to {found.limit} at a time.{/if}
		</p>
		<div class="answers">
			<Button tone="primary" icon="download" disabled={momentary(busy)} onclick={onall}>
				Download all
			</Button>
			<Button icon="download" disabled={momentary(busy)} onclick={onjustone}>
				Download only this link
			</Button>
		</div>
	</div>
{/if}

<div class="choices">
	<DownloadChoices pastedSites={recognised} />
</div>

<style>
	.row {
		display: flex;
		align-items: stretch;
		gap: var(--space-2);
	}

	.row.narrow {
		flex-direction: column;
		align-items: stretch;
	}

	.row :global(.link) {
		flex: 1;
	}

	.row :global(.link),
	.row :global(.send) {
		min-block-size: var(--control-height);
	}

	.row :global(.link) {
		block-size: var(--control-height);
		max-block-size: calc(var(--control-height) * 4);
		resize: none;
	}

	@supports (field-sizing: content) {
		.row :global(.link) {
			block-size: auto;
			field-sizing: content;
		}
	}

	.row :global(.send) {
		block-size: auto;
	}

	.pasted-sites {
		margin-block-start: var(--space-2);
	}

	.repeats {
		margin-block-start: var(--space-2);
	}

	.repeats ul {
		display: grid;
		gap: var(--space-2);
		margin: var(--space-2) 0;
		padding: 0;
		list-style: none;
		font: var(--text-body-sm);
	}

	.repeat {
		overflow-wrap: anywhere;
	}

	.found {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-3);
		margin-block-start: var(--space-3);
	}

	.count {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.answers {
		display: flex;
		gap: var(--space-2);
		margin-inline-start: auto;
	}

	.choices {
		margin-block: var(--space-3) var(--space-5);
	}
</style>
