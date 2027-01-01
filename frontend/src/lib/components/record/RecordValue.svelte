<script lang="ts">
	import { webHref } from '$lib/shell/web-href';
	import Chip from '$lib/components/common/Chip.svelte';
	import ChipRow from '$lib/components/common/ChipRow.svelte';
	import { entityPicture } from '$lib/components/EntityPreview.svelte';
	import { linkMarks } from '$lib/entity/entity-picture';
	import { SvelteSet } from 'svelte/reactivity';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Copyable from './Copyable.svelte';
	import { constantSaid } from '$lib/entity/constant-word';
	import { countryName } from '$lib/people/countries';
	import * as facts from '$lib/library/facts';
	import { height } from '$lib/shell/measure';
	import { calendarDay, exactly, onRecord } from '$lib/shell/when';
	import { appearance } from '$lib/theme/appearance.svelte';
	import type { FieldKind, RecordLink } from '$lib/entity/records.svelte';

	interface Props {
		kind: FieldKind;
		value: unknown;
		link?: RecordLink | null;
		copyable?: boolean;
	}

	let { kind, value, link = null, copyable = false }: Props = $props();

	const NOTHING = '—';

	const unmarked = new SvelteSet<string>();

	function plainly(what: unknown): string {
		if (what === null || what === undefined) return NOTHING;
		if (Array.isArray(what)) {
			const each = what.map((one) => plainly(one)).filter((one) => one !== NOTHING);
			return each.length > 0 ? each.join(', ') : NOTHING;
		}
		if (typeof what === 'object') {
			const held = what as Record<string, unknown>;
			for (const key of ['name', 'title', 'id']) {
				if (typeof held[key] === 'string') return held[key] as string;
			}
			const inner = Object.values(held).find((one) => one !== null && typeof one === 'object');
			return inner !== undefined ? plainly(inner) : JSON.stringify(what);
		}
		return String(what);
	}

	function seconds(held: unknown): number | null {
		if (typeof held === 'number') return held;
		const parsed = Date.parse(String(held));
		return Number.isNaN(parsed) ? null : parsed / 1000;
	}

	function drawn(written: string | null): string {
		if (written !== null) return written;
		return typeof value === 'number' ? NOTHING : String(value);
	}

	const list = $derived(Array.isArray(value) ? value : []);

	const empty = $derived(
		value === null ||
			value === undefined ||
			value === '' ||
			(Array.isArray(value) && value.length === 0)
	);

	const text = $derived.by(() => {
		if (empty) return NOTHING;
		switch (kind) {
			case 'bytes':
				return drawn(facts.size(value as number));
			case 'duration':
				return drawn(facts.length(value as number));
			case 'date':
				return calendarDay(String(value));
			case 'timestamp': {
				const at = seconds(value);
				return at === null ? String(value) : onRecord(at);
			}
			case 'rate':
				return drawn(facts.rate(value as number));
			case 'dimensions':
				return Array.isArray(value)
					? (facts.dimensions(value[0] as number, value[1] as number) ?? NOTHING)
					: String(value);
			case 'codec':
				return facts.codec(String(value)) ?? String(value);
			case 'depth':
				return drawn(facts.depth(value as number));
			default:
				return wordedText();
		}
	});

	function wordedText(): string {
		switch (kind) {
			case 'word':
				return constantSaid(value);
			case 'country':
				return countryName(value);
			case 'length':
				return typeof value === 'number' ? height(value, appearance.units) : String(value);
			case 'year':
				return String(value);
			case 'flag':
				return value === false || value === 0 || value === '0' ? 'No' : 'Yes';
			default:
				return String(value);
		}
	}
</script>

