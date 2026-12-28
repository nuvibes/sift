<script lang="ts" module>
	import { webHref } from '$lib/shell/web-href';
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'HistorySentence',
		category: 'composition',
		role: 'one History line in the pieces the server sent, with a way to each thing named, and what the line opens to',
		basis: 'composes:AssetLink,Button,Chip',
		states: [
			'plain words',
			'names something',
			'a thing that has gone',
			'folded list',
			'show each',
			'show which failed',
			'a way out'
		]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing here for a component library to own. It is runs of text,
	   links, one Button that opens the rest of a list, and the site's own `<details>`. */

	/*
	 * ONE HISTORY LINE, DRAWN FROM ITS PIECES: the same on every screen that says what happened.
	 *
	 * NOT ON THE GALLERY: it is drawn inside `HistoryRow`'s specimens, which show every state it has.
	 *
	 * The server builds every History line as pieces: plain words, and words that stand for a thing,
	 * each placed where it sits (`kernel/access/sentences.py`). A file's thread, a person's, a tag's,
	 * a Site's, a Collection's and a Photo Set's, and the Settings feed (its Decisions too) all hand the
	 * same pieces over, and this draws them. It builds NOTHING: no word table, no search for a name
	 * inside a sentence: that search would link every "d" in "Added to d".
	 *
	 * A FILE is drawn by `AssetLink` and every other thing by a plain anchor: `/asset/{id}` run as a
	 * route tears down the screen a history is drawn inside. A thing that has GONE is struck through
	 * and goes nowhere. A FOLD ("and 14 more") opens the rest of its list in place; the rest is more
	 * of the same list, so it is not put under "Show each".
	 *
	 * "Show each" is what a line STANDS FOR and does not name: the seventeen people one stash-box
	 * named in a press, in groups, each headed by the words the line counted it in, each thing the
	 * chip the file's own band draws, with its cover. A run's failures open the same way, a group per
	 * reason, and are called "Show which".
	 */
	import AssetLink from './AssetLink.svelte';
	import Button from './Button.svelte';
	import Chip from './Chip.svelte';
	import ShowMore from './ShowMore.svelte';
	import { FirstFew, FirstFewEach } from './show-more.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import {
		entityKindOf,
		FAILED_KIND,
		hrefOf,
		hrefOfPiece,
		markOfLinkKind,
		type HistoryDetail,
		type HistoryLink,
		type HistoryPiece,
		type Own
	} from './history';
	import { linkPicture } from '$lib/entity/entity-picture';
	/* A line naming a setting ("You changed Log detail") links to its row, and the link opens the
	   settings panel the way every settings link in the app does (`SettingLink`) rather than as a
	   page load (`followSettingsLink`). */
	import { followSettingsLink as followSetting } from '$lib/settings-ui/settings-link';

	interface Props {
		pieces: readonly HistoryPiece[];
		/**
		 * The line as plain words, drawn only where there are no pieces: a reply from a build that
		 * sent the sentence and not its pieces. Nothing is linked then, which is the honest drawing:
		 * there is no way here to know where a name sits without searching for it.
		 */
		what?: string;
		/** What the line stands for and does not name, in groups. Absent or empty: no "Show each". */
		detail?: readonly HistoryDetail[];
		/** A line that no longer stands takes its links down with it. */
		quiet?: boolean;
		/** The thing whose page this is drawn on: its name is said and is not a link. */
		own?: Own;
		/**
		 * Where what the line is about lives OUTSIDE Sift: "Open on PMVStash" and the stash-box's
		 * own page for the scene it matched. Opened in a new tab, beside "Show each".
		 */
		away?: { label: string; href: string } | null;
		/**
		 * A press on many files recorded as one act: how many of its files there are, and how to read
		 * the next page of them from where the list has got to. The first page is the files group of
		 * `detail`; the rest is asked for a page at a time under "Show each". Absent on other lines.
		 * `of` is the press itself: pages read for one are never drawn under another.
		 */
		files?: {
			of: string;
			total: number;
			more: (offset: number) => Promise<readonly HistoryLink[]>;
		} | null;
	}

	let {
		pieces,
		what = '',
		detail = [],
		quiet = false,
		own,
		away = null,
		files = null
	}: Props = $props();

	/* The files read past the first page, in order, and the presses with a page on its way. */
	let pages = $state<{ of: string; links: HistoryLink[] } | null>(null);
	const reading = new Set<string>();
	const fetched = $derived(files && pages?.of === files.of ? pages.links : []);
	const listed = $derived(
		(detail.find((group) => group.kind === 'asset')?.entries.length ?? 0) + fetched.length
	);

	async function readMore(): Promise<void> {
		if (!files || reading.has(files.of)) return;
		const { of } = files;
		reading.add(of);
		try {
			const page = await files.more(listed);
			if (files?.of === of) pages = { of, links: [...fetched, ...page] };
		} finally {
			reading.delete(of);
		}
	}

	/* Each group a first few at a time; the files' next page is read when a step reaches past it. */
	const press = $derived(files?.of);
	const fileSteps = $derived.by(() => {
		void press;
		return new FirstFew(() => (files ? files.total : listed), {
			held: () => listed,
			fetch: readMore
		});
	});
	const groupSteps = new FirstFewEach();
	const opens = $derived(
		detail.every((group) => group.kind === FAILED_KIND) ? 'Show which' : 'Show each'
	);

	/* The pieces, or the plain words where a reply sent none. */
	const drawn = $derived(
		pieces?.length
			? pieces
			: what
				? [{ text: what, kind: null, id: null, href: null, gone: false, rest: [], lead: '' }]
				: []
	);

	/* Whether the folded rest of the list has been opened. Forgotten with the line. */
	let opened = $state(false);
</script>

