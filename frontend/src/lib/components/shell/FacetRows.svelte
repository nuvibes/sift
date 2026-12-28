<script lang="ts">
	/* NOT ON THE GALLERY: the phone's drawing of the one filter panel, which owns what it shows; the
	   rows, boxes and presses in it are the gallery's own. */

	/*
	 * The filters on a phone: a row for each saying what is chosen, and one filter's values in place
	 * of the rows when its row is pressed.
	 */
	import { tick, type Snippet } from 'svelte';
	import { Button, Pressable, SectionHeading } from '$lib/components/common';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';
	import { counted } from '$lib/entity/entity-counts';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { answerEscape } from '$lib/shell/layers';

	/** One filter's row: its name, its mark, and each value chosen in it. */
	interface FacetLine {
		key: string;
		label: string;
		icon?: IconName;
		chosen: { value: string; text: string; refused: boolean }[];
	}

	interface Props {
		rows: readonly FacetLine[];
		/** Which filters stand first, and the press that says so. */
		pins: { pinned: (key: string) => boolean; toggle: (key: string) => void };
		/** Filters this wall does not offer, each with why. */
		greyed: readonly { type: string; label: string; icon: IconName; why: string }[];
		/** The filter whose values are drawn, `SAVED` for the saved filters, or null for the rows. */
		opened: string | null;
		/** How many saved filters this wall has. */
		saved: number;
		/** A saved filter is being edited, so it is drawn under the rows that edit it. */
		editing: boolean;
		values: Snippet<[string]>;
		foot?: Snippet;
	}

	let { rows, pins, greyed, opened = $bindable(), saved, editing, values, foot }: Props = $props();

	const SAVED = 'saved';

	const heading = $derived(
		opened === SAVED ? 'Saved filters' : (rows.find((one) => one.key === opened)?.label ?? '')
	);

	let box = $state<HTMLElement | null>(null);
	let left = { at: 0, key: '' };

	const scroller = () => box?.closest<HTMLElement>('[data-scroll-area-viewport]') ?? null;

	async function open(key: string): Promise<void> {
		left = { at: scroller()?.scrollTop ?? 0, key };
		opened = key;
		await tick();
		scroller()?.scrollTo?.({ top: 0 });
		box?.querySelector<HTMLElement>('.back button')?.focus({ preventScroll: true });
	}

	/** Back to the rows, where they were left. */
	async function back(): Promise<void> {
		opened = null;
		await tick();
		scroller()?.scrollTo?.({ top: left.at });
		const rows = [...(box?.querySelectorAll<HTMLElement>('.facet-row') ?? [])];
		rows.find((one) => one.dataset.facet === left.key)?.focus({ preventScroll: true });
	}

	/* Over the sheet's own, so Back leaves one filter first and the sheet next. */
	closesOnBack({ open: () => opened !== null, close: () => void back() });

	/** Pinned or not, its row moves; the focus goes with it. */
	async function pin(key: string): Promise<void> {
		pins.toggle(key);
		await tick();
		const presses = [...(box?.querySelectorAll<HTMLElement>('.pin button') ?? [])];
		const at = rows.findIndex((one) => one.key === key);
		presses[at]?.focus({ preventScroll: true });
	}

	$effect(() => {
		if (opened === null) return;
		return answerEscape(() => void back());
	});

	/* The rows are what a draft is edited with. */
	$effect(() => {
		if (editing && opened === SAVED) opened = null;
	});
</script>

{#snippet row(key: string, label: string, icon: IconName | undefined, says: Snippet)}
	<li class="line">
		<Pressable
			class="facet-row"
			feedback="wash"
			radius="md"
			data-facet={key}
			onclick={() => void open(key)}
		>
			{#if icon}<Icon name={icon} size={20} />{/if}
			<span class="name">{label}</span>
			<span class="says">{@render says()}</span>
			<span class="onward"><Icon name="chevron_right" size={20} /></span>
		</Pressable>
		{#if key !== SAVED}
			{@const pinned = pins.pinned(key)}
			{@const does = pinned ? `Unpin ${label}` : `Pin ${label} to the top`}
			<span class="pin">
				<Tooltip label={does}>
					<Button
						tone="ghost"
						icon={pinned ? 'keep' : 'keep_off'}
						aria-label={does}
						pressed={pinned}
						onclick={() => void pin(key)}
					/>
				</Tooltip>
			</span>
		{/if}
	</li>
{/snippet}

<div class="facet-rows" role="group" aria-label="Filter by" bind:this={box}>
	{#if opened !== null}
		<div class="back">
			<Tooltip label="Back to all filters">
				<Button
					tone="ghost"
					icon="chevron_left"
					aria-label="Back to all filters"
					onclick={() => void back()}
				/>
			</Tooltip>
			<SectionHeading band>{heading}</SectionHeading>
		</div>
		{#if opened === SAVED}
			{@render foot?.()}
		{:else}
			{@render values(opened)}
		{/if}
	{:else}
		<ul>
			{#each rows as line (line.key)}
				{#snippet says()}
					{#each line.chosen as one, at (one.value)}
						{at > 0 ? ', ' : ''}<span class="value" class:refused={one.refused}>
							{#if one.refused}<span class="unseen">{'not '}</span>{/if}{one.text}
						</span>
					{:else}
						Any
					{/each}
				{/snippet}
				{@render row(line.key, line.label, line.icon, says)}
			{/each}
			{#if foot && !editing}
				{#snippet kept()}{saved > 0 ? counted(saved) : ''}{/snippet}
				{@render row(SAVED, 'Saved filters', 'filter_alt', kept)}
			{/if}
			{#each greyed as one (one.type)}
				<li class="greyed">
					<Icon name={one.icon} size={20} />
					<span class="name">{one.label}</span>
					<span class="why">{one.why}</span>
				</li>
			{/each}
		</ul>
		{#if foot && editing}{@render foot()}{/if}
	{/if}
</div>

<style>
	.facet-rows {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-3);
	}

	.facet-rows > ul {
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.facet-rows > ul > li + li {
		border-block-start: 1px solid var(--sift-line);
	}

	/* Two presses to a row: the filter, and its pin at the end. */
	.line {
		display: flex;
		align-items: center;
	}

	.line > :global(.facet-row) {
		flex: 1;
		min-inline-size: 0;
	}

	.pin {
		flex: none;
	}

	/* A finger's height and a little more: the rows are the whole of the sheet. */
	.facet-rows :global(.facet-row),
	.greyed {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: 100%;
		min-block-size: var(--touch-target);
		padding-inline: var(--space-2);
		font: var(--text-body);
		text-align: start;
	}

	.greyed {
		flex-wrap: wrap;
		column-gap: var(--space-3);
		row-gap: 0;
		padding-block: var(--space-2);
		color: var(--sift-ink-3);
	}

	.name {
		flex: none;
	}

	/* The end of the line is what is chosen, cut before the filter's own name is. */
	.says {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sift-ink-3);
		text-align: end;
	}

	.value {
		color: var(--sift-accent-text);
	}

	.value.refused {
		color: var(--sift-bad-text);
		text-decoration: line-through;
		text-decoration-thickness: 1px;
	}

	.why {
		flex-basis: 100%;
		padding-inline-start: calc(20px + var(--space-3));
		font: var(--text-body-sm);
	}

	.onward {
		display: inline-flex;
		color: var(--sift-ink-3);
	}

	.back {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}
</style>
