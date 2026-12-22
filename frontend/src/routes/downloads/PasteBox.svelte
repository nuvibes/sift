<script lang="ts">
	/* Where a download starts: one box, one button, and the line saying which way it goes out. */
	import { onMount, tick } from 'svelte';
	import { Button, Chip, ChipRow, Field, Note, ShowMore, TextArea } from '$lib/components/common';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { Destinations, FOLDERS_UNREAD } from '$lib/library/destinations.svelte';
	import { counted, filesSaid } from '$lib/entity/entity-counts';
	import type { components } from '$lib/api/schema';
	import { lines, type BulkPreview, type RepeatedLink } from './queue.svelte';
	import DownloadChoices from './DownloadChoices.svelte';
	import { momentary } from '$lib/tips/greyed';

	type SupportedSite = components['schemas']['SupportedSite'];

	interface Props {
		/** What is in the box. Bound, because the page empties it when a paste is accepted. */
		value: string;
		busy: boolean;
		/** The refusal to show under the box, from the queue. */
		error: string | undefined;
		/** The links the last paste held more than once, each with the download it became. */
		repeated?: readonly RepeatedLink[];
		/** Every site Sift has a record for, for the pills. Empty until the read lands. */
		sites: readonly SupportedSite[];
		/** What a playlist or channel address turned out to hold, once asked. Null until then. */
		found: BulkPreview | null;
		/** Drawn for a window too narrow to keep the box and its button on one line. See `narrow`. */
		narrow: boolean;
		onsubmit: () => void;
		/** Go ahead with everything behind the address. */
		onall: () => void;
		/** Queue the one link that was pasted, and nothing else behind it. */
		onjustone: () => void;
		/** Where the next download goes: '' for the default folder, else a folder id. */
		dest?: string;
		/** A paste had nowhere to go: the page opens its Options, where Download folder is. */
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

	/* The button counts what it will do. "Download" over three links says nothing about the
	   third one, and the count is the only warning somebody gets that a stray line came along
	   with the paste. */
	const label = $derived(
		pasted.length > 1 ? `Download ${counted(pasted.length)} links` : 'Download'
	);

	/** The site a pasted address belongs to, by host, or nothing where Sift has no record. */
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

	/** One pill per site the paste mentions, in the order they first appear. */
	const recognised = $derived.by(() => {
		const seen = new Map<string, string>();
		for (const line of pasted) {
			const site = siteOf(line);
			if (site && !seen.has(site.key)) seen.set(site.key, site.name);
		}
		return [...seen].map(([key, name]) => ({ key, name }));
	});

	/* The box itself, so the page can put the cursor in it. */
	let form: HTMLFormElement | undefined = $state();

	export function focus(): void {
		form?.querySelector('textarea')?.focus();
	}

	/* Where a download may go and which folder applies when none is chosen: the same module the
	   Download folder rows under Options read, so the two cannot disagree about whether a folder is set. */
	const where = new Destinations();
	onMount(() => void where.load());

	/** Whether any pasted line is from a Site Sift does not recognize: that one follows the
	 *  default alone, since no Site's own folder can speak for it. */
	const unrecognized = $derived(pasted.some((line) => siteOf(line) === undefined));

	/* Shut again for the next paste's repeats. */
	let openedFor = $state.raw<readonly RepeatedLink[] | null>(null);
	const repeatsOpen = $derived(openedFor === repeated);
	const repeats = $derived.by(() => {
		const held = repeated;
		return new FirstFew(() => held.length);
	});

	/** The question, once a paste had nowhere to go. Cleared the moment a folder is chosen. */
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
			// No folder to offer at all, so there is no chooser to send somebody to.
			asking = 'Sift has no folder to save a download in yet. Add a folder to your library first.';
			return;
		}
		asking = 'No download folder is set. Choose a folder in Options > Download folder.';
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
				<!--
					A textarea rather than an input, so it takes a list as well as one link: it starts
					one control row tall, beside its button, and grows with what is pasted (see the
					style below).
				-->
				<TextArea
					{id}
					rows={1}
					class="link"
					{invalid}
					bind:value
					{describedBy}
					placeholder={'https://\u2026'}
				/>
				<!-- The box's width as well as its height where the two stack (`full`): the button
				     under a box is the width of the thing it acts on. -->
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
	<!-- In a box of its own for the room above it: the row itself carries no margin. -->
	<div class="pasted-sites">
		<ChipRow gap="tight" label="Sites this paste is from">
			{#each recognised as site (site.key)}
				<li><Chip size="sm" tone="quiet">{site.name}</Chip></li>
			{/each}
		</ChipRow>
	</div>
{/if}

{#if found}
	<!-- Taking a creator's whole channel is a decision, so the number comes first and nothing is
	     queued until it has been seen. Asking the site fetches no media. -->
	<div class="found" role="status">
		<p class="count">
			{filesSaid(found.count)} on {found.site}.
			<!-- The cap is the SERVER's, sent with the answer: a number written here would be a
			     second copy of a limit the server enforces, and the day one of them moved the
			     screen would go on promising the old one. -->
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
	<!-- The Sites the pills name are the Sites the connection line speaks for: one reading of the
	     paste, so the pill and the line cannot name different Sites. -->
	<DownloadChoices pastedSites={recognised} />
</div>

<style>
	/* The whole width of the region it heads. No cap: a cap makes it cramped. */
	.row {
		display: flex;
		/* The button the box's height, whatever height the box has: the row stretches it. */
		align-items: stretch;
		gap: var(--space-2);
	}

	/* Under the box rather than beside it, on a window that cannot hold both. */
	.row.narrow {
		flex-direction: column;
		align-items: stretch;
	}

	/* How the paste box shares the row with the button beside it, and nothing else. */
	.row :global(.link) {
		flex: 1;
	}

	/* ONE HEIGHT FOR THE BOX AND ITS BUTTON: the control height, the token every field and press
	 * in a row is built from (a finger's height on a phone, where app.css raises it). */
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

	/* The Sites the paste names stand clear of the box they read, as a field's help does. */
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

	/* Where the settings sit under the box: the room between them and it, and the room before
	   the queue. */
	.choices {
		margin-block: var(--space-3) var(--space-5);
	}
</style>