{#if empty}
	<span class="unset">{NOTHING}</span>
{:else if link}
	<Chip tone="quiet" href={link.href} picture={entityPicture(link.kind, link.id, text)}>
		{text}
	</Chip>
{:else if kind === 'names'}
	<ChipRow label="Values">
		<!-- quirk: A stash-box's list may repeat a string, and Svelte throws on a repeated each key -->
		{#each list as one, at (`${at}:${String(one)}`)}<li><Chip>{String(one)}</Chip></li>{/each}
	</ChipRow>
{:else if kind === 'tags'}
	<ChipRow label="Tags">
		{#each list as one, at (`${at}:${String((one as { id?: string }).id ?? one)}`)}
			<li>
				<Chip href="/tags/{(one as { id: string }).id}">{(one as { name: string }).name}</Chip>
			</li>
		{/each}
	</ChipRow>
{:else if kind === 'links'}
	<ul class="links">
		{#each list as one, at (`${at}:${String((one as { id?: string; url?: string }).id ?? one)}`)}
			{@const url = String((one as { url?: string }).url ?? one)}
			{@const site = (one as { site_name?: string | null }).site_name ?? null}
			{@const mark = linkMarks(url, site).find((address) => !unmarked.has(address))}
			<li>
				<a href={webHref(url)} target="_blank" rel="noopener noreferrer external">
					{#if mark}<img
							class="mark"
							src={mark}
							alt=""
							loading="lazy"
							decoding="async"
							onerror={() => unmarked.add(mark)}
						/>{/if}{site ?? url.replace(/^https?:\/\//, '')}
				</a>
			</li>
		{/each}
	</ul>
{:else if kind === 'link'}
	<Tooltip label={String(value)} placement="top" shrinks>
		<span class="one-link" aria-label={String(value)}>
			<a href={webHref(String(value))} target="_blank" rel="noopener noreferrer external">
				{String(value).replace(/^https?:\/\//, '')}
			</a>
		</span>
	</Tooltip>
{:else if kind === 'sources'}
	<ul class="sources">
		{#each list as one, at (`${at}:${String((one as { box_id?: string }).box_id ?? one)}`)}
			{@const held = one as {
				box_name?: string;
				fetched_at?: number;
				record?: { extra?: Record<string, unknown> };
			}}
			{@const said = Object.entries(held.record?.extra ?? {})}
			<li>
				<span class="where">{held.box_name ?? 'A stash-box'}</span>
				{#if held.fetched_at}
					<Tooltip label={exactly(held.fetched_at)}>
						<span class="when">asked {onRecord(held.fetched_at, { inline: true })}</span>
					</Tooltip>
				{/if}
				{#if said.length > 0}
					<dl class="said">
						{#each said as [key, what] (key)}
							<div>
								<dt>{key}</dt>
								<dd>{plainly(what)}</dd>
							</div>
						{/each}
					</dl>
				{/if}
			</li>
		{/each}
	</ul>
{:else if kind === 'paragraph'}
	<p class="paragraph">{@render words(text)}</p>
{:else if kind === 'filename' || kind === 'path' || kind === 'word' || kind === 'codec'}
	<span class="exact">{@render words(text)}</span>
{:else if kind === 'timestamp' && seconds(value) !== null && !copyable}
	<Tooltip label={exactly(seconds(value) ?? 0)}>
		<span class="plain">{text}</span>
	</Tooltip>
{:else}
	<span class="plain">{@render words(text)}</span>
{/if}

{#snippet words(said: string)}
	{#if copyable}<Copyable text={said} />{:else}{said}{/if}
{/snippet}

<style>
	.unset,
	.plain,
	.paragraph,
	.exact {
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.unset {
		color: var(--sift-ink-3);
	}

	.paragraph {
		margin: 0;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}

	.exact {
		font: var(--text-data);
		overflow-wrap: anywhere;
	}

	.links {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.links a {
		overflow-wrap: anywhere;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.links {
			gap: 0;
		}

		.links a,
		.one-link {
			display: block;
			padding-block: calc((var(--touch-target) - 1lh) / 2);
		}

		.one-link {
			margin-block: calc((1lh - var(--touch-target)) / 2);
		}

		.one-link a {
			display: block;
			overflow: hidden;
			text-overflow: ellipsis;
			margin-block: calc((1lh - var(--touch-target)) / 2);
			padding-block: calc((var(--touch-target) - 1lh) / 2);
		}
	}

	.links .mark {
		display: inline-block;
		inline-size: 1lh;
		block-size: 1lh;
		margin-inline-end: var(--space-1);
		vertical-align: top;
		object-fit: contain;
	}

	.sources {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.said {
		margin: var(--space-1) 0 0;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr));
		gap: var(--space-1) var(--space-4);
	}

	.said dt {
		font: var(--text-micro);
		color: var(--sift-ink-3);
	}

	.said dd {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		overflow-wrap: anywhere;
	}

	.sources li {
		display: flex;
		align-items: baseline;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.where {
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.when {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.one-link {
		display: block;
		min-inline-size: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
</style>