<!-- A thing inside a "Show each" group, as the chip the file dialog's band draws it as. Its
     picture is asked for only where the link says there is one; a thing that has gone shows its
     letter. -->
{#snippet entry(one: HistoryLink)}
	{@const href = hrefOf(one)}
	{@const kind = entityKindOf(one.kind)}
	{@const picture = kind
		? linkPicture(kind, one.id, one.name, one.gone ? { pictured: false } : one)
		: undefined}
	{#if one.kind === 'asset' && href && !one.gone}
		<Chip tone="quiet" {picture}><AssetLink id={one.id}>{one.name}</AssetLink></Chip>
	{:else if href && !one.gone}
		<Chip tone="quiet" {href} {picture}>{one.name}</Chip>
	{:else}
		<Chip tone="quiet" {picture}>{one.name}</Chip>
	{/if}
{/snippet}

<!-- The runs of a line, and the rest of a folded list by the same rule. On one line on purpose: a
     line break between the runs would be a space in the words. -->
{#snippet runs(list: readonly HistoryPiece[])}{#each list as piece, index (index)}{@const href =
			quiet ? null : hrefOfPiece(piece, own)}{#if piece.rest.length > 0}{#if opened}{@render runs(
					piece.rest
				)}{:else}{piece.lead}<Button
					tone="link"
					aria-expanded="false"
					onclick={() => (opened = true)}
				>
					{piece.text}
				</Button>{/if}{:else if piece.kind !== null && piece.gone}<s class="gone">
				{piece.text}
			</s>{:else if piece.kind === 'asset' && href}<AssetLink id={piece.id ?? ''}>
				{piece.text}
			</AssetLink>{:else if href}<a
				class="named word-link"
				{href}
				onclick={(event) => followSetting(event, href)}
			>
				<span>{piece.text}</span>
			</a>{:else}{piece.text}{/if}{/each}{/snippet}

<!-- The blocks after the line are joined to it with no space between, so a line drawn inside a
     sentence ("Added by Northlight.") takes no space before the words that follow it. -->
<span class="line" class:quiet>{@render runs(drawn)}</span>{#if detail.length > 0}
	<details class="each">
		<summary>{opens}</summary>
		{#each detail as group, index (index)}
			{@const mark = markOfLinkKind(group.kind)}
			{@const steps =
				group.kind === 'asset'
					? fileSteps
					: groupSteps.of(String(index), () => group.entries.length)}
			{@const rows = group.kind === 'asset' ? [...group.entries, ...fetched] : group.entries}
			<div class="group">
				<p class="heading">
					{#if mark}
						<span class="kind"><Icon name={mark} size={16} /></span>
					{/if}
					{group.words}
				</p>
				{#if rows.length > 0}
					<ul aria-label={group.words}>
						{#each rows.slice(0, steps.shown) as one, at (at)}
							<li>{@render entry(one)}</li>
						{/each}
					</ul>
				{/if}
				{#key group.kind === 'asset' && press}<ShowMore of={steps} />{/key}
			</div>
		{/each}
	</details>
{/if}{#if away && !quiet}{' '}
	<!-- Somebody else's page, so a new tab: `noopener` so it cannot reach back into this one,
	     `noreferrer` so the address of this library is not handed to the box. -->
	<a class="away" href={webHref(away.href)} target="_blank" rel="noopener noreferrer external">
		{away.label}
	</a>
{/if}

<style>
	/* A name in a line, drawn as the way to the thing it names: the accent's TEXT colour at rest,
	   underlined under the pointer and the keyboard. */
	.named {
		color: var(--sift-accent-text);
		text-decoration: none;
		text-underline-offset: 2px;
		border-radius: var(--radius-sm);
		transition: color var(--dur-instant) var(--ease);
	}

	.named:hover,
	.named:focus-visible {
		text-decoration: underline;
	}

	/* A thing that has gone: struck through by the element, quiet ink, never a link. */
	.gone {
		color: var(--sift-ink-3);
	}

	/* A line that was undone takes its links down with it. */
	.line.quiet .named {
		color: inherit;
	}

	.each {
		display: block;
		margin-block-start: var(--space-1);
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.each summary {
		cursor: pointer;
		border-radius: var(--radius-sm);
		color: var(--sift-ink-2);
		text-decoration: underline;
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		transition:
			color var(--dur-instant) var(--ease),
			text-decoration-color var(--dur-instant) var(--ease);
	}

	.each summary:hover {
		color: var(--hover-ink);
		text-decoration-color: currentColor;
	}

	/* The way out, in the quiet label face "Show each" wears: a second thing the line opens to. */
	.away {
		display: inline-block;
		margin-block-start: var(--space-1);
		border-radius: var(--radius-sm);
		font: var(--text-label);
		color: var(--sift-ink-2);
		text-decoration: underline;
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		transition:
			color var(--dur-instant) var(--ease),
			text-decoration-color var(--dur-instant) var(--ease);
	}

	.away:hover,
	.away:focus-visible {
		color: var(--hover-ink);
		text-decoration-color: currentColor;
	}

	/* A finger's reach on a phone. The two under the line stand close together, so each takes the
	   height itself; the fold's words in the line stand over the rings of the links beside it. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.each summary,
		.away {
			margin-block: 0;
			padding-block: calc((var(--touch-target) - 1lh) / 2);
		}

		.line :global(.link > .label) {
			position: relative;
			z-index: 1;
		}
	}

	.group {
		margin-block-start: var(--space-2);
	}

	.group + .group {
		margin-block-start: var(--space-3);
	}

	.heading {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		margin: 0;
		color: var(--sift-ink-3);
	}

	.kind {
		display: flex;
		align-items: center;
	}

	.each ul {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1);
		margin: var(--space-1) 0 0;
		padding: 0;
		list-style: none;
	}
</style>
