<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ActionBar',
		category: 'surface',
		role: 'the bar that floats over a screen while something is picked, carrying the verbs for the pick',
		basis: 'own',
		states: ['resting', 'with a count', 'with verbs', 'giving way']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import Button from './Button.svelte';
	import Tooltip from './Tooltip.svelte';
	/* WHY NOT BITS-UI: the floating region, not the controls inside it. */
	import type { Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { arrive } from '$lib/shell/motion.svelte';
	import { MOST_SELECTED } from '$lib/grid/grid.svelte';
	import { MOST_UNTICKED } from '$lib/library/kept-selection.svelte';
	import { GLYPHS_ALONE, OFFER_SHORT, giveGlyphsAlone, givesWay } from './bar-room';
	import { phoneWidth } from './phone-width.svelte';
	import { withSize } from '$lib/entity/entity-counts';
	import { standsAtTheFoot } from '$lib/shell/foot-stack';

	interface Props {
		count: number;
		total?: number;
		onselectall?: () => Promise<void>;
		takesAll?: boolean;
		onselecteverything?: () => Promise<void>;
		listing?: boolean;
		onstartagain?: () => Promise<void>;
		noun?: string;
		plural?: string;
		onclear: () => void;
		actions: Snippet;
		overflow?: Snippet;
		size?: number;
		sizing?: boolean;
	}

	let {
		count,
		noun = 'file',
		plural,
		total,
		onselectall,
		takesAll = false,
		onselecteverything,
		listing = false,
		onstartagain,
		onclear,
		actions,
		overflow,
		size,
		sizing = false
	}: Props = $props();

	const many = $derived(plural ?? `${noun}s`);
	const label = $derived(
		listing
			? `Listing ${count.toLocaleString()} ${many}\u2026`
			: `${count.toLocaleString()} ${count === 1 ? noun : many} selected`
	);

	const sized = $derived(withSize(label, count, size).slice(label.length));

	const more = $derived(total !== undefined && onselectall !== undefined && count < total);

	const offer = $derived(
		(total ?? 0) > MOST_SELECTED && !takesAll
			? {
					act: `Select ${MOST_SELECTED.toLocaleString()}`,
					of: `of ${(total ?? 0).toLocaleString()}`
				}
			: { act: 'Select all', of: (total ?? 0).toLocaleString() }
	);

	const everything = $derived(
		more && onselecteverything !== undefined && (total ?? 0) > MOST_SELECTED
			? { act: 'Select all', of: (total ?? 0).toLocaleString() }
			: null
	);

	let step = $state(0);
	giveGlyphsAlone(() => step === GLYPHS_ALONE);
	const fitted = (last: number) => (node: HTMLElement) =>
		givesWay(node, (now) => (step = now), last);

	let picking = $state<(() => Promise<void>) | null>(null);

	async function pick(them: (() => Promise<void>) | undefined): Promise<void> {
		if (picking || !them) return;
		picking = them;
		try {
			await them();
		} finally {
			picking = null;
		}
	}
</script>

{#snippet offered(one: { act: string; of: string }, them: (() => Promise<void>) | undefined)}
	<Tooltip label={step > 1 ? `${one.act} ${one.of}` : ''}>
		<Button tone="ghost" disabled={picking !== null} onclick={() => pick(them)}>
			{#if picking !== null && picking === them}Selecting&hellip;{:else}{one.act}
				<span class="of">{one.of}</span>{/if}
		</Button>
	</Tooltip>
{/snippet}

{#if count > 0}
	<div
		class="bar"
		class:widely={everything !== null || onstartagain !== undefined}
		role="region"
		aria-label="Selection"
		data-gives-way={step}
		transition:arrive={{ y: 16, pace: 'base', spring: true }}
		{@attach standsAtTheFoot('selection')}
		{@attach fitted(phoneWidth.yes ? OFFER_SHORT : GLYPHS_ALONE)}
	>
		<button class="clear" type="button" onclick={onclear} aria-label="Clear selection">
			<Icon name="close" />
		</button>

		<span class="said">
			<span class="count" aria-live="polite">{label}</span>{#if sized}<span
					class="size"
					class:stale={sizing}
				>
					{sized}
				</span>{/if}
		</span>

		{#if more}
			<span class="all">
				{@render offered(offer, onselectall)}
				{#if everything}{@render offered(everything, onselecteverything)}{/if}
			</span>
		{:else if onstartagain}
			<span class="all">
				<span class="full" role="status">
					You can deselect up to {MOST_UNTICKED.toLocaleString()}
					{many}.
				</span>
				<Button tone="ghost" disabled={picking !== null} onclick={() => pick(onstartagain)}>
					Select all again
				</Button>
			</span>
		{/if}

		{#if phoneWidth.yes}
			<div class="line">
				<div class="actions columns">{@render actions()}</div>
				{#if overflow}<span class="more">{@render overflow()}</span>{/if}
			</div>
		{:else}
			<div class="actions">{@render actions()}</div>

			{#if overflow}<span class="more">{@render overflow()}</span>{/if}
		{/if}
	</div>
{/if}

<style>
	.bar {
		position: absolute;
		z-index: var(--z-bar);
		inset-block-end: calc(
			var(--frame-footer, 0px) + var(--space-4) + var(--foot-under-selection, 0px)
		);
		inset-inline-start: 50%;
		translate: -50% 0;
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: max-content;
		max-inline-size: calc(100% - var(--space-8));
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-xl);
		background: var(--sift-surface-3);
		box-shadow: var(--elev-3);
	}

	.bar > *,
	.all > :global(*),
	.more > :global(*) {
		flex: none;
	}

	.said {
		white-space: nowrap;
	}

	.bar:not([data-gives-way='0']) .size {
		display: none;
	}

	.bar:is([data-gives-way='2'], [data-gives-way='3']) .of,
	.bar[data-gives-way='3'] :global(button > .icon + .label) {
		position: absolute;
		inline-size: var(--hairline);
		block-size: var(--hairline);
		overflow: hidden;
		clip-path: inset(50%);
	}

	.bar[data-gives-way='3'] :global(button:has(> .icon + .label)) {
		inline-size: var(--control-height);
		padding-inline: 0;
		justify-content: center;
	}

	.bar[data-gives-way='3'] .said {
		flex: 0 1 auto;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.count {
		font: var(--text-label);
		color: var(--sift-ink);
	}

	.full,
	.size {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.size.stale {
		visibility: hidden;
	}

	.actions {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.actions :global(button),
	.more :global(button.btn) {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		block-size: var(--control-height);
		padding-inline: var(--space-4);
		border: 0;
		border-radius: var(--radius-md);
		background: var(--sift-surface-4);
		color: var(--sift-ink);
		font: var(--text-body);
		font-weight: 500;
		white-space: nowrap;
		cursor: pointer;
		transition: background var(--dur-instant) var(--ease);
	}

	.actions :global(button:hover:not(:disabled)),
	.more :global(button.btn:hover:not(:disabled)) {
		background: var(--sift-surface-2);
	}

	.actions :global(button:disabled) {
		color: var(--sift-ink-3);
		cursor: default;
	}

	.actions :global(button:focus-visible) {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.actions :global(button.destructive) {
		background: var(--destructive);
		color: var(--destructive-foreground);
	}

	.clear {
		display: grid;
		place-items: center;
		inline-size: var(--control-height);
		block-size: var(--control-height);
		border: 0;
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--sift-ink-2);
		cursor: pointer;
	}

	.clear:hover {
		background: var(--sift-surface-4);
		color: var(--sift-ink);
	}

	.clear:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.all,
	.more {
		display: contents;
	}

	.bar.widely[data-gives-way='3'] {
		flex-wrap: wrap;
	}

	.bar.widely[data-gives-way='3'] .all {
		display: flex;
		order: 1;
		justify-content: center;
		inline-size: 100%;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.bar {
			inset-inline: var(--space-2);
			inset-block-end: calc(
				var(--frame-footer, 0px) + var(--space-2) + var(--foot-under-selection, 0px)
			);
			translate: none;
			display: grid;
			grid-template-columns: auto minmax(0, 1fr) auto;
			grid-template-areas:
				'clear count all'
				'verbs verbs verbs';
			gap: var(--space-1) var(--space-2);
			inline-size: auto;
			max-inline-size: none;
			padding: var(--space-1) var(--space-2) var(--space-2);
		}

		.bar.widely {
			grid-template-areas:
				'clear count count'
				'all all all'
				'verbs verbs verbs';
		}

		.widely .all {
			justify-content: space-between;
			min-inline-size: 0;
		}

		.widely .full {
			flex: 1 1 0;
			white-space: normal;
		}

		.clear {
			grid-area: clear;
			inline-size: var(--touch-target);
			block-size: var(--touch-target);
		}

		.said {
			grid-area: count;
			overflow: hidden;
			text-overflow: ellipsis;
		}

		.all {
			display: flex;
			grid-area: all;
			align-items: center;
		}

		.line {
			grid-area: verbs;
			display: grid;
			grid-auto-flow: column;
			grid-auto-columns: minmax(0, 1fr);
			gap: var(--space-2);
		}

		.line > .columns {
			display: contents;
		}

		.columns > :global(*),
		.line > .more {
			display: flex;
			min-inline-size: 0;
		}

		.columns :global(button),
		.more :global(button) {
			display: flex;
			flex: 1 1 0;
			flex-direction: column;
			align-items: center;
			justify-content: center;
			gap: var(--space-1);
			min-inline-size: 0;
			block-size: auto;
			min-block-size: calc(var(--touch-target) + var(--space-2));
			padding: var(--space-1);
			border: 0;
			border-radius: var(--radius-md);
			background: var(--sift-surface-4);
			color: var(--sift-ink);
			font: var(--text-label);
			text-align: center;
			white-space: normal;
			overflow-wrap: anywhere;
			cursor: pointer;
		}

		.more :global(button:focus-visible) {
			outline: none;
			box-shadow: var(--focus-ring);
		}
	}
</style>
