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
	/* WHY NOT BITS-UI: there is nothing here for a component library to own. */

	/* NOT ON THE GALLERY: it is drawn inside `HistoryRow`'s specimens, which show every state it has. */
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
	import { followSettingsLink as followSetting } from '$lib/settings-ui/settings-link';

	interface Props {
		pieces: readonly HistoryPiece[];
		what?: string;
		detail?: readonly HistoryDetail[];
		quiet?: boolean;
		own?: Own;
		away?: { label: string; href: string } | null;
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

	const drawn = $derived(
		pieces?.length
			? pieces
			: what
				? [{ text: what, kind: null, id: null, href: null, gone: false, rest: [], lead: '' }]
				: []
	);

	let opened = $state(false);
</script>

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
	<a class="away" href={webHref(away.href)} target="_blank" rel="noopener noreferrer external">
		{away.label}
	</a>
{/if}

<style>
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

	.gone {
		color: var(--sift-ink-3);
	}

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

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.each summary,
		.away {
			margin-block: 0;
			padding-block: calc((var(--touch-target) - 1lh) / 2);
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
